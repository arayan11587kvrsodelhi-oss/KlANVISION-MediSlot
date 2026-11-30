
"""Opt-in live test of the actual appointment exclusion migration.

This test temporarily changes the schema. It MUST only run against the
dedicated disposable medislot-testing Neon branch.
"""

import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.safety import get_test_database_url
from tests.integration.test_overlap_constraint import (
    _create_doctor_and_patient_in_committed_tx,
    _cleanup_concurrency_test,
)


BACKEND_ROOT = Path(__file__).resolve().parents[2]


def run_alembic(*args):
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=180,
    )


@pytest.mark.asyncio
async def test_actual_migration_rejects_overlaps_and_recovers(
    integration_engine,
):
    """The actual migration rejects overlaps, then succeeds after cleanup."""

    # Explicit opt-in prevents normal pytest runs from modifying the schema.
    if os.getenv("MEDISLOT_RUN_MIGRATION_TEST") != "YES":
        pytest.skip("Set MEDISLOT_RUN_MIGRATION_TEST=YES to run this destructive test")

    expected_host = os.getenv("MEDISLOT_EXPECTED_TEST_HOST")
    if not expected_host:
        pytest.fail("MEDISLOT_EXPECTED_TEST_HOST must identify the disposable Neon branch")

    url = make_url(get_test_database_url())

    if url.database != "medislot_integration_test":
        pytest.fail("Unexpected database name; refusing schema changes")

    if url.host != expected_host:
        pytest.fail("Database hostname does not match the explicitly approved test branch")

    # Require the branch to start at the known head revision.
    current = run_alembic("current")
    assert current.returncode == 0, current.stdout + current.stderr
    assert "006_add_doctor_timezone" in current.stdout

    downgraded = False
    test_data = None

    try:
        result = run_alembic("downgrade", "001_initial")
        assert result.returncode == 0, result.stdout + result.stderr
        downgraded = True

        # Create committed prerequisites visible to Alembic's separate process.
        test_data = await _create_doctor_and_patient_in_committed_tx(
            integration_engine
        )

        doctor_id = test_data["doctor_id"]
        patient_id = test_data["patient_id"]

        start1 = datetime(2026, 6, 16, 14, 0, tzinfo=timezone.utc)
        end1 = datetime(2026, 6, 16, 15, 0, tzinfo=timezone.utc)
        start2 = datetime(2026, 6, 16, 14, 30, tzinfo=timezone.utc)
        end2 = datetime(2026, 6, 16, 15, 30, tzinfo=timezone.utc)

        async with integration_engine.begin() as conn:
            for start, end in ((start1, end1), (start2, end2)):
                await conn.execute(
                    text("""
                        INSERT INTO appointments (
                            id, created_at, updated_at,
                            doctor_id, patient_id,
                            date, appointment_time, slot_minutes,
                            status, reason, history,
                            starts_at, ends_at
                        )
                        VALUES (
                            :id, NOW(), NOW(),
                            :doctor_id, :patient_id,
                            :date, :time, 60,
                            'Scheduled', 'Migration test', '[]',
                            :starts_at, :ends_at
                        )
                    """),
                    {
                        "id": uuid.uuid4(),
                        "doctor_id": doctor_id,
                        "patient_id": patient_id,
                        "date": start.replace(tzinfo=None),
                        "time": start.time(),
                        "starts_at": start,
                        "ends_at": end,
                    },
                )

        # Run the real migration, not copied SQL.
        migration = run_alembic("upgrade", "add_exclusion_constraint")
        output = migration.stdout + migration.stderr

        assert migration.returncode != 0, (
            "Migration unexpectedly succeeded despite overlapping appointments."
        )
        assert "existing overlapping appointment pair(s) found" in output, output

    finally:
        # Always clean up committed test records and restore the schema.
        if test_data is not None:
            await _cleanup_concurrency_test(integration_engine, test_data)

        if downgraded:
            restored = run_alembic("upgrade", "head")
            assert restored.returncode == 0, (
                "Could not restore disposable database to head:\n"
                + restored.stdout
                + restored.stderr
            )

    # Confirm the database has been restored and the constraint exists.
    current = run_alembic("current")
    assert current.returncode == 0, current.stdout + current.stderr
    assert "006_add_doctor_timezone" in current.stdout

    async with integration_engine.connect() as conn:
        constraint = await conn.execute(text("""
            SELECT conname
            FROM pg_constraint
            WHERE conrelid = 'public.appointments'::regclass
              AND conname = 'no_overlapping_appointments'
        """))
        assert constraint.scalar_one_or_none() == "no_overlapping_appointments"
