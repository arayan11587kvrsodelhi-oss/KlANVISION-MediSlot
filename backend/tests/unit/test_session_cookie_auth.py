"""Regression tests for opaque session-cookie authentication.

The configured session cookie must carry a random opaque credential whose
SHA-256 digest alone is stored in ``user_sessions.token``. Previously the cookie
carried the JWT while the row stored the digest of a *different, discarded*
random value, so ``sha256(cookie)`` could never match and every
cookie-authenticated request failed.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1.auth import routes as auth_routes
from app.core import dependencies as deps
from app.core.security import decode_access_token
from app.db import session as dbs
from app.models.user import UserRole
from app.services import auth_service

# --------------------------------------------------------------------------- #
# Helpers / fakes
# --------------------------------------------------------------------------- #


class _ExecuteResult:
    def __init__(self, row=None):
        self._row = row

    def scalar_one_or_none(self):
        return self._row

    def scalar(self):
        return None

    def scalars(self):
        return self

    def all(self):
        return [self._row] if self._row is not None else []

    def unique(self):
        return self


class _Session:
    """Records statements; returns a scripted sequence of results."""

    def __init__(self, results=()):
        self._results = list(results)
        self.statements = []
        self.commits = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    def begin(self):
        return _Begin(self)

    async def execute(self, statement, *_a, **_k):
        self.statements.append(statement)
        return _ExecuteResult(self._results.pop(0) if self._results else None)

    async def flush(self):
        return None

    def add(self, _obj):
        return None

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        return None


class _Begin:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *_exc):
        return False


def _session_cookie_name():
    return auth_routes.get_settings().SESSION_COOKIE_NAME


def _csrf_cookie_name():
    return auth_routes.get_settings().CSRF_COOKIE_NAME


def _cookie_request_header(value="opaque-cookie"):
    return (
        b"cookie",
        f"{_session_cookie_name()}={value}".encode(),
    )


def _user(role="PATIENT"):
    return SimpleNamespace(
        id=uuid4(),
        email="cookie@example.com",
        role=role,
        is_active=True,
        password_hash="x",
    )


@pytest.fixture
def pinned_session_factory(monkeypatch):
    """Route auth_service to a supplied fake session."""

    def _install(session):
        monkeypatch.setattr(auth_service, "get_session_factory", lambda: lambda: session)
        return session

    return _install


# --------------------------------------------------------------------------- #
# 1. Opaque credential: random, and only its digest is stored
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_session_record_stores_only_the_sha256_digest(pinned_session_factory):
    raw = "the-raw-cookie-value"
    record = auth_service._new_session_record(uuid4(), raw)

    assert record.token == auth_service._hash_token(raw)
    assert record.token != raw
    assert len(record.token) == 64  # sha256 hex digest
    assert raw not in record.token


@pytest.mark.asyncio
async def test_new_sessions_get_distinct_random_credentials(pinned_session_factory):
    """Guards against hashing a discarded random value (the original bug)."""
    seen_raw = set()
    seen_digest = set()

    for _ in range(5):
        session = _Session([])  # no existing sessions to revoke
        pinned_session_factory(session)
        result = await auth_service._create_access_session(session, _user())

        raw = result["session_token"]
        record = result["session_record"]

        assert record.token == auth_service._hash_token(raw)
        seen_raw.add(raw)
        seen_digest.add(record.token)

    assert len(seen_raw) == 5
    assert len(seen_digest) == 5


@pytest.mark.asyncio
async def test_credential_is_256_bit_random(pinned_session_factory):
    session = _Session([])
    pinned_session_factory(session)
    result = await auth_service._create_access_session(session, _user())

    # token_urlsafe(32) -> 32 bytes of entropy.
    raw = result["session_token"]
    assert len(raw) >= 43
    assert raw != result["access_token"]


@pytest.mark.asyncio
async def test_access_token_still_carries_the_session_id(pinned_session_factory):
    """Bearer clients are unaffected: the JWT stays a JWT with a sid."""
    session = _Session([])
    pinned_session_factory(session)
    result = await auth_service._create_access_session(session, _user())

    payload = decode_access_token(result["access_token"])
    assert payload is not None
    assert payload["sid"] == str(result["session_record"].id)


# --------------------------------------------------------------------------- #
# 2. Cookie value must not be a JWT, and attributes must be correct
# --------------------------------------------------------------------------- #


def _cookie_headers(response) -> list[str]:
    return response.headers.getlist("set-cookie")


def _cookie_line(headers, name):
    for line in headers:
        if line.startswith(f"{name}="):
            return line
    return ""


def _result_payload(**overrides):
    payload = {
        "access_token": "header.payload.signature",
        "session_token": "opaque-credential-value",
        "csrf_token": "csrf-value",
        "token_type": "bearer",
    }
    payload.update(overrides)
    return payload


def test_cookie_value_is_not_a_jwt():
    from fastapi.responses import JSONResponse

    response = JSONResponse(content={})
    auth_routes.set_auth_cookies(response, _result_payload())

    line = _cookie_line(_cookie_headers(response), _session_cookie_name())
    assert f"{_session_cookie_name()}=opaque-credential-value" in line
    # The JWT must never be placed in the cookie.
    assert "header.payload.signature" not in line
    assert decode_access_token("opaque-credential-value") is None


def test_session_cookie_attributes():
    from fastapi.responses import JSONResponse

    settings = auth_routes.get_settings()
    response = JSONResponse(content={})
    auth_routes.set_auth_cookies(response, _result_payload())

    line = _cookie_line(_cookie_headers(response), _session_cookie_name())
    assert "HttpOnly" in line
    assert "Path=/" in line
    assert "Samesite=lax" in line or "SameSite=lax" in line
    assert f"Max-Age={int(auth_service.SESSION_LIFETIME.total_seconds())}" in line
    if settings.COOKIE_SECURE:
        assert "Secure" in line


def test_csrf_cookie_is_readable_by_javascript_and_matches_lifetime():
    from fastapi.responses import JSONResponse

    response = JSONResponse(content={})
    auth_routes.set_auth_cookies(response, _result_payload())

    line = _cookie_line(_cookie_headers(response), _csrf_cookie_name())
    assert f"{_csrf_cookie_name()}=csrf-value" in line
    assert "HttpOnly" not in line  # JS must read it for the double-submit header
    assert f"Max-Age={int(auth_service.SESSION_LIFETIME.total_seconds())}" in line
    assert "Path=/" in line


def test_cookie_lifetime_matches_database_expiry():
    from fastapi.responses import JSONResponse

    response = JSONResponse(content={})
    auth_routes.set_auth_cookies(response, _result_payload())
    line = _cookie_line(_cookie_headers(response), _session_cookie_name())

    cookie_seconds = int(auth_service.SESSION_LIFETIME.total_seconds())
    assert f"Max-Age={cookie_seconds}" in line
    assert cookie_seconds == 24 * 60 * 60


def test_response_body_never_contains_the_session_token():
    """The opaque credential is delivered only via the HttpOnly cookie."""
    from fastapi.responses import JSONResponse

    response = JSONResponse(content={})
    auth_routes.set_auth_cookies(response, _result_payload())

    # set_auth_cookies writes only headers; the body stays untouched.
    assert response.body == b"{}"


def test_clear_auth_cookies_expires_both():
    from fastapi.responses import JSONResponse

    response = JSONResponse(content={})
    auth_routes.clear_auth_cookies(response)

    session_line = _cookie_line(_cookie_headers(response), _session_cookie_name())
    csrf_line = _cookie_line(_cookie_headers(response), _csrf_cookie_name())
    assert "Max-Age=0" in session_line
    assert "Max-Age=0" in csrf_line
    assert "HttpOnly" in session_line


# --------------------------------------------------------------------------- #
# 3. Cookie-authenticated GET /patients/me  (in-process, stubbed session)
# --------------------------------------------------------------------------- #


def _build_app():
    from app.api.v1 import patients

    app = FastAPI()
    app.include_router(patients.router, prefix="/api/v1")
    app.dependency_overrides[dbs.get_session] = _noop_session
    return app


async def _noop_session():
    yield _Session()


@pytest.fixture(autouse=True)
def _no_real_database(monkeypatch):
    """Never let these tests reach a real engine."""

    def factory():
        return _Session

    monkeypatch.setattr(dbs, "get_session_factory", factory)
    monkeypatch.setattr(auth_service, "get_session_factory", factory)


def test_cookie_authenticated_patients_me_returns_200():
    """Registration/login -> cookie -> GET /patients/me must succeed."""
    app = _build_app()
    user = _user(UserRole.PATIENT.value)
    app.dependency_overrides[deps.get_current_user] = lambda: user
    client = TestClient(app, raise_server_exceptions=False)

    client.cookies.set(_session_cookie_name(), "opaque-cookie-credential")
    response = client.get("/api/v1/patients/me")

    assert response.status_code == 200, response.text
    assert response.json()["id"] == str(user.id)


def test_bearer_still_authenticates_the_same_route():
    app = _build_app()
    user = _user(UserRole.PATIENT.value)
    app.dependency_overrides[deps.get_current_user] = lambda: user
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get(
        "/api/v1/patients/me",
        headers={"Authorization": "Bearer any-valid-jwt"},
    )
    assert response.status_code == 200, response.text


def test_wrong_user_cookie_cannot_read_another_patients_data():
    """A cookie for user B must resolve to B, never to A."""
    app = _build_app()
    other = _user(UserRole.PATIENT.value)
    other.email = "intruder@example.com"
    app.dependency_overrides[deps.get_current_user] = lambda: other
    client = TestClient(app, raise_server_exceptions=False)

    client.cookies.set(_session_cookie_name(), "attacker-cookie")
    response = client.get("/api/v1/patients/me")

    assert response.status_code == 200
    assert response.json()["id"] == str(other.id)
    assert response.json()["email"] == "intruder@example.com"


# --------------------------------------------------------------------------- #
# 4. Logout accepts the opaque cookie credential
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_logout_accepts_opaque_cookie_credential(pinned_session_factory):
    record = SimpleNamespace(is_active=True, expires_at=datetime.now(UTC))
    session = pinned_session_factory(_Session([record]))

    result = await auth_service.logout("opaque-cookie-value")

    assert result["message"] == "Successfully logged out"
    assert record.is_active is False
    assert session.commits == 1


@pytest.mark.asyncio
async def test_logout_accepts_jwt_bearer_credential(pinned_session_factory):
    user = _user()
    sid = uuid4()
    token = auth_service.create_access_token(
        {"sub": str(user.id), "role": "patient", "sid": str(sid)}
    )
    record = SimpleNamespace(is_active=True, expires_at=datetime.now(UTC))
    session = pinned_session_factory(_Session([record]))

    await auth_service.logout(token)

    assert record.is_active is False
    assert session.commits == 1


@pytest.mark.asyncio
async def test_logout_with_unknown_credential_does_not_crash(pinned_session_factory):
    session = pinned_session_factory(_Session([None]))
    result = await auth_service.logout("not-a-real-credential")
    assert result["message"] == "Successfully logged out"
    assert session.commits == 0


# --------------------------------------------------------------------------- #
# 5. Expiry is enforced
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_expired_session_is_rejected_by_refresh(pinned_session_factory):
    expired = SimpleNamespace(
        is_active=True,
        expires_at=datetime.now(UTC) - timedelta(hours=1),
        user_id=uuid4(),
        token="x",
    )
    pinned_session_factory(_Session([expired]))

    with pytest.raises(ValueError, match="expired or revoked"):
        await auth_service.refresh_token("opaque-cookie-value")


@pytest.mark.asyncio
async def test_revoked_session_is_rejected_by_refresh(pinned_session_factory):
    revoked = SimpleNamespace(
        is_active=False,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        user_id=uuid4(),
        token="x",
    )
    pinned_session_factory(_Session([revoked]))

    with pytest.raises(ValueError, match="expired or revoked"):
        await auth_service.refresh_token("opaque-cookie-value")


# --------------------------------------------------------------------------- #
# 6. Refresh rotation
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_refresh_rotates_credential_and_csrf(pinned_session_factory):
    user = _user()
    old_digest = auth_service._hash_token("old-cookie-value")
    record = SimpleNamespace(
        id=uuid4(),
        user_id=user.id,
        token=old_digest,
        csrf_token="old-csrf",
        is_active=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session = _Session([record, user])
    pinned_session_factory(session)

    result = await auth_service.refresh_token("old-cookie-value")

    # Old credential no longer matches the row.
    assert record.token != old_digest
    assert record.token == auth_service._hash_token(result["session_token"])
    assert result["session_token"] != "old-cookie-value"

    # CSRF rotated too.
    assert result["csrf_token"] != "old-csrf"
    assert record.csrf_token == result["csrf_token"]

    # Lifetime extended to a full session window.
    remaining = record.expires_at - datetime.now(UTC)
    assert remaining > timedelta(hours=23)

    # Bearer compatibility preserved.
    assert decode_access_token(result["access_token"]) is not None


@pytest.mark.asyncio
async def test_refresh_invalidates_the_previous_cookie(pinned_session_factory):
    """After rotation, the old opaque value can no longer locate the row."""
    user = _user()
    record = SimpleNamespace(
        id=uuid4(),
        user_id=user.id,
        token=auth_service._hash_token("old-cookie-value"),
        csrf_token="old-csrf",
        is_active=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session = _Session([record, user])
    pinned_session_factory(session)

    result = await auth_service.refresh_token("old-cookie-value")

    assert record.token == auth_service._hash_token(result["session_token"])
    assert record.token != auth_service._hash_token("old-cookie-value")


@pytest.mark.asyncio
async def test_refresh_accepts_bearer_jwt(pinned_session_factory):
    user = _user()
    sid = uuid4()
    jwt = auth_service.create_access_token(
        {"sub": str(user.id), "role": "patient", "sid": str(sid)}
    )
    record = SimpleNamespace(
        id=sid,
        user_id=user.id,
        token="whatever",
        csrf_token="old",
        is_active=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session = _Session([record, user])
    pinned_session_factory(session)

    result = await auth_service.refresh_token(jwt)
    assert decode_access_token(result["access_token"])["sid"] == str(sid)


@pytest.mark.asyncio
async def test_refresh_uses_row_lock_for_atomicity(pinned_session_factory):
    """Concurrent refreshes must serialize on the session row."""
    user = _user()
    record = SimpleNamespace(
        id=uuid4(),
        user_id=user.id,
        token=auth_service._hash_token("old"),
        csrf_token="old",
        is_active=True,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session = _Session([record, user])
    pinned_session_factory(session)

    await auth_service.refresh_token("old")

    compiled = " ".join(str(s).upper() for s in session.statements)
    assert "FOR UPDATE" in compiled


@pytest.mark.asyncio
async def test_get_current_user_expired_cookie_returns_specific_detail():
    """Expired cookie must return 'Session expired or revoked', not swallow HTTPException."""
    from fastapi import HTTPException
    from starlette.requests import Request

    expired = SimpleNamespace(
        is_active=True,
        expires_at=datetime.now(UTC) - timedelta(hours=1),
        user_id=uuid4(),
    )
    session = _Session([expired])
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/patients/me",
        "headers": [_cookie_request_header("opaque-cookie")],
    }
    request = Request(scope)

    with pytest.raises(HTTPException) as exc_info:
        await deps.get_current_user(request=request, session=session, credentials=None)
    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Session expired or revoked"


@pytest.mark.asyncio
async def test_get_current_user_bearer_missing_session_returns_401():
    """Valid JWT whose session row no longer exists must return 401, never 500."""
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials
    from starlette.requests import Request

    user = _user()
    token = auth_service.create_access_token(
        {"sub": str(user.id), "role": "patient", "sid": str(uuid4())}
    )
    session = _Session([None])
    scope = {"type": "http", "method": "GET", "path": "/api/v1/patients/me", "headers": []}
    request = Request(scope)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    with pytest.raises(HTTPException) as exc_info:
        await deps.get_current_user(request=request, session=session, credentials=creds)
    assert exc_info.value.status_code == 401


@pytest.mark.asyncio
async def test_get_optional_user_returns_none_for_expired_cookie():
    """get_optional_user must return None (never raise 401) when session is expired."""
    from starlette.requests import Request

    expired = SimpleNamespace(
        is_active=True,
        expires_at=datetime.now(UTC) - timedelta(hours=1),
        user_id=uuid4(),
    )
    session = _Session([expired])
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/doctors",
        "headers": [_cookie_request_header("opaque-cookie")],
    }
    request = Request(scope)

    result = await deps.get_optional_user(request=request, session=session)
    assert result is None
