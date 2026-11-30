"""Read-only DB assertion helper for the E2E booking suite.

Called by tests/e2e/support/local-db.ts with a JSON request on stdin:

    {"doctorId": "...", "iso": "2026-11-30", "time": "09:00"}

and prints {"count": N, "rows": [...]} on stdout.

Safety:
  * Connection parameters are hardcoded to the LOCAL DISPOSABLE cluster
    (localhost:5433 / medislot_integration_test). No env var, argument or
    stdin field can change the target, so this can never reach Neon.
  * Only SELECT statements are issued. Nothing is written, deleted or migrated.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import date, time

import asyncpg

HOST = "localhost"
PORT = 5433
DB = "medislot_integration_test"
USER = "postgres"


async def main() -> int:
    request = json.loads(sys.stdin.read() or "{}")
    doctor_id = request.get("doctorId")
    iso = request.get("iso")
    time_value = request.get("time24h")
    if not (doctor_id and iso and time_value):
        raise SystemExit("doctorId, iso and time24h are required")

    password = os.environ.get("PGTEST_PASS", "")
    if not password:
        raise SystemExit("PGTEST_PASS must be set for the local disposable cluster")

    conn = await asyncpg.connect(
        host=HOST, port=PORT, user=USER, password=password, database=DB, ssl=False, timeout=10
    )
    try:
        # Prove the target before answering, and refuse anything unexpected.
        addr = await conn.fetchval("SELECT inet_server_addr()::text")
        current_db = await conn.fetchval("SELECT current_database()")
        if current_db != DB:
            raise SystemExit(f"REFUSING: connected to unexpected database {current_db!r}")
        # The cluster is reached over loopback, so the server reports ::1/128 or
        # 127.0.0.1. Anything else would mean we are not on the local cluster.
        if addr is None or not (addr.startswith("127.") or addr.startswith("::1")):
            raise SystemExit(f"REFUSING: connected to non-local server address {addr!r}")

        rows = await conn.fetch(
            """
            SELECT id::text AS id, status, appointment_time::text AS time,
                   date::date::text AS day, patient_id::text AS patient_id
            FROM appointments
            WHERE doctor_id = $1::uuid
              AND date::date = $2::date
              AND appointment_time = $3::time
            ORDER BY created_at
            """,
            doctor_id,
            date.fromisoformat(iso),
            time.fromisoformat(time_value),
        )
        print(json.dumps({"count": len(rows), "rows": [dict(r) for r in rows]}))
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
