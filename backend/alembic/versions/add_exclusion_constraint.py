"""Add PostgreSQL GiST exclusion constraint for appointment overlap prevention.

Revision ID: add_exclusion_constraint
Revises: 001_initial
Create Date: 2026-11-17
"""

import sqlalchemy as sa

from alembic import op

# Revision identifiers, used by Alembic.
revision = "add_exclusion_constraint"
down_revision = "001_initial"
branch_labels = None
depends_on = None

EXPECTED_APPOINTMENT_TIME_COLUMNS = 2


def _build_overlap_precheck_queries() -> tuple[sa.TextClause, sa.TextClause]:
    """Build migration-local overlap queries.

    Keep this SQL inside the historical migration so future application
    refactors cannot break migration reproducibility.
    """
    count_query = sa.text("""
        WITH active AS (
            SELECT id, doctor_id, starts_at, ends_at
            FROM public.appointments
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

    diagnostic_query = sa.text("""
        WITH active AS (
            SELECT id, doctor_id, starts_at, ends_at
            FROM public.appointments
            WHERE status IN ('Scheduled', 'Rescheduled')
        )
        SELECT a1.doctor_id, a1.id AS appt_1, a2.id AS appt_2,
               a1.starts_at, a1.ends_at,
               a2.starts_at AS starts_at_2, a2.ends_at AS ends_at_2
        FROM active a1
        JOIN active a2
            ON a1.doctor_id = a2.doctor_id
            AND a1.id < a2.id
            AND a1.starts_at < a2.ends_at
            AND a2.starts_at < a1.ends_at
        LIMIT 5
    """)

    return count_query, diagnostic_query


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Ensure btree_gist is installed.
    btree_gist_available = bind.execute(
        sa.text("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
    ).scalar()

    if not btree_gist_available:
        # btree_gist supports transactional CREATE EXTENSION.
        bind.execute(sa.text("CREATE EXTENSION btree_gist"))

    # 2. Verify starts_at and ends_at columns exist and have correct types.
    # Only inspect the public schema to avoid picking up orphaned objects.
    columns = bind.execute(
        sa.text("""
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'appointments'
              AND column_name IN ('starts_at', 'ends_at')
        """)
    ).fetchall()

    if len(columns) != EXPECTED_APPOINTMENT_TIME_COLUMNS:
        raise RuntimeError(
            f"Expected starts_at and ends_at columns in public.appointments table, "
            f"found: {[column[0] for column in columns]}"
        )

    for col_name, data_type, is_nullable in columns:
        if data_type != "timestamp with time zone":
            raise RuntimeError(
                f"Column {col_name} has type {data_type}, expected 'timestamp with time zone'"
            )

        if is_nullable != "NO":
            raise RuntimeError(f"Column {col_name} is nullable, expected NOT NULL")

    # Validate doctor_id exists, is NOT NULL, and is UUID-typed for GiST matching.
    col_info = bind.execute(
        sa.text("""
            SELECT column_name, data_type, is_nullable, udt_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'appointments'
              AND column_name = 'doctor_id'
        """)
    ).fetchone()

    if col_info is None:
        raise RuntimeError("Column doctor_id not found in public.appointments")

    _, _, col_nullable, col_udt = col_info

    if col_nullable != "NO":
        raise RuntimeError("Column doctor_id must be NOT NULL")

    if col_udt != "uuid":
        raise RuntimeError(f"Column doctor_id has unexpected type '{col_udt}', expected 'uuid'")

    # 3. Detect existing overlapping appointments.
    # Half-open intervals [start, end) allow adjacent appointments.
    count_query, diagnostic_query = _build_overlap_precheck_queries()

    total_count = bind.execute(count_query).scalar_one()
    sample = bind.execute(diagnostic_query).fetchall()

    if total_count > 0:
        rows = ", ".join(
            f"doctor={overlap.doctor_id} "
            f"appt1={overlap.appt_1} "
            f"[{overlap.starts_at},{overlap.ends_at}) "
            f"appt2={overlap.appt_2} "
            f"[{overlap.starts_at_2},{overlap.ends_at_2})"
            for overlap in sample
        )

        raise RuntimeError(
            f"Cannot create exclusion constraint: {total_count} existing overlapping "
            f"appointment pair(s) found. Resolve overlaps before applying this migration. "
            f"Sample overlaps: {rows}"
        )

    # 4. Create the exclusion constraint.
    # Same doctor + overlapping half-open time ranges are rejected.
    # Cancelled and Completed appointments are excluded.
    bind.execute(
        sa.text("""
            ALTER TABLE public.appointments
            ADD CONSTRAINT no_overlapping_appointments
            EXCLUDE USING gist (
                doctor_id WITH =,
                tstzrange(starts_at, ends_at, '[)') WITH &&
            )
            WHERE (status IN ('Scheduled', 'Rescheduled'))
        """)
    )


def downgrade() -> None:
    # Drop the exclusion constraint only.
    op.execute("ALTER TABLE public.appointments DROP CONSTRAINT no_overlapping_appointments")

    # Do not drop btree_gist; other objects may depend on it.
