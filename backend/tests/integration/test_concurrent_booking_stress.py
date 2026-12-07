"""Concurrent Appointment Booking Stress Test for MediSlot.

Verifies that the PostgreSQL exclusion constraint prevents two patients
from booking overlapping appointments for the same doctor simultaneously.

Runs 20 concurrent races using independent database sessions.

This is a permanent regression test and must remain in the test suite.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
)

logger = logging.getLogger(__name__)

# Configuration
NUM_RACES = 20
CONCURRENT_TASKS = 2

# PostgreSQL SQLSTATE codes
EXCLUSION_VIOLATION = "23P01"
DEADLOCK_DETECTED = "40P01"


def _get_sqlstate(error: Exception) -> str | None:
    """Extract SQLSTATE from SQLAlchemy/asyncpg exception wrappers."""
    current = error
    visited = set()

    while current is not None and id(current) not in visited:
        visited.add(id(current))

        sqlstate = getattr(current, "sqlstate", None)
        if sqlstate:
            return sqlstate

        current = (
            getattr(current, "orig", None)
            or getattr(current, "__cause__", None)
            or getattr(current, "__context__", None)
        )

    return None


def _classify_database_error(error: Exception) -> str:
    """Classify PostgreSQL errors without relying only on exception types."""
    sqlstate = _get_sqlstate(error)
    message = str(error).lower()

    if sqlstate == DEADLOCK_DETECTED or "deadlock detected" in message:
        return "deadlock"

    if (
        sqlstate == EXCLUSION_VIOLATION
        or "no_overlapping_appointments" in message
        or "exclusion constraint" in message
    ):
        return "constraint_failure"

    return "other"


async def _create_doctor_and_patients(
    engine: AsyncEngine,
    num_patients: int = 2,
) -> dict:
    """Create a doctor and patients in a committed transaction."""
    import time as _time

    ts_id = f"{_time.time_ns()}_{uuid.uuid4().hex[:8]}"

    async with engine.begin() as conn:
        doctor_user_id = uuid.uuid4()
        doc_email = f"doc-{ts_id}@test.com"

        await conn.execute(
            text("""
                INSERT INTO users (
                    id, created_at, updated_at, email,
                    password_hash, role, is_active
                )
                VALUES (
                    :id, NOW(), NOW(), :email,
                    'hash', 'DOCTOR', true
                )
            """),
            {"id": doctor_user_id, "email": doc_email},
        )

        doctor_id = uuid.uuid4()

        await conn.execute(
            text("""
                INSERT INTO doctor_profiles (
                    id, created_at, updated_at, user_id, name,
                    phone, specialization, experience_years,
                    location, languages, bio, rating, review_count,
                    is_active, slot_minutes, tone, availability,
                    unavailable_dates
                )
                VALUES (
                    :id, NOW(), NOW(), :user_id, 'Dr. Stress Test',
                    '+15550001', 'Cardiology', 10,
                    'Clinic A', 'English', 'Bio', 4.5, 10,
                    true, 30, 'blue', '[]', '[]'
                )
            """),
            {"id": doctor_id, "user_id": doctor_user_id},
        )

        patient_ids = []
        patient_user_ids = []

        for i in range(num_patients):
            patient_user_id = uuid.uuid4()
            patient_id = uuid.uuid4()

            await conn.execute(
                text("""
                    INSERT INTO users (
                        id, created_at, updated_at, email,
                        password_hash, role, is_active
                    )
                    VALUES (
                        :id, NOW(), NOW(), :email,
                        'hash', 'PATIENT', true
                    )
                """),
                {
                    "id": patient_user_id,
                    "email": f"pat{i}-{ts_id}@test.com",
                },
            )

            await conn.execute(
                text("""
                    INSERT INTO patient_profiles (
                        id, created_at, updated_at, user_id,
                        name, phone, date_of_birth, registered_on
                    )
                    VALUES (
                        :id, NOW(), NOW(), :user_id,
                        :name, '+15550002', '1990-01-01', NOW()
                    )
                """),
                {
                    "id": patient_id,
                    "user_id": patient_user_id,
                    "name": f"Test Patient {i}",
                },
            )

            patient_ids.append(patient_id)
            patient_user_ids.append(patient_user_id)

    return {
        "doctor_id": doctor_id,
        "patient_ids": patient_ids,
        "appointment_ids": [],
        "doctor_user_id": doctor_user_id,
        "patient_user_ids": patient_user_ids,
        "doc_email": doc_email,
    }


async def _cleanup_stress_test(
    engine: AsyncEngine,
    test_data: dict,
) -> None:
    """Delete all records created by the stress test."""
    async with engine.begin() as conn:
        appointment_ids = test_data["appointment_ids"]
        if appointment_ids:
            placeholders = ", ".join(f":aid{i}" for i in range(len(appointment_ids)))
            await conn.execute(
                text(f"DELETE FROM appointments WHERE id IN ({placeholders})"),
                {f"aid{i}": appointment_id for i, appointment_id in enumerate(appointment_ids)},
            )

        await conn.execute(
            text("""
                DELETE FROM doctor_profiles
                WHERE id = :id
            """),
            {"id": test_data["doctor_id"]},
        )

        for patient_id in test_data["patient_ids"]:
            await conn.execute(
                text("""
                    DELETE FROM patient_profiles
                    WHERE id = :id
                """),
                {"id": patient_id},
            )

        user_ids = [test_data["doctor_user_id"]] + test_data["patient_user_ids"]

        placeholders = ", ".join(f":uid{i}" for i in range(len(user_ids)))

        await conn.execute(
            text(f"DELETE FROM users WHERE id IN ({placeholders})"),
            {f"uid{i}": user_id for i, user_id in enumerate(user_ids)},
        )


async def _cleanup_preserving_primary_failure(
    engine: AsyncEngine,
    test_data: dict,
    primary_error: BaseException | None,
) -> bool:
    try:
        await _cleanup_stress_test(engine, test_data)
    except Exception as cleanup_error:
        if primary_error is None:
            raise
        primary_error.add_note(
            f"Stress-test cleanup also failed: {type(cleanup_error).__name__}: {cleanup_error}"
        )
        return False
    return True


async def _run_single_race(
    engine: AsyncEngine,
    test_data: dict,
    race_num: int,
    starts_at: datetime,
    ends_at: datetime,
) -> dict:
    """Run two simultaneous booking attempts in separate sessions."""
    results = {
        "race_num": race_num,
        "successes": [],
        "constraint_failures": [],
        "deadlocks": [],
        "other_errors": [],
    }

    async_session = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async def try_book(task_id: int, patient_idx: int) -> None:
        appt_id = uuid.uuid4()
        test_data["appointment_ids"].append(appt_id)
        patient_id = test_data["patient_ids"][patient_idx]

        try:
            async with async_session() as session:
                # Keep both transactions close to the same start time.
                await asyncio.sleep(0.001 * (task_id + 1))

                await session.execute(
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
                            :doc_id, :pat_id,
                            :date, :time, :slot_minutes,
                            'Scheduled', 'Stress Test', '[]',
                            :starts_at, :ends_at
                        )
                    """),
                    {
                        "id": appt_id,
                        "doc_id": test_data["doctor_id"],
                        "pat_id": patient_id,
                        "date": starts_at.replace(tzinfo=None),
                        "time": starts_at.time(),
                        "slot_minutes": int((ends_at - starts_at).total_seconds() / 60),
                        "starts_at": starts_at,
                        "ends_at": ends_at,
                    },
                )

                await session.commit()

                results["successes"].append(
                    {
                        "task_id": task_id,
                        "patient_idx": patient_idx,
                        "appt_id": str(appt_id),
                    }
                )

        except Exception as error:
            category = _classify_database_error(error)
            sqlstate = _get_sqlstate(error)

            error_record = {
                "task_id": task_id,
                "patient_idx": patient_idx,
                "error": str(error),
                "sqlstate": sqlstate,
            }

            results[
                "constraint_failures"
                if category == "constraint_failure"
                else "deadlocks"
                if category == "deadlock"
                else "other_errors"
            ].append(error_record)

    barrier = asyncio.Barrier(CONCURRENT_TASKS)

    async def synchronized_booking(
        task_id: int,
        patient_idx: int,
    ) -> None:
        await barrier.wait()
        await try_book(task_id, patient_idx)

    tasks = [
        asyncio.create_task(synchronized_booking(0, 0)),
        asyncio.create_task(synchronized_booking(1, 1)),
    ]

    # Do not silently discard unexpected task exceptions.
    task_results = await asyncio.gather(
        *tasks,
        return_exceptions=True,
    )

    for task_id, task_result in enumerate(task_results):
        if isinstance(task_result, BaseException):
            results["other_errors"].append(
                {
                    "task_id": task_id,
                    "error": repr(task_result),
                    "type": type(task_result).__name__,
                }
            )

    return results


