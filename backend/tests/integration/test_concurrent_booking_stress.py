"""
Concurrent Appointment Booking Stress Test for MediSlot.

This test verifies that the PostgreSQL exclusion constraint prevents
two or more patients from booking the same doctor's appointment slot
at the same time.

Runs 20+ concurrent races with separate database connections.

This is a permanent regression test that must remain in the test suite.
"""

import asyncio
import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession, AsyncEngine
from sqlalchemy.exc import IntegrityError, OperationalError
import asyncpg
import pytest
import pytest_asyncio


# Configuration
NUM_RACES = 20
CONCURRENT_TASKS = 2  # Two patients trying to book the same slot


async def _create_doctor_and_patients(engine: AsyncEngine, num_patients: int = 2) -> dict:
    """Create doctor and multiple patients in a COMMITTED transaction."""
    import time as _time
    ts_id = f"{_time.time_ns()}_{uuid.uuid4().hex[:8]}"
    test_id = f"stress_test_{ts_id}"

    async with engine.connect() as conn:
        async with conn.begin() as tx:
            # Create doctor user
            doctor_user_id = uuid.uuid4()
            doc_email = f"doc-{ts_id}@test.com"
            await conn.execute(text("""
                INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
                VALUES (:id, NOW(), NOW(), :email, 'hash', 'doctor', true)
            """), {"id": doctor_user_id, "email": doc_email})

            # Create doctor profile
            doctor_id = uuid.uuid4()
            await conn.execute(text("""
                INSERT INTO doctor_profiles (id, created_at, updated_at, user_id, name, phone, specialization,
                                             experience_years, location, languages, bio, rating, review_count,
                                             is_active, slot_minutes, tone, availability, unavailable_dates)
                VALUES (:id, NOW(), NOW(), :user_id, 'Dr. Stress Test', '+15550001', 'Cardiology',
                        10, 'Clinic A', 'English', 'Bio', 4.5, 10, true, 30, 'blue', '[]', '[]')
            """), {"id": doctor_id, "user_id": doctor_user_id})

            # Create multiple patients
            patient_ids = []
            patient_user_ids = []
            for i in range(num_patients):
                patient_user_id = uuid.uuid4()
                pat_email = f"pat{i}-{ts_id}@test.com"
                await conn.execute(text("""
                    INSERT INTO users (id, created_at, updated_at, email, password_hash, role, is_active)
                    VALUES (:id, NOW(), NOW(), :email, 'hash', 'patient', true)
                """), {"id": patient_user_id, "email": pat_email})

                patient_id = uuid.uuid4()
                await conn.execute(text("""
                    INSERT INTO patient_profiles (id, created_at, updated_at, user_id, name, phone, date_of_birth, registered_on)
                    VALUES (:id, NOW(), NOW(), :user_id, :name, '+15550002', '1990-01-01', NOW())
                """), {"id": patient_id, "user_id": patient_user_id, "name": f"Test Patient {i}"})

                patient_ids.append(patient_id)
                patient_user_ids.append(patient_user_id)

            await tx.commit()

    return {
        "test_id": test_id,
        "doctor_id": doctor_id,
        "patient_ids": patient_ids,
        "doctor_user_id": doctor_user_id,
        "patient_user_ids": patient_user_ids,
        "doc_email": doc_email,
    }


async def _cleanup_stress_test(engine: AsyncEngine, test_data: dict) -> None:
    """Clean up all records created by the stress test."""
    async with engine.connect() as conn:
        async with conn.begin() as tx:
            # Delete appointments first
            await conn.execute(text("""
                DELETE FROM appointments
                WHERE doctor_id = :doctor_id
            """), {"doctor_id": test_data["doctor_id"]})

            # Delete doctor profile
            await conn.execute(text("""
                DELETE FROM doctor_profiles WHERE id = :id
            """), {"id": test_data["doctor_id"]})

            # Delete patient profiles
            for patient_id in test_data["patient_ids"]:
                await conn.execute(text("""
                    DELETE FROM patient_profiles WHERE id = :id
                """), {"id": patient_id})

            # Delete users
            user_ids = [test_data["doctor_user_id"]] + test_data["patient_user_ids"]
            if user_ids:
                placeholders = ", ".join([f":uid{i}" for i in range(len(user_ids))])
                await conn.execute(text(f"""
                    DELETE FROM users WHERE id IN ({placeholders})
                """), {f"uid{i}": uid for i, uid in enumerate(user_ids)})

            await tx.commit()


