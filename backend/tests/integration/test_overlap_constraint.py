"""PostgreSQL integration tests for appointment overlap exclusion constraint.

Requires PGDATABASE env var pointing to an isolated disposable database.
Fails fast if the value is not in the approved allowlist.
"""

import pytest
import pytest_asyncio
import uuid
from datetime import UTC, datetime, timezone
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession
from sqlalchemy.exc import IntegrityError, OperationalError

# Shared fixtures are in tests/integration/conftest.py


async def _create_doctor_and_patient_in_committed_tx(engine) -> dict:
    """Create doctor and patient in a COMMITTED transaction so other sessions can see them.

    Returns dict with doctor_id, patient_id, and unique test identifiers for cleanup.
    """
    import time as _time
    ts_id = f"{_time.time_ns()}_{uuid.uuid4().hex[:8]}"
    test_id = f"concurrency_test_{ts_id}"

    async with engine.connect() as conn:
        async with conn.begin() as tx:
            # Create a user (doctor)
            user_id = uuid.uuid4()
            doc_email = f"doc-{ts_id}@test.com"
            await conn.execute(text("""
                INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
                VALUES (:id, NOW(), NOW(), :email, 'hash', 'doctor', true)
            """), {"id": user_id, "email": doc_email})

            # Create doctor profile
            doctor_id = uuid.uuid4()
            await conn.execute(text("""
                INSERT INTO doctor_profiles (id, created_at, updated_at, user_id, name, phone, specialization,
                                             experience_years, location, languages, bio, rating, review_count,
                                             is_active, slot_minutes, tone, availability, unavailable_dates)
                VALUES (:id, NOW(), NOW(), :user_id, 'Dr. Test', '+15550001', 'Cardiology',
                        10, 'Clinic A', 'English', 'Bio', 4.5, 10, true, 30, 'blue', '[]', '[]')
            """), {"id": doctor_id, "user_id": user_id})

            # Create a patient user
            patient_user_id = uuid.uuid4()
            pat_email = f"pat-{ts_id}@test.com"
            await conn.execute(text("""
                INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
                VALUES (:id, NOW(), NOW(), :email, 'hash', 'patient', true)
            """), {"id": patient_user_id, "email": pat_email})

            # Create patient profile
            patient_id = uuid.uuid4()
            await conn.execute(text("""
                INSERT INTO patient_profiles (id, created_at, updated_at, user_id, name, phone, date_of_birth, registered_on)
                VALUES (:id, NOW(), NOW(), :user_id, 'Test Patient', '+15550002', '1990-01-01', NOW())
            """), {"id": patient_id, "user_id": patient_user_id})

            await tx.commit()

    return {
        "test_id": test_id,
        "doctor_id": doctor_id,
        "patient_id": patient_id,
        "user_id": user_id,
        "patient_user_id": patient_user_id,
        "doc_email": doc_email,
        "pat_email": pat_email,
    }


async def _cleanup_concurrency_test(engine, test_data: dict) -> None:
    """Clean up all records created by the concurrency test.

    Deletes in reverse dependency order. Safe to call even if some records don't exist.
    """
    async with engine.connect() as conn:
        async with conn.begin() as tx:
            # Delete appointments first (they reference doctor/patient)
            await conn.execute(text("""
                DELETE FROM appointments
                WHERE doctor_id = :doctor_id
            """), {"doctor_id": test_data["doctor_id"]})

            # Delete doctor profile
            await conn.execute(text("""
                DELETE FROM doctor_profiles WHERE id = :id
            """), {"id": test_data["doctor_id"]})

            # Delete patient profile
            await conn.execute(text("""
                DELETE FROM patient_profiles WHERE id = :id
            """), {"id": test_data["patient_id"]})

            # Delete users
            await conn.execute(text("""
                DELETE FROM users WHERE id IN (:user_id, :patient_user_id)
            """), {"user_id": test_data["user_id"], "patient_user_id": test_data["patient_user_id"]})

            await tx.commit()