def _print_stress_test_summary(
    total_successes: int,
    total_constraint_failures: int,
    total_deadlocks: int,
    total_other_errors: int,
    duplicate_appointments: int,
) -> bool:
    """Log aggregate stress-test results and return whether they passed."""
    logger.info("%s", "=" * 60)
    logger.info("STRESS TEST SUMMARY")
    logger.info("%s", "=" * 60)
    logger.info("Total races:            %s", NUM_RACES)
    logger.info("Total successes:        %s", total_successes)
    logger.info("Total constraint fails: %s", total_constraint_failures)
    logger.info("Total deadlocks:        %s", total_deadlocks)
    logger.info("Total other errors:     %s", total_other_errors)
    logger.info("Duplicate appts in DB:  %s", duplicate_appointments)
    logger.info("Expected successes:     %s", NUM_RACES)
    logger.info("Expected failed attempts: %s", NUM_RACES)

    success = (
        total_successes == NUM_RACES
        and total_constraint_failures + total_deadlocks == NUM_RACES
        and total_other_errors == 0
        and duplicate_appointments == 0
    )

    logger.info("OVERALL: %s", "PASS" if success else "FAIL")
    return success


async def run_stress_test(engine: AsyncEngine) -> dict:
    """Run all concurrent appointment booking races."""
    logger.info("%s", "=" * 60)
    logger.info("CONCURRENT APPOINTMENT BOOKING STRESS TEST")
    logger.info(
        "Races: %s, Concurrent tasks per race: %s",
        NUM_RACES,
        CONCURRENT_TASKS,
    )
    logger.info("%s", "=" * 60)

    test_data = await _create_doctor_and_patients(
        engine,
        num_patients=CONCURRENT_TASKS,
    )

    logger.info("Created doctor: %s", test_data["doctor_id"])
    logger.info("Created patients: %s", test_data["patient_ids"])

    all_results = []
    total_successes = 0
    total_constraint_failures = 0
    total_deadlocks = 0
    total_other_errors = 0
    duplicate_appointments = 0

    primary_error: BaseException | None = None
    try:
        for race_num in range(1, NUM_RACES + 1):
            days_ahead = 30 + race_num

            starts_at = (datetime.now(UTC) + timedelta(days=days_ahead)).replace(
                hour=14,
                minute=0,
                second=0,
                microsecond=0,
            )

            ends_at = starts_at + timedelta(minutes=30)

            race_results = await _run_single_race(
                engine,
                test_data,
                race_num,
                starts_at,
                ends_at,
            )

            all_results.append(race_results)

            successes = len(race_results["successes"])
            failures = len(race_results["constraint_failures"])
            deadlocks = len(race_results["deadlocks"])
            other_errors = len(race_results["other_errors"])

            total_successes += successes
            total_constraint_failures += failures
            total_deadlocks += deadlocks
            total_other_errors += other_errors

            expected_one_winner = successes == 1 and failures + deadlocks == 1 and other_errors == 0

            if expected_one_winner:
                loser_type = "exclusion violation" if failures == 1 else "deadlock"
                logger.info(
                    "Race %2d: PASS - 1 success, 1 %s",
                    race_num,
                    loser_type,
                )
            else:
                logger.info(
                    "Race %2d: FAIL - %s successes, "
                    "%s constraint failures, %s deadlocks, "
                    "%s other errors",
                    race_num,
                    successes,
                    failures,
                    deadlocks,
                    other_errors,
                )

            async with engine.connect() as conn:
                count = await conn.execute(
                    text("""
                        SELECT count(*)
                        FROM appointments
                        WHERE doctor_id = :doc_id
                          AND starts_at = :starts_at
                          AND ends_at = :ends_at
                    """),
                    {
                        "doc_id": test_data["doctor_id"],
                        "starts_at": starts_at,
                        "ends_at": ends_at,
                    },
                )

                appt_count = count.scalar_one()

                if appt_count > 1:
                    logger.error(
                        "Race %2d: DB VERIFICATION FAIL - %s appointments!",
                        race_num,
                        appt_count,
                    )
                    duplicate_appointments += appt_count - 1

    except BaseException as error:
        primary_error = error
        raise
    finally:
        cleanup_succeeded = await _cleanup_preserving_primary_failure(
            engine,
            test_data,
            primary_error,
        )
        if cleanup_succeeded:
            logger.info("Cleanup complete.")

    success = _print_stress_test_summary(
        total_successes,
        total_constraint_failures,
        total_deadlocks,
        total_other_errors,
        duplicate_appointments,
    )

    return {
        "success": success,
        "num_races": NUM_RACES,
        "total_successes": total_successes,
        "total_constraint_failures": total_constraint_failures,
        "total_deadlocks": total_deadlocks,
        "total_other_errors": total_other_errors,
        "duplicate_appointments": duplicate_appointments,
        "race_results": all_results,
    }


@pytest.mark.asyncio
async def test_concurrent_booking_stress(integration_engine):
    """Permanent regression test for concurrent appointment booking."""
    result = await run_stress_test(integration_engine)
    assert result["success"], f"Stress test failed: {result}"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