async def _run_single_race(
    engine: AsyncEngine,
    test_data: dict,
    race_num: int,
    starts_at: datetime,
    ends_at: datetime
) -> dict:
    """Run a single concurrent booking race between two patients."""
    doctor_id = test_data["doctor_id"]
    patient_ids = test_data["patient_ids"]

    results = {
        "race_num": race_num,
        "successes": [],
        "constraint_failures": [],
        "deadlocks": [],
        "other_errors": [],
    }

    async def try_book(task_id: int, patient_idx: int):
        """Attempt to book the slot in an independent transaction."""
        async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        async with async_session() as session:
            try:
                # Small delay to increase concurrency window
                await asyncio.sleep(0.001 * (task_id + 1))
                
                appt_id = uuid.uuid4()
                patient_id = patient_ids[patient_idx]
                
                await session.execute(text("""
                    INSERT INTO appointments
                        (id, created_at, updated_at, doctor_id, patient_id,
                         date, appointment_time, slot_minutes, status, reason, history,
                         starts_at, ends_at)
                    VALUES
                        (:id, NOW(), NOW(), :doc_id, :pat_id,
                         :date, :time, :slot_minutes, 'Scheduled', 'Stress Test', '[]',
                         :starts_at, :ends_at)
                """), {
                    "id": appt_id,
                    "doc_id": doctor_id,
                    "pat_id": patient_id,
                    "date": starts_at.replace(tzinfo=None),
                    "time": starts_at.time(),
                    "slot_minutes": int((ends_at - starts_at).total_seconds() / 60),
                    "starts_at": starts_at,
                    "ends_at": ends_at,
                })
                await session.commit()
                results["successes"].append({
                    "task_id": task_id,
                    "patient_idx": patient_idx,
                    "appt_id": str(appt_id)
                })
            except IntegrityError as e:
                err_msg = str(e)
                if "no_overlapping_appointments" in err_msg.lower() or "exclusion" in err_msg.lower():
                    results["constraint_failures"].append({
                        "task_id": task_id,
                        "patient_idx": patient_idx,
                        "error": err_msg
                    })
                else:
                    results["other_errors"].append({
                        "task_id": task_id,
                        "patient_idx": patient_idx,
                        "error": err_msg,
                        "type": "unexpected_integrity"
                    })
            except (OperationalError, asyncpg.exceptions.PostgresError) as e:
                err_msg = str(e)
                if "deadlock detected" in err_msg.lower():
                    results["deadlocks"].append({
                        "task_id": task_id,
                        "patient_idx": patient_idx,
                        "error": err_msg
                    })
                else:
                    results["other_errors"].append({
                        "task_id": task_id,
                        "patient_idx": patient_idx,
                        "error": err_msg,
                        "type": "operational"
                    })
            except Exception as e:
                results["other_errors"].append({
                    "task_id": task_id,
                    "patient_idx": patient_idx,
                    "error": str(e),
                    "type": "unexpected"
                })

    # Run both patients concurrently with deterministic barrier
    barrier = asyncio.Barrier(CONCURRENT_TASKS)
    
    async def try_book_with_barrier(task_id: int, patient_idx: int):
        await barrier.wait()  # Synchronize start
        await try_book(task_id, patient_idx)
    
    handle_0 = asyncio.ensure_future(try_book_with_barrier(0, 0))
    handle_1 = asyncio.ensure_future(try_book_with_barrier(1, 1))
    
    await asyncio.gather(handle_0, handle_1, return_exceptions=True)
    
    return results


