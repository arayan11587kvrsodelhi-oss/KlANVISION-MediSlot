import uuid

import pytest

from app.db.migration_precheck import (
    UnsupportedPrecheckTableError,
    build_overlap_precheck_queries,
)
from tests.integration import test_concurrent_booking_stress as stress_test


def test_overlap_precheck_rejects_unapproved_table_names():
    with pytest.raises(UnsupportedPrecheckTableError, match="approved precheck source"):
        build_overlap_precheck_queries("public.users")


@pytest.mark.parametrize(
    "appointments_table",
    ["public.appointments", "_precheck_appointments"],
)
def test_overlap_precheck_queries_use_approved_table(appointments_table):
    count_query, diagnostic_query = build_overlap_precheck_queries(appointments_table)

    assert f"FROM {appointments_table}" in str(count_query)
    assert f"FROM {appointments_table}" in str(diagnostic_query)


@pytest.mark.asyncio
async def test_stress_failure_is_preserved_when_cleanup_also_fails(monkeypatch, capsys):
    primary_error = ValueError("booking race failed")
    cleanup_message = "cleanup failed"
    test_data = {
        "doctor_id": uuid.uuid4(),
        "patient_ids": [uuid.uuid4()],
        "appointment_ids": [],
    }

    async def create_test_data(*_args, **_kwargs):
        return test_data

    async def fail_booking(*_args, **_kwargs):
        raise primary_error

    async def fail_cleanup(*_args, **_kwargs):
        raise RuntimeError(cleanup_message)

    monkeypatch.setattr(
        stress_test,
        "_create_doctor_and_patients",
        create_test_data,
    )
    monkeypatch.setattr(stress_test, "_run_single_race", fail_booking)
    monkeypatch.setattr(stress_test, "_cleanup_stress_test", fail_cleanup)

    with pytest.raises(ValueError) as exc_info:
        await stress_test.run_stress_test(engine=None)

    assert exc_info.value is primary_error
    assert any(
        "Stress-test cleanup also failed: RuntimeError: cleanup failed" in note
        for note in primary_error.__notes__
    )
    assert "Cleanup complete." not in capsys.readouterr().out


@pytest.mark.asyncio
async def test_stress_cleanup_failure_without_primary_error_is_raised(monkeypatch):
    cleanup_error = RuntimeError("cleanup failed")

    async def fail_cleanup(*_args, **_kwargs):
        raise cleanup_error

    monkeypatch.setattr(stress_test, "_cleanup_stress_test", fail_cleanup)

    with pytest.raises(RuntimeError) as exc_info:
        await stress_test._cleanup_preserving_primary_failure(
            engine=None,
            test_data={},
            primary_error=None,
        )

    assert exc_info.value is cleanup_error


@pytest.mark.asyncio
async def test_stress_cleanup_deletes_only_attempted_appointment_ids():
    appointment_ids = [uuid.uuid4(), uuid.uuid4()]
    doctor_id = uuid.uuid4()
    patient_id = uuid.uuid4()
    doctor_user_id = uuid.uuid4()
    patient_user_id = uuid.uuid4()
    statements = []

    class Connection:
        async def execute(self, statement, params=None):
            statements.append((" ".join(str(statement).split()), params))

    class Transaction:
        async def __aenter__(self):
            return Connection()

        async def __aexit__(self, *_args):
            return False

    class Engine:
        def begin(self):
            return Transaction()

    await stress_test._cleanup_stress_test(
        Engine(),
        {
            "appointment_ids": appointment_ids,
            "doctor_id": doctor_id,
            "patient_ids": [patient_id],
            "doctor_user_id": doctor_user_id,
            "patient_user_ids": [patient_user_id],
        },
    )

    appointment_statement, appointment_params = statements[0]
    assert appointment_statement == ("DELETE FROM appointments WHERE id IN (:aid0, :aid1)")
    assert appointment_params == {
        "aid0": appointment_ids[0],
        "aid1": appointment_ids[1],
    }
