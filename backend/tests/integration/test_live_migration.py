"""Opt-in live test of the actual appointment exclusion migration.

This test downgrades and upgrades the schema and drops application tables.
Run it only against an authorized, disposable local Docker test database.
"""

import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.core.safety import (
    MIGRATION_TEST_DATABASE_NAME,
    _get_local_test_port,
    get_migration_test_database_url,
    validate_pg_version,
)
from app.db.session import _parse_database_url
from tests.integration.test_overlap_constraint import (
    _cleanup_concurrency_test,
    _create_doctor_and_patient_in_committed_tx,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_NAME = MIGRATION_TEST_DATABASE_NAME
TEST_DATABASE_HOST = "localhost"
TEST_DATABASE_PORT = _get_local_test_port()
BASE_REVISION = "001_initial"
CURRENT_HEAD_REVISION = "008_doctor_credentials_verification"
LOCAL_MODE_ERROR = "The live migration test requires local test database mode."
LOCAL_DATABASE_ERROR = "The validated URL does not target the dedicated local migration database."


class LiveMigrationError(RuntimeError):
    """Raised when the migration test cannot safely complete or recover."""

    @classmethod
    def restore_subprocess_exception(cls):
        return cls("Could not restore the migration database to Alembic head.")

    @classmethod
    def restore_subprocess_failed(cls):
        return cls(
            "Could not restore the migration database to Alembic head; subprocess output withheld."
        )

    @classmethod
    def verify_subprocess_exception(cls):
        return cls("Could not verify the restored migration database.")

    @classmethod
    def verify_head_failed(cls):
        return cls("Migration database was not restored to the expected Alembic head.")

    @classmethod
    def downgrade_failed(cls):
        return cls("Downgrade failed; subprocess output withheld.")


def _validated_local_test_database_url() -> str:
    """Return the validated local migration URL without exposing it."""
    if os.environ.get("TEST_DATABASE_MODE", "local") != "local":
        raise RuntimeError(LOCAL_MODE_ERROR)

    database_url = get_migration_test_database_url()
    parsed_url = make_url(database_url)
    if (
        parsed_url.drivername != "postgresql+asyncpg"
        or parsed_url.database != TEST_DATABASE_NAME
        or parsed_url.host != TEST_DATABASE_HOST
        or parsed_url.port != TEST_DATABASE_PORT
    ):
        raise RuntimeError(LOCAL_DATABASE_ERROR)

    return database_url


def run_alembic(*args):
    """Run Alembic with an explicitly validated disposable test database."""
    env = os.environ.copy()
    env["ALEMBIC_TEST_MODE"] = "1"
    env["ALEMBIC_TEST_DATABASE_KIND"] = "migration"
    env["ALEMBIC_TEST_DATABASE_URL"] = _validated_local_test_database_url()

    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


@asynccontextmanager
async def _migration_test_engine_context() -> AsyncIterator[AsyncEngine]:
    """Create and dispose an engine for only the dedicated migration database."""
    database_url = get_migration_test_database_url()
    clean_url, ssl_arg = _parse_database_url(database_url)
    engine = create_async_engine(
        clean_url,
        echo=False,
        pool_pre_ping=False,
        connect_args={"ssl": ssl_arg} if ssl_arg is not None else {},
    )

    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT version()"))
            validate_pg_version(result.scalar_one())
        yield engine
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def migration_test_engine():
    async with _migration_test_engine_context() as engine:
        yield engine


def _restore_schema_to_head() -> None:
    """Inspect migration state and restore the dedicated database to head."""
    try:
        current = run_alembic("current")
    except Exception:
        current = None

    if (
        current is not None
        and current.returncode == 0
        and CURRENT_HEAD_REVISION in (current.stdout or "")
    ):
        return

    try:
        restored = run_alembic("upgrade", "head")
    except Exception:
        raise LiveMigrationError.restore_subprocess_exception() from None

    if restored.returncode != 0:
        raise LiveMigrationError.restore_subprocess_failed()

    try:
        verified = run_alembic("current")
    except Exception:
        raise LiveMigrationError.verify_subprocess_exception() from None

    if verified.returncode != 0 or CURRENT_HEAD_REVISION not in (verified.stdout or ""):
        raise LiveMigrationError.verify_head_failed()


@contextmanager
def _downgraded_schema() -> Iterator[None]:
    """Run the test from base and always attempt to restore the current head."""
    primary_error: BaseException | None = None
    try:
        try:
            result = run_alembic("downgrade", BASE_REVISION)
        except BaseException as exc:
            primary_error = exc
            raise

        if result.returncode != 0:
            primary_error = LiveMigrationError.downgrade_failed()
            raise primary_error

        try:
            yield
        except BaseException as exc:
            primary_error = exc
            raise
    finally:
        try:
            _restore_schema_to_head()
        except Exception as recovery_error:
            if primary_error is not None:
                primary_error.add_note(f"Schema restoration also failed: {recovery_error}")
            else:
                raise


@pytest.mark.skipif(
    os.getenv("MEDISLOT_RUN_MIGRATION_TEST") != "YES",
    reason="Set MEDISLOT_RUN_MIGRATION_TEST=YES to run this destructive test.",
)
@pytest.mark.skipif(
    os.getenv("TEST_DATABASE_MODE", "local") != "local",
    reason="The live migration test only supports local Docker PostgreSQL.",
)
@pytest.mark.asyncio
async def test_actual_migration_rejects_overlaps_and_recovers(
    migration_test_engine,
):
    """The actual migration rejects overlaps, then succeeds after cleanup."""

    # Require the branch to start at the known head revision.
    current = run_alembic("current")
    assert current.returncode == 0, "Could not read the migration revision; output withheld."
    assert CURRENT_HEAD_REVISION in current.stdout, "Database is not at the expected Alembic head."

    test_data = None

    with _downgraded_schema():
        test_error: BaseException | None = None
        try:
            # Create committed prerequisites visible to Alembic's separate process.
            test_data = await _create_doctor_and_patient_in_committed_tx(migration_test_engine)

            doctor_id = test_data["doctor_id"]
            patient_id = test_data["patient_id"]

            start1 = datetime(2026, 6, 16, 14, 0, tzinfo=UTC)
            end1 = datetime(2026, 6, 16, 15, 0, tzinfo=UTC)
            start2 = datetime(2026, 6, 16, 14, 30, tzinfo=UTC)
            end2 = datetime(2026, 6, 16, 15, 30, tzinfo=UTC)

            async with migration_test_engine.begin() as conn:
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
            assert "existing overlapping appointment pair(s) found" in output, (
                "Migration failed without the expected overlap diagnostic."
            )
        except BaseException as exc:
            test_error = exc
            raise
        finally:
            if test_data is not None:
                try:
                    await _cleanup_concurrency_test(migration_test_engine, test_data)
                except BaseException as cleanup_error:
                    if test_error is not None:
                        test_error.add_note(
                            f"Test data cleanup also failed ({type(cleanup_error).__name__})."
                        )
                    else:
                        raise

    # Confirm the database has been restored and the constraint exists.
    current = run_alembic("current")
    assert current.returncode == 0, "Could not verify the restored migration revision."
    assert CURRENT_HEAD_REVISION in current.stdout, (
        "Database was not restored to the expected Alembic head."
    )

    async with migration_test_engine.connect() as conn:
        constraint = await conn.execute(
            text("""
            SELECT conname
            FROM pg_constraint
            WHERE conrelid = 'public.appointments'::regclass
              AND conname = 'no_overlapping_appointments'
        """)
        )
        assert constraint.scalar_one_or_none() == "no_overlapping_appointments"