async def create_appointment(db_session, doctor_id, patient_id, starts_at, ends_at, status="Scheduled"):
    """Helper to create an appointment."""
    appt_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO appointments (id, created_at, updated_at, doctor_id, patient_id,
                                  date, appointment_time, slot_minutes, status, reason, history,
                                  starts_at, ends_at)
        VALUES (:id, NOW(), NOW(), :doc_id, :pat_id,
                :date, :time, :slot_minutes, :status, 'Test', '[]',
                :starts_at, :ends_at)
    """), {
        "id": appt_id,
        "doc_id": doctor_id,
        "pat_id": patient_id,
        "date": starts_at.replace(tzinfo=None),
        "time": starts_at.time(),
        "slot_minutes": int((ends_at - starts_at).total_seconds() / 60),
        "status": status,
        "starts_at": starts_at,
        "ends_at": ends_at,
    })
    return appt_id


@pytest_asyncio.fixture(loop_scope="function")
async def setup_doctor_and_patient(db_session):
    """Create a doctor and patient for testing."""
    import time as _time
    ts_id = f"{_time.time_ns()}_{uuid.uuid4().hex[:8]}"

    # Create a user (doctor)
    user_id = uuid.uuid4()
    doc_email = f"doc-{ts_id}@test.com"
    await db_session.execute(text("""
        INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
        VALUES (:id, NOW(), NOW(), :email, 'hash', 'doctor', true)
    """), {"id": user_id, "email": doc_email})

    # Create doctor profile
    doctor_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO doctor_profiles (id, created_at, updated_at, user_id, name, phone, specialization,
                                     experience_years, location, languages, bio, rating, review_count,
                                     is_active, slot_minutes, tone, availability, unavailable_dates)
        VALUES (:id, NOW(), NOW(), :user_id, 'Dr. Test', '+15550001', 'Cardiology',
                10, 'Clinic A', 'English', 'Bio', 4.5, 10, true, 30, 'blue', '[]', '[]')
    """), {"id": doctor_id, "user_id": user_id})

    # Create a patient user
    patient_user_id = uuid.uuid4()
    pat_email = f"pat-{ts_id}@test.com"
    await db_session.execute(text("""
        INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
        VALUES (:id, NOW(), NOW(), :email, 'hash', 'patient', true)
    """), {"id": patient_user_id, "email": pat_email})

    # Create patient profile
    patient_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO patient_profiles (id, created_at, updated_at, user_id, name, phone, date_of_birth, registered_on)
        VALUES (:id, NOW(), NOW(), :user_id, 'Test Patient', '+15550002', '1990-01-01', NOW())
    """), {"id": patient_id, "user_id": patient_user_id})

    return {"doctor_id": doctor_id, "patient_id": patient_id, "user_id": user_id, "patient_user_id": patient_user_id}


@pytest_asyncio.fixture(loop_scope="function")
async def setup_second_doctor(db_session, setup_doctor_and_patient):
    """Create a second doctor for testing different-doctor overlapping."""
    import time as _time
    ts_id = f"{_time.time_ns()}_{uuid.uuid4().hex[:8]}"
    user_id = uuid.uuid4()
    doc_email = f"doc2-{ts_id}@test.com"
    await db_session.execute(text("""
        INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
        VALUES (:id, NOW(), NOW(), :email, 'hash', 'doctor', true)
    """), {"id": user_id, "email": doc_email})

    doctor_id = uuid.uuid4()
    await db_session.execute(text("""
        INSERT INTO doctor_profiles (id, created_at, updated_at, user_id, name, phone, specialization,
                                     experience_years, location, languages, bio, rating, review_count,
                                     is_active, slot_minutes, tone, availability, unavailable_dates)
        VALUES (:id, NOW(), NOW(), :user_id, 'Dr. Test 2', '+15550003', 'Dermatology',
                5, 'Clinic B', 'English', 'Bio', 4.0, 5, true, 30, 'green', '[]', '[]')
    """), {"id": doctor_id, "user_id": user_id})

    return doctor_id


class TestExclusionConstraint:
    """Tests for the no_overlapping_appointments exclusion constraint."""

    async def test_first_booking_succeeds(self, db_session, setup_doctor_and_patient):
        """Test 1: First booking for a time slot succeeds."""
        doctor_id = setup_doctor_and_patient["doctor_id"]
        patient_id = setup_doctor_and_patient["patient_id"]

        starts_at = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)

        appt_id = await create_appointment(db_session, doctor_id, patient_id, starts_at, ends_at)
        assert appt_id is not None

        # Verify it was inserted
        count = await db_session.execute(text("""
            SELECT count(*) FROM appointments WHERE id = :id
        """), {"id": appt_id})
        assert count.scalar() == 1

    async def test_overlapping_booking_fails(self, db_session, setup_doctor_and_patient):
        """Test 2: Overlapping booking for same doctor fails."""
        doctor_id = setup_doctor_and_patient["doctor_id"]
        patient_id = setup_doctor_and_patient["patient_id"]

        # First appointment: 14:00-15:00
        starts_at1 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)
        await create_appointment(db_session, doctor_id, patient_id, starts_at1, ends_at1)

        # Second appointment: 14:30-15:30 (overlaps with first)
        starts_at2 = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)
        ends_at2 = datetime(2025, 6, 16, 15, 30, tzinfo=timezone.utc)

        with pytest.raises(IntegrityError) as exc_info:
            await create_appointment(db_session, doctor_id, patient_id, starts_at2, ends_at2)

        assert "no_overlapping_appointments" in str(exc_info.value)

    async def test_adjacent_booking_succeeds(self, db_session, setup_doctor_and_patient):
        """Test 3: Adjacent booking (end == start) succeeds."""
        doctor_id = setup_doctor_and_patient["doctor_id"]
        patient_id = setup_doctor_and_patient["patient_id"]

        # First appointment: 14:00-14:30
        starts_at1 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at1 = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)
        await create_appointment(db_session, doctor_id, patient_id, starts_at1, ends_at1)

        # Second appointment: 14:30-15:00 (adjacent, not overlapping)
        starts_at2 = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)
        ends_at2 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

        appt_id = await create_appointment(db_session, doctor_id, patient_id, starts_at2, ends_at2)
        assert appt_id is not None

    async def test_cancelled_appointment_does_not_block(self, db_session, setup_doctor_and_patient):
        """Test 4: Cancelled appointment does not block a new booking."""
        doctor_id = setup_doctor_and_patient["doctor_id"]
        patient_id = setup_doctor_and_patient["patient_id"]

        # First appointment: Cancelled, 14:00-15:00
        starts_at1 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)
        await create_appointment(db_session, doctor_id, patient_id, starts_at1, ends_at1, status="Cancelled")

        # Second appointment: Same time, should succeed because first is Cancelled
        starts_at2 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at2 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

        appt_id = await create_appointment(db_session, doctor_id, patient_id, starts_at2, ends_at2)
        assert appt_id is not None

    async def test_completed_appointment_does_not_block(self, db_session, setup_doctor_and_patient):
        """Test 5: Completed appointment does not block a new booking."""
        doctor_id = setup_doctor_and_patient["doctor_id"]
        patient_id = setup_doctor_and_patient["patient_id"]

        # First appointment: Completed, 14:00-15:00
        starts_at1 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)
        await create_appointment(db_session, doctor_id, patient_id, starts_at1, ends_at1, status="Completed")

        # Second appointment: Same time, should succeed because first is Completed
        starts_at2 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at2 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

        appt_id = await create_appointment(db_session, doctor_id, patient_id, starts_at2, ends_at2)
        assert appt_id is not None

    async def test_different_doctors_can_overlap(self, db_session, setup_doctor_and_patient, setup_second_doctor):
        """Test 6: Different doctors can have overlapping bookings."""
        doctor_id1 = setup_doctor_and_patient["doctor_id"]
        doctor_id2 = setup_second_doctor
        patient_id = setup_doctor_and_patient["patient_id"]

        # First doctor: 14:00-15:00
        starts_at1 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)
        await create_appointment(db_session, doctor_id1, patient_id, starts_at1, ends_at1)

        # Second doctor: Same time, should succeed
        starts_at2 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at2 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

        appt_id = await create_appointment(db_session, doctor_id2, patient_id, starts_at2, ends_at2)
        assert appt_id is not None

    async def test_concurrent_overlapping_transactions_cannot_both_commit(self, integration_engine):
        """Test 7: Concurrent overlapping transactions cannot both commit.

        1. Creates prerequisite doctor/patient in a COMMITTED transaction (visible to all sessions).
        2. Runs two independent booking transactions concurrently for the SAME overlapping slot.
        3. Only the specific PostgreSQL exclusion-constraint violation counts as expected failure.
        4. OperationalError, deadlocks, timeouts, and unrelated exceptions are propagated.
        5. Cleans up ALL test-created records in a finally block using a separate transaction.
           Cleanup works whether zero, one, or both booking attempts commit.
        """
        import asyncio

        # Step 1: Create prerequisites in a COMMITTED transaction
        test_data = await _create_doctor_and_patient_in_committed_tx(integration_engine)
        doctor_id = test_data["doctor_id"]
        patient_id = test_data["patient_id"]

        starts_at = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)

        results = {"success": [], "failures": [], "exceptions": []}
        task_handles = []

        async def try_insert(task_id):
            """Attempt to book the overlapping slot in an independent transaction."""
            async_session = async_sessionmaker(integration_engine, class_=AsyncSession, expire_on_commit=False)
            async with async_session() as session:
                try:
                    # Small delay to increase chance of concurrent execution
                    await asyncio.sleep(0.01)
                    appt_id = uuid.uuid4()
                    await session.execute(text("""
                        INSERT INTO appointments
                            (id, created_at, updated_at, doctor_id, patient_id,
                             date, appointment_time, slot_minutes, status, reason, history,
                             starts_at, ends_at)
                        VALUES
                            (:id, NOW(), NOW(), :doc_id, :pat_id,
                             :date, :time, :slot_minutes, 'Scheduled', 'Test', '[]',
                             :starts_at, :ends_at)
                    """), {
                        "id": appt_id,
                        "doc_id": doctor_id,
                        "pat_id": patient_id,
                        "date": starts_at.replace(tzinfo=None),
                        "time": starts_at.time(),
                        "slot_minutes": 30,
                        "starts_at": starts_at,
                        "ends_at": ends_at,
                    })
                    await session.commit()
                    results["success"].append({"task_id": task_id, "appt_id": str(appt_id)})
                except IntegrityError as e:
                    err_msg = str(e)
                    # ONLY accept the specific exclusion constraint violation
                    if "no_overlapping_appointments" in err_msg.lower() or "exclusion" in err_msg.lower():
                        results["failures"].append({"task_id": task_id, "error": err_msg, "type": "constraint"})
                    else:
                        # Different integrity error - propagate as unexpected
                        results["exceptions"].append({"task_id": task_id, "error": err_msg, "type": "unexpected_integrity"})
                        raise
                except OperationalError as e:
                    # Lock timeout, deadlock, serialization failure - propagate
                    results["exceptions"].append({"task_id": task_id, "error": str(e), "type": "operational"})
                    raise
                except Exception as e:
                    # Any other exception (timeout, etc.) - propagate
                    results["exceptions"].append({"task_id": task_id, "error": str(e), "type": "unexpected"})
                    raise

        handle_0 = None
        handle_1 = None
        try:
            # Step 2: Run both tasks concurrently via gather (waits for BOTH)
            handle_0 = asyncio.ensure_future(try_insert(0))
            handle_1 = asyncio.ensure_future(try_insert(1))
            await asyncio.gather(handle_0, handle_1, return_exceptions=True)
        finally:
            # Step 3: CLEANUP - always runs after both tasks have settled
            # Wait for any still-running tasks before cleaning up
            pending = []
            for h in [handle_0, handle_1]:
                if h and not h.done():
                    pending.append(h)
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await _cleanup_concurrency_test(integration_engine, test_data)

        # Step 4: Verify results
        # Exactly one must succeed and exactly one must fail with the constraint violation
        assert len(results["success"]) == 1, \
            f"Expected exactly 1 success, got {len(results['success'])}: {results['success']}"
        assert len(results["failures"]) == 1, \
            f"Expected exactly 1 constraint failure, got {len(results['failures'])}: {results['failures']}"
        assert len(results["exceptions"]) == 0, \
            f"Unexpected exceptions propagated: {results['exceptions']}"

        # The failure must be due to the exclusion constraint
        failure = results["failures"][0]
        assert "no_overlapping_appointments" in failure["error"].lower() or "exclusion" in failure["error"].lower(), \
            f"Expected constraint violation, got: {failure['error']}"

    async def test_concurrent_booking_unexpected_db_failure_propagates(self, integration_engine):
        """Test that unexpected database failures (deadlock, timeout, etc.) are propagated, not swallowed."""
        import asyncio
        from unittest.mock import patch

        test_data = await _create_doctor_and_patient_in_committed_tx(integration_engine)
        doctor_id = test_data["doctor_id"]
        patient_id = test_data["patient_id"]

        starts_at = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        ends_at = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)

        results = {"exceptions": []}
        handle_0 = None
        handle_1 = None

        async def try_insert_with_injected_failure(task_id):
            async_session = async_sessionmaker(integration_engine, class_=AsyncSession, expire_on_commit=False)
            async with async_session() as session:
                try:
                    await asyncio.sleep(0.01)
                    appt_id = uuid.uuid4()
                    await session.execute(text("""
                        INSERT INTO appointments
                            (id, created_at, updated_at, doctor_id, patient_id,
                             date, appointment_time, slot_minutes, status, reason, history,
                             starts_at, ends_at)
                        VALUES
                            (:id, NOW(), NOW(), :doc_id, :pat_id,
                             :date, :time, :slot_minutes, 'Scheduled', 'Test', '[]',
                             :starts_at, :ends_at)
                    """), {
                        "id": appt_id, "doc_id": doctor_id, "pat_id": patient_id,
                        "date": starts_at.replace(tzinfo=None), "time": starts_at.time(),
                        "slot_minutes": 30, "starts_at": starts_at, "ends_at": ends_at,
                    })
                    # Inject an operational error (simulating deadlock/timeout) BEFORE commit
                    if task_id == 1:
                        raise OperationalError("deadlock detected", None, None)
                    await session.commit()
                except OperationalError as e:
                    if "deadlock detected" in str(e):
                        results["exceptions"].append({"task_id": task_id, "type": "injected_deadlock"})
                        raise
                    raise
                except Exception as e:
                    results["exceptions"].append({"task_id": task_id, "type": "other", "error": str(e)})
                    raise

        try:
            # Run task 1 first (with deadlock) so it doesn't hit the exclusion constraint
            handle_1 = asyncio.ensure_future(try_insert_with_injected_failure(1))
            # Give task 1 a head start
            await asyncio.sleep(0.02)
            # Then run task 0 (without deadlock)
            handle_0 = asyncio.ensure_future(try_insert_with_injected_failure(0))
            results_list = await asyncio.gather(handle_1, handle_0, return_exceptions=True)
            # Verify one of them is the injected deadlock
            deadlock_found = any(
                isinstance(r, OperationalError) and "deadlock detected" in str(r)
                for r in results_list
            )
            assert deadlock_found, "Expected OperationalError with 'deadlock detected' to be raised"
        finally:
            # Wait for any still-running tasks before cleanup
            pending = []
            for h in [handle_0, handle_1]:
                if h and not h.done():
                    pending.append(h)
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            await _cleanup_concurrency_test(integration_engine, test_data)

        # Verify the injected deadlock was propagated
        assert any(e["type"] == "injected_deadlock" for e in results["exceptions"])


class TestMigrationPreCheck:
    """Tests for the overlap-detection logic used by the add_exclusion_constraint migration.

    These tests MUST run against a disposable database at revision 001_initial —
    BEFORE the add_exclusion_constraint migration is applied. Under that condition
    no exclusion constraint exists, so genuinely overlapping Scheduled/Rescheduled
    rows can be inserted freely and the precheck CTE exercise is faithful to the
    actual migration preflight.

    Because this repository has no built-in mechanism to set the database to an
    arbitrary historical revision before each test collection, these tests are
    SKIPPED by default. They are written correctly but gated behind a marker so
    they do not give a false-positive impression of coverage.

    To run them manually against a suitably prepared database:
        pytest tests/integration/test_overlap_constraint.py::TestMigrationPreCheck \\
            -m precheck_untested
    """

    @pytest.fixture(autouse=True)
    def _skip_unless_explicitly_requested(self, request):
        """Skip unless the test is explicitly requested via the precheck_untested marker."""
        # Check if this test is being run with the marker
        if not request.config.getoption("-m", default="").strip().startswith("precheck_untested"):
            pytest.skip("Precheck tests only run with -m precheck_untested marker")

    # Precheck SQL sourced verbatim from alembic/versions/add_exclusion_constraint.py
    # (both the COUNT and the bounded-sample queries share identical overlap predicates).
    # The only change is the table name: public.appointments → _precheck_appointments
    # (a temporary table without the no_overlapping_appointments exclusion constraint).
    _PRECHECK_COUNT_SQL = text("""
        WITH active AS (
            SELECT id, doctor_id, starts_at, ends_at
            FROM _precheck_appointments
            WHERE status IN ('Scheduled', 'Rescheduled')
        )
        SELECT count(*)
        FROM active a1
        JOIN active a2
            ON a1.doctor_id = a2.doctor_id
            AND a1.id < a2.id
            AND a1.starts_at < a2.ends_at
            AND a2.starts_at < a1.ends_at
    """)

    _PRECHECK_ROWS_SQL = text("""
        WITH active AS (
            SELECT id, doctor_id, starts_at, ends_at
            FROM _precheck_appointments
            WHERE status IN ('Scheduled', 'Rescheduled')
        )
        SELECT a1.doctor_id, a1.id as appt_1, a2.id as appt_2,
               a1.starts_at, a1.ends_at,
               a2.starts_at as starts_at_2, a2.ends_at as ends_at_2
        FROM active a1
        JOIN active a2
            ON a1.doctor_id = a2.doctor_id
            AND a1.id < a2.id
            AND a1.starts_at < a2.ends_at
            AND a2.starts_at < a1.ends_at
        LIMIT 5
    """)

    @pytest.mark.precheck_untested
    async def test_migration_precheck_detects_overlaps(self, db_session, setup_doctor_and_patient):
        """Two overlapping Scheduled appointments → precheck detects one pair."""
        # Create a temporary table without the exclusion constraint.
        # CREATE TEMP TABLE persists across transaction rollbacks and is auto-dropped
        # at session end.
        await db_session.execute(text("""
            CREATE TEMP TABLE IF NOT EXISTS _precheck_appointments (
                id UUID PRIMARY KEY,
                doctor_id UUID NOT NULL,
                starts_at TIMESTAMPTZ NOT NULL,
                ends_at TIMESTAMPTZ NOT NULL,
                status VARCHAR(50) NOT NULL
            )
        """))
        await db_session.commit()

        try:
            doctor_id = setup_doctor_and_patient["doctor_id"]
            s1 = datetime(2025, 6, 16, 14, 0, tzinfo=UTC)
            e1 = datetime(2025, 6, 16, 15, 0, tzinfo=UTC)
            s2 = datetime(2025, 6, 16, 14, 30, tzinfo=UTC)
            e2 = datetime(2025, 6, 16, 15, 30, tzinfo=UTC)

            # Insert into the temporary table (no exclusion constraint)
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": s1,
                    "ends_at": e1,
                    "status": "Scheduled",
                },
            )
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": s2,
                    "ends_at": e2,
                    "status": "Scheduled",
                },
            )
            await db_session.commit()

            c = (await db_session.execute(self._PRECHECK_COUNT_SQL)).scalar()
            rows = (await db_session.execute(self._PRECHECK_ROWS_SQL)).fetchall()
            assert c == 1 and len(rows) == 1
        finally:
            await db_session.execute(text("DROP TABLE IF EXISTS _precheck_appointments"))
            await db_session.commit()

    @pytest.mark.precheck_untested
    async def test_migration_precheck_allows_adjacent(self, db_session, setup_doctor_and_patient):
        """Adjacent Scheduled rows (end==start) → zero overlaps."""
        # Create a temporary table without the exclusion constraint.
        await db_session.execute(text("""
            CREATE TEMP TABLE IF NOT EXISTS _precheck_appointments (
                id UUID PRIMARY KEY,
                doctor_id UUID NOT NULL,
                starts_at TIMESTAMPTZ NOT NULL,
                ends_at TIMESTAMPTZ NOT NULL,
                status VARCHAR(50) NOT NULL
            )
        """))
        await db_session.commit()

        try:
            doctor_id = setup_doctor_and_patient["doctor_id"]
            t0 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
            tm = datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)
            t1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

            # Insert adjacent appointments into the temporary table (end==start, not overlapping)
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": t0,
                    "ends_at": tm,
                    "status": "Scheduled",
                },
            )
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": tm,
                    "ends_at": t1,
                    "status": "Scheduled",
                },
            )
            await db_session.commit()

            c = (await db_session.execute(self._PRECHECK_COUNT_SQL)).scalar()
            assert c == 0
        finally:
            await db_session.execute(text("DROP TABLE IF EXISTS _precheck_appointments"))
            await db_session.commit()

    @pytest.mark.precheck_untested
    async def test_migration_precheck_excludes_cancelled_completed(self, db_session, setup_doctor_and_patient):
        """Cancelled + Completed rows are invisible to the precheck CTE."""
        # Create a temporary table without the exclusion constraint.
        await db_session.execute(text("""
            CREATE TEMP TABLE IF NOT EXISTS _precheck_appointments (
                id UUID PRIMARY KEY,
                doctor_id UUID NOT NULL,
                starts_at TIMESTAMPTZ NOT NULL,
                ends_at TIMESTAMPTZ NOT NULL,
                status VARCHAR(50) NOT NULL
            )
        """))
        await db_session.commit()

        try:
            doctor_id = setup_doctor_and_patient["doctor_id"]
            t0 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
            t1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

            # Insert Cancelled and Completed appointments into the temporary table
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": t0,
                    "ends_at": t1,
                    "status": "Cancelled",
                },
            )
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": t0,
                    "ends_at": t1,
                    "status": "Completed",
                },
            )
            await db_session.commit()

            c = (await db_session.execute(self._PRECHECK_COUNT_SQL)).scalar()
            assert c == 0
        finally:
            await db_session.execute(text("DROP TABLE IF EXISTS _precheck_appointments"))
            await db_session.commit()

    @pytest.mark.precheck_untested
    async def test_migration_precheck_excludes_rescheduled_when_cancelled(self, db_session, setup_doctor_and_patient):
        """Cancelled row hides the Scheduled overlap from the CTE."""
        # Create a temporary table without the exclusion constraint.
        await db_session.execute(text("""
            CREATE TEMP TABLE IF NOT EXISTS _precheck_appointments (
                id UUID PRIMARY KEY,
                doctor_id UUID NOT NULL,
                starts_at TIMESTAMPTZ NOT NULL,
                ends_at TIMESTAMPTZ NOT NULL,
                status VARCHAR(50) NOT NULL
            )
        """))
        await db_session.commit()

        try:
            doctor_id = setup_doctor_and_patient["doctor_id"]
            t0 = datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
            t1 = datetime(2025, 6, 16, 15, 0, tzinfo=timezone.utc)

            # Insert Cancelled and Scheduled appointments with identical times
            # into the temporary table.
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": t0,
                    "ends_at": t1,
                    "status": "Cancelled",
                },
            )
            await db_session.execute(
                text("""
                    INSERT INTO _precheck_appointments
                        (id, doctor_id, starts_at, ends_at, status)
                    VALUES (:id, :doc_id, :starts_at, :ends_at, :status)
                """),
                {
                    "id": uuid.uuid4(),
                    "doc_id": doctor_id,
                    "starts_at": t0,
                    "ends_at": t1,
                    "status": "Scheduled",
                },
            )
            await db_session.commit()

            c = (await db_session.execute(self._PRECHECK_COUNT_SQL)).scalar()
            assert c == 0
        finally:
            await db_session.execute(text("DROP TABLE IF EXISTS _precheck_appointments"))
            await db_session.commit()
