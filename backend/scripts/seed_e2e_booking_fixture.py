"""Seed ONE additional bookable doctor in the LOCAL DISPOSABLE test database.

Why this exists
---------------
``tests/e2e/appointment-booking.spec.ts`` needs a doctor with a large supply of
open slots in the 14-day quick-pick window to verify that the browser can
  * view real availability,
  * book a slot,
  * find an already-occupied slot absent from availability, and
  * see the new booking in appointment history.

Each run consumes several slots and they are never deleted (bookings are real
rows), so the fixture schedule is deliberately wide: Mon-Sun, 07:00-21:00, with a
10-minute appointment slot. That is roughly 590 slots per week, which keeps the
suite re-runnable many times before the window is exhausted.

Guarantees:
  * Runs ONLY against localhost:5433 / medislot_integration_test (asserted),
    and raises before connecting if the connection has to be remote/SSL.
  * Never reads backend/.env and never contacts Neon.
  * Idempotent: the fixture doctor is upserted by a deterministic e-mail.
  * Bookable according to the application rule: profile.is_active AND
    credentials_verified; the seeded admin is a real ``users`` row referenced by
    ``credentials_verified_by`` so the verification is attributable.
  * Does NOT touch available-slot logic, cookies, authorization or any app code.

Usage:
    $env:PGTEST_PASS = 'medislot_test_local'
    backend\\venv\\Scripts\\python.exe scripts\\seed_e2e_booking_fixture.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

import asyncpg

HOST = "localhost"
PORT = 5433
DB = "medislot_integration_test"
USER = "postgres"

ADMIN_EMAIL = "e2e.admin@medislot-e2e.local"
DOCTOR_EMAIL = "e2e.booking.doctor@medislot-e2e.local"
DOCTOR_NAME = "Dr. Aria Booking"
DOCTOR_SPECIALIZATION = "General Practice"
DOCTOR_LOCATION = "E2E Fixture Clinic"
DOCTOR_PHONE = "+15550199"
SLOT_MINUTES = 10
TIMEZONE = "UTC"

# Every day, 07:00-21:00 (ISO/JS day numbers 1=Mon .. 7=Sun).
AVAILABILITY = [
    {"day": day, "start": "07:00", "end": "21:00", "enabled": True} for day in range(1, 8)
]


def _guard_local_target(dsn: str) -> None:
    """Refuse anything that is not the local disposable cluster."""
    if f"@{HOST}:{PORT}/" not in dsn:
        raise SystemExit("REFUSING: DSN does not target localhost:5433 (local disposable only).")
    if DB not in dsn:
        raise SystemExit(f"REFUSING: DSN does not target {DB}.")
    for forbidden in ("neon.tech", "sslmode=require", "amazonaws", "supabase"):
        if forbidden in dsn:
            raise SystemExit(f"REFUSING: DSN contains remote marker {forbidden!r}.")


async def main() -> int:
    password = os.environ.get("PGTEST_PASS", "")
    if not password:
        raise SystemExit("PGTEST_PASS is required (local disposable password).")

    dsn = f"postgresql://{USER}:{password}@{HOST}:{PORT}/{DB}"
    _guard_local_target(dsn)

    conn = await asyncpg.connect(dsn=dsn, ssl=False, timeout=10)
    try:
        addr = await conn.fetchval("SELECT inet_server_addr()::text")
        db = await conn.fetchval("SELECT current_database()")
        print(f"connected target={addr}:{PORT} db={db}")

        async with conn.transaction():
            # 1. Attributable reviewer (admin) row for the credential clearance.
            admin_id = await conn.fetchval(
                """
                INSERT INTO users (id, created_at, updated_at, email, password_hash,
                                   role, is_active)
                VALUES (gen_random_uuid(), NOW(), NOW(), $1, $2, 'admin', TRUE)
                ON CONFLICT (email) DO UPDATE
                    SET updated_at = NOW()
                RETURNING id
                """,
                ADMIN_EMAIL,
                "!e2e-fixture-no-login!",
            )

            # 2. Doctor user account.
            doctor_user_id = await conn.fetchval(
                """
                INSERT INTO users (id, created_at, updated_at, email, password_hash,
                                   role, is_active)
                VALUES (gen_random_uuid(), NOW(), NOW(), $1, $2, 'doctor', TRUE)
                ON CONFLICT (email) DO UPDATE
                    SET updated_at = NOW(), is_active = TRUE
                RETURNING id
                """,
                DOCTOR_EMAIL,
                "!e2e-fixture-no-login!",
            )

            availability = json.dumps(AVAILABILITY)

            # 3. Bookable profile (is_active AND credentials_verified).
            profile_id = await conn.fetchval(
                """
                INSERT INTO doctor_profiles (
                    id, created_at, updated_at, user_id, name, phone,
                    specialization, experience_years, location, tone,
                    languages, bio, rating, review_count,
                    slot_minutes, availability, unavailable_dates, timezone_name,
                    is_active, credentials_verified, credentials_verified_at,
                    credentials_verified_by
                )
                VALUES (
                    gen_random_uuid(), NOW(), NOW(), $1, $2, $3,
                    $4, 9, $5, 'blue',
                    $10, $11, 0, 0,
                    $6, $7::json, '[]'::json, $8,
                    TRUE, TRUE, NOW(), $9
                )
                ON CONFLICT (user_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    specialization = EXCLUDED.specialization,
                    location = EXCLUDED.location,
                    languages = EXCLUDED.languages,
                    bio = EXCLUDED.bio,
                    slot_minutes = EXCLUDED.slot_minutes,
                    availability = EXCLUDED.availability,
                    unavailable_dates = EXCLUDED.unavailable_dates,
                    timezone_name = EXCLUDED.timezone_name,
                    is_active = TRUE,
                    credentials_verified = TRUE,
                    credentials_verified_at = NOW(),
                    credentials_verified_by = EXCLUDED.credentials_verified_by,
                    updated_at = NOW()
                RETURNING id
                """,
                doctor_user_id,
                DOCTOR_NAME,
                DOCTOR_PHONE,
                DOCTOR_SPECIALIZATION,
                DOCTOR_LOCATION,
                SLOT_MINUTES,
                availability,
                TIMEZONE,
                admin_id,
                json.dumps(["English"]),
                "Synthetic E2E fixture doctor: weekday clinic hours for booking tests.",
            )

        print(
            f"fixture doctor ready id={profile_id} name={DOCTOR_NAME} "
            f"specialization={DOCTOR_SPECIALIZATION} slot_minutes={SLOT_MINUTES}"
        )
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
