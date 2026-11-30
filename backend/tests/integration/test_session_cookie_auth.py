"""Integration tests: opaque session-cookie authentication against PostgreSQL.

Runs only against the allow-listed disposable database. Every test creates its
own synthetic users; nothing is deleted or migrated.
"""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.v1.auth.controller import AuthController
from app.core.security import decode_access_token
from app.main import app


pytestmark = pytest.mark.asyncio


@pytest.fixture
async def client(integration_engine):
    """ASGI client that carries cookies and sends a same-origin Origin header.

    The CSRF middleware exempts only ``/auth/*``; a same-origin Origin keeps
    the browser-ish behaviour realistic for the mutating calls we make.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"Origin": "http://localhost:5173"},
        follow_redirects=False,
    ) as c:
        yield c


async def _register_patient(client: AsyncClient, tag: str):
    email = f"cookie.{tag}.{uuid.uuid4().hex[:8]}@example.com"
    resp = await client.post(
        "/api/v1/auth/register/patient",
        json={
            "email": email,
            "password": "Str0ng-Passw0rd!42",
            "full_name": f"Cookie {tag}",
            "phone": "+15550001010",
            "age": 30,
            "gender": "Other",
            "date_of_birth": "1996-05-05",
        },
    )
    assert resp.status_code == 201, resp.text
    return email, resp


async def test_registration_sets_opaque_cookie_and_hides_it_from_body(client):
    email, resp = await _register_patient(client, "opaque")

    cookie = client.cookies.get("session_token")
    assert cookie, "session_token cookie must be set"

    # Not a JWT.
    assert decode_access_token(cookie) is None
    assert cookie.count(".") == 0

    body = resp.json()
    assert "session_token" not in body, "opaque credential must not be in the body"
    assert body["access_token"], "Bearer token stays in the body"

    # HttpOnly is a Set-Cookie attribute, not visible to JS.
    set_cookie = resp.headers.get("set-cookie", "")
    assert "session_token=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "Path=/" in set_cookie


async def test_cookie_session_authenticates_patients_me(client, integration_engine):
    """The regression: registration -> cookie -> GET /patients/me == 200."""
    email, resp = await _register_patient(client, "me")
    expected_id = resp.json()["user"]["id"]

    me = await client.get("/api/v1/patients/me")
    assert me.status_code == 200, me.text
    assert me.json()["id"] == expected_id
    assert me.json()["email"] == email
    assert me.json()["role"] == "patient"


async def test_database_stores_digest_not_the_cookie_value(client, integration_engine):
    email, resp = await _register_patient(client, "digest")
    cookie = client.cookies.get("session_token")

    async with integration_engine.connect() as conn:
        stored = (
            await conn.execute(
                text(
                    "SELECT s.token FROM user_sessions s "
                    "JOIN users u ON u.id = s.user_id WHERE u.email = :email"
                ),
                {"email": email},
            )
        ).scalar_one()

    assert stored != cookie, "raw credential must never be stored"
    import hashlib

    assert stored == hashlib.sha256(cookie.encode()).hexdigest()
    assert len(stored) == 64


async def test_cookie_logout_revokes_session(client, integration_engine):
    _, resp = await _register_patient(client, "logout")
    csrf = resp.json()["csrf_token"]

    ok = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert ok.status_code == 200, ok.text

    after = await client.get("/api/v1/patients/me")
    assert after.status_code == 401, after.text


async def test_expired_session_cookie_is_rejected(client, integration_engine):
    email, _ = await _register_patient(client, "expired")

    async with integration_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE user_sessions SET expires_at = NOW() - INTERVAL '1 hour' "
                "WHERE user_id = (SELECT id FROM users WHERE email = :email)"
            ),
            {"email": email},
        )

    resp = await client.get("/api/v1/patients/me")
    assert resp.status_code == 401, resp.text


async def test_refresh_rotates_cookie_and_old_value_stops_working(
    client, integration_engine
):
    email, resp = await _register_patient(client, "refresh")
    old_cookie = client.cookies.get("session_token")
    csrf = resp.json()["csrf_token"]

    refreshed = await client.post(
        "/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf}
    )
    assert refreshed.status_code == 200, refreshed.text

    new_cookie = client.cookies.get("session_token")
    assert new_cookie and new_cookie != old_cookie
    assert "session_token" not in refreshed.json()

    # Replacement works.
    me = await client.get("/api/v1/patients/me")
    assert me.status_code == 200, me.text
    assert me.json()["email"] == email

    # Old credential no longer matches any active session.
    client.cookies.clear()
    client.cookies.set("session_token", old_cookie)
    stale = await client.get("/api/v1/patients/me")
    assert stale.status_code == 401, stale.text


async def test_two_users_cookies_are_isolated(client, integration_engine):
    from httpx import ASGITransport as Transport

    email_a, _ = await _register_patient(client, "iso-a")
    cookie_a = client.cookies.get("session_token")
    id_a = (await client.get("/api/v1/patients/me")).json()["id"]

    async with AsyncClient(
        transport=Transport(app=app), base_url="http://testserver"
    ) as other:
        email_b, _ = await _register_patient(other, "iso-b")
        id_b = (await other.get("/api/v1/patients/me")).json()["id"]

    assert id_a != id_b

    # Replaying A's cookie never yields B's identity.
    client.cookies.clear()
    client.cookies.set("session_token", cookie_a)
    replay = await client.get("/api/v1/patients/me")
    assert replay.status_code == 200
    assert replay.json()["id"] == id_a
    assert replay.json()["email"] == email_a
    assert replay.json()["email"] != email_b


async def test_bearer_authentication_still_works(client, integration_engine):
    _, resp = await _register_patient(client, "bearer")
    token = resp.json()["access_token"]

    client.cookies.clear()
    me = await client.get(
        "/api/v1/patients/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert me.status_code == 200, me.text


async def test_auth_me_accepts_opaque_session_cookie_and_bearer(client, integration_engine):
    """GET /api/v1/auth/me must authenticate browser cookie sessions as well as Bearer JWTs."""
    email, resp = await _register_patient(client, "authme")
    body = resp.json()
    expected_id = body["user"]["id"]
    token = body["access_token"]

    me_cookie = await client.get("/api/v1/auth/me")
    assert me_cookie.status_code == 200, me_cookie.text
    assert me_cookie.json()["user"]["id"] == expected_id
    assert me_cookie.json()["user"]["email"] == email
    assert me_cookie.json()["user"]["role"] == "patient"

    client.cookies.clear()
    me_bearer = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert me_bearer.status_code == 200, me_bearer.text
    assert me_bearer.json()["user"]["id"] == expected_id


async def test_public_doctors_listing_returns_200_with_credential_columns(client, integration_engine):
    """GET /api/v1/doctors must query credentials_verified without UndefinedColumnError."""
    resp = await client.get("/api/v1/doctors")
    assert resp.status_code == 200, resp.text
    assert "doctors" in resp.json()
    assert isinstance(resp.json()["doctors"], list)


async def test_appointment_book_list_reschedule_cancel_workflow(client, integration_engine):
    """Verify full patient appointment lifecycle against PostgreSQL 18 + exclusion constraint."""
    from datetime import date, timedelta
    from app.core.security import hash_password

    doc_user_id = uuid.uuid4()
    doc_profile_id = uuid.uuid4()
    doc_email = f"verified.doc.{uuid.uuid4().hex[:8]}@example.com"
    future_day = date.today() + timedelta(days=7)
    js_day = (future_day.weekday() + 1) % 7
    availability = f'[{{"day": {js_day}, "start": "09:00", "end": "12:00", "enabled": true}}]'

    async with integration_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active) "
                "VALUES (:id, NOW(), NOW(), :email, :pw, 'doctor', true)"
            ),
            {"id": doc_user_id, "email": doc_email, "pw": hash_password("DocPass123!")},
        )
        await conn.execute(
            text(
                "INSERT INTO doctor_profiles (id, created_at, updated_at, user_id, name, phone, "
                "specialization, experience_years, location, languages, bio, rating, review_count, "
                "is_active, slot_minutes, tone, availability, unavailable_dates, timezone_name, "
                "credentials_verified) "
                "VALUES (:id, NOW(), NOW(), :uid, 'Dr. Verified', '+15550099', 'Cardiology', 8, "
                "'Clinic', '[\"English\"]', '', 5.0, 1, true, 30, 'blue', :avail, '[]', 'UTC', true)"
            ),
            {"id": doc_profile_id, "uid": doc_user_id, "avail": availability},
        )

    pat_email = None
    try:
        # Verified active doctor appears in public listing
        docs_resp = await client.get("/api/v1/doctors")
        assert docs_resp.status_code == 200
        assert any(d["id"] == str(doc_profile_id) for d in docs_resp.json()["doctors"])

        pat_email, reg_resp = await _register_patient(client, "apptflow")
        csrf = reg_resp.json()["csrf_token"]

        # Slots available
        slots_resp = await client.get(
            f"/api/v1/appointments/doctors/{doc_profile_id}/slots?target_date={future_day.isoformat()}"
        )
        assert slots_resp.status_code == 200, slots_resp.text
        assert any(s["time"] == "09:00" for s in slots_resp.json()["slots"])

        # Book appointment
        book_resp = await client.post(
            "/api/v1/appointments",
            headers={"X-CSRF-Token": csrf},
            json={
                "doctor_id": str(doc_profile_id),
                "date": future_day.isoformat(),
                "time": "09:00",
                "reason": "Checkup",
            },
        )
        assert book_resp.status_code == 200, book_resp.text
        appt_id = book_resp.json()["appointment"]["id"]

        # Overlapping booking rejected with 409
        dup_resp = await client.post(
            "/api/v1/appointments",
            headers={"X-CSRF-Token": csrf},
            json={
                "doctor_id": str(doc_profile_id),
                "date": future_day.isoformat(),
                "time": "09:00",
                "reason": "Overlap",
            },
        )
        assert dup_resp.status_code == 409, dup_resp.text

        # List appointments
        list_resp = await client.get("/api/v1/appointments")
        assert list_resp.status_code == 200, list_resp.text
        assert any(a["id"] == appt_id for a in list_resp.json()["appointments"])

        # Reschedule
        resched_resp = await client.patch(
            f"/api/v1/appointments/{appt_id}/reschedule",
            headers={"X-CSRF-Token": csrf},
            json={"date": future_day.isoformat(), "time": "10:00"},
        )
        assert resched_resp.status_code == 200, resched_resp.text
        assert resched_resp.json()["status"] == "Rescheduled"

        # Cancel
        cancel_resp = await client.patch(
            f"/api/v1/appointments/{appt_id}/cancel",
            headers={"X-CSRF-Token": csrf},
            json={"note": "Schedule conflict"},
        )
        assert cancel_resp.status_code == 200, cancel_resp.text
        assert cancel_resp.json()["status"] == "Cancelled"
    finally:
        async with integration_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM appointments WHERE doctor_id = :did"),
                {"did": doc_profile_id},
            )
            await conn.execute(
                text("DELETE FROM doctor_profiles WHERE id = :did"),
                {"did": doc_profile_id},
            )
            await conn.execute(
                text("DELETE FROM users WHERE id = :uid"),
                {"uid": doc_user_id},
            )
            if pat_email:
                await conn.execute(
                    text("DELETE FROM users WHERE email = :email"),
                    {"email": pat_email},
                )
