"""Shared SQL for the appointment-overlap migration precheck."""

from sqlalchemy import text
from sqlalchemy.sql.elements import TextClause

_ALLOWED_APPOINTMENT_TABLES = frozenset({"public.appointments", "_precheck_appointments"})


class UnsupportedPrecheckTableError(ValueError):
    """Raised when the precheck is asked to query an unapproved table."""

    def __init__(self) -> None:
        super().__init__("The appointment table must be an approved precheck source.")


def build_overlap_precheck_queries(
    appointments_table: str,
) -> tuple[TextClause, TextClause]:
    """Build the count and diagnostic queries used by the exclusion migration."""
    if appointments_table not in _ALLOWED_APPOINTMENT_TABLES:
        raise UnsupportedPrecheckTableError

    count_query = text(f"""
        WITH active AS (
            SELECT id, doctor_id, starts_at, ends_at
            FROM {appointments_table}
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

    diagnostic_query = text(f"""
        WITH active AS (
            SELECT id, doctor_id, starts_at, ends_at
            FROM {appointments_table}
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

    return count_query, diagnostic_query