async def run_stress_test(engine: AsyncEngine) -> dict:
    """Run the full stress test with multiple races."""
    print(f"\n{'='*60}")
    print(f"CONCURRENT APPOINTMENT BOOKING STRESS TEST")
    print(f"Races: {NUM_RACES}, Concurrent tasks per race: {CONCURRENT_TASKS}")
    print(f"{'='*60}")
    
    # Create shared doctor and patients
    test_data = await _create_doctor_and_patients(engine, num_patients=2)
    print(f"Created doctor: {test_data['doctor_id']}")
    print(f"Created patients: {test_data['patient_ids']}")
    
    all_results = []
    total_successes = 0
    total_constraint_failures = 0
    total_deadlocks = 0
    total_other_errors = 0
    duplicate_appointments = 0
    
    try:
        for race_num in range(1, NUM_RACES + 1):
            # Use a fresh future slot for each race
            days_ahead = 30 + race_num  # Spread out over 30+ days
            starts_at = datetime.now(timezone.utc) + timedelta(days=days_ahead)
            # Normalize to hour boundary
            starts_at = starts_at.replace(hour=14, minute=0, second=0, microsecond=0)
            ends_at = starts_at + timedelta(minutes=30)
            
            race_results = await _run_single_race(
                engine, test_data, race_num, starts_at, ends_at
            )
            
            all_results.append(race_results)
            
            # Count results
            successes = len(race_results["successes"])
            failures = len(race_results["constraint_failures"])
            deadlocks = len(race_results["deadlocks"])
            other_errors = len(race_results["other_errors"])
            
            total_successes += successes
            total_constraint_failures += failures
            total_deadlocks += deadlocks
            total_other_errors += other_errors
            
            # Verify exactly one success per race
            if successes != 1:
                print(f"  Race {race_num:2d}: FAIL - {successes} successes, {failures} constraint failures, {deadlocks} deadlocks, {other_errors} other errors")
                duplicate_appointments += max(0, successes - 1)
            elif failures != 1:
                # Deadlocks are acceptable in concurrent scenarios
                print(f"  Race {race_num:2d}: PASS - 1 success, 1 constraint failure or deadlock")
            else:
                print(f"  Race {race_num:2d}: PASS - 1 success, 1 constraint failure")
                
            # Verify no duplicate appointments in DB
            async with engine.connect() as conn:
                count = await conn.execute(text("""
                    SELECT count(*) FROM appointments 
                    WHERE doctor_id = :doc_id AND starts_at = :starts_at AND ends_at = :ends_at
                """), {"doc_id": test_data["doctor_id"], "starts_at": starts_at, "ends_at": ends_at})
                appt_count = count.scalar()
                if appt_count > 1:
                    print(f"  Race {race_num:2d}: DB VERIFICATION FAIL - {appt_count} appointments in DB!")
                    duplicate_appointments += appt_count - 1
    
    finally:
        # Cleanup
        await _cleanup_stress_test(engine, test_data)
        print(f"\nCleanup complete.")
    
    # Summary
    print(f"\n{'='*60}")
    print(f"STRESS TEST SUMMARY")
    print(f"{'='*60}")
    print(f"Total races:           {NUM_RACES}")
    print(f"Total successes:       {total_successes}")
    print(f"Total constraint fails: {total_constraint_failures}")
    print(f"Total deadlocks:       {total_deadlocks}")
    print(f"Total other errors:    {total_other_errors}")
    print(f"Duplicate appts in DB: {duplicate_appointments}")
    print(f"Expected successes:    {NUM_RACES} (1 per race)")
    print(f"Expected fails:        {NUM_RACES} (1 per race)")
    
    success = (
        total_successes == NUM_RACES and
        total_constraint_failures + total_deadlocks == NUM_RACES and
        total_other_errors == 0 and
        duplicate_appointments == 0
    )
    
    print(f"\nOVERALL: {'PASS' if success else 'FAIL'}")
    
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
    """Run the concurrent booking stress test.

    This is a permanent regression test for concurrent appointment booking.
    It uses separate SQLAlchemy sessions and database connections for each
    concurrent booking attempt, with deterministic synchronization barriers.
    """
    result = await run_stress_test(integration_engine)
    assert result["success"], f"Stress test failed: {result}"


if __name__ == "__main__":
    # Allow running directly with pytest
    pytest.main([__file__, "-v", "-s"])