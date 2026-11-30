"""Add PostgreSQL GiST exclusion constraint for appointment overlap prevention.

Revision ID: add_exclusion_constraint
Revises: 001_initial
Create Date: 2026-11-17
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "add_exclusion_constraint"
down_revision = "001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Verify btree_gist extension is available, install if not (requires autocommit)
    btree_gist_available = bind.execute(
        sa.text("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
    ).scalar()
    if not btree_gist_available:
        # CREATE EXTENSION cannot run in a transaction block, use autocommit
        bind.execute(sa.text("CREATE EXTENSION btree_gist").execution_options(autocommit=True))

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

    if len(columns) != 2:
        raise RuntimeError(
            f"Expected starts_at and ends_at columns in public.appointments table, "
            f"found: {[c[0] for c in columns]}"
        )

    for col_name, data_type, is_nullable in columns:
        if data_type != "timestamp with time zone":
            raise RuntimeError(
                f"Column {col_name} has type {data_type}, expected 'timestamp with time zone'"
            )
        if is_nullable != "NO":
            raise RuntimeError(
                f"Column {col_name} is nullable, expected NOT NULL"
            )

    # Validate doctor_id exists, is NOT NULL, and is uuid-typed for GiST (=) matching.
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

    # 3. Count total overlapping pairs; collect up to 5 diagnostic rows.
    # Uses half-open interval [start, end): adjacent appointments (end=start) are NOT overlaps.
    total_count = bind.execute(
        sa.text("""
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
    ).scalar_one()
    sample = bind.execute(
        sa.text("""
            WITH active AS (
                SELECT id, doctor_id, starts_at, ends_at
                FROM public.appointments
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
    ).fetchall()

    if total_count > 0:
        rows = ", ".join(
            f"doctor={o.doctor_id} appt1={o.appt_1} [{o.starts_at},{o.ends_at}) "
            f"appt2={o.appt_2} [{o.starts_at_2},{o.ends_at_2})"
            for o in sample
        )
        raise RuntimeError(
            f"Cannot create exclusion constraint: {total_count} existing overlapping "
            f"appointment pair(s) found. Resolve overlaps before applying this migration. "
            f"Sample overlaps: {rows}"
        )

    # 4. Create the exclusion constraint
    # doctor_id WITH =  enforces same-doctor matching
    # tstzrange(..., '[)') WITH &&  rejects overlapping time ranges (half-open: end excluded)
    # Adjacent appointments (ends_at = starts_at) are permitted
    # Cancelled and Completed appointments are excluded via WHERE clause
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
    # Drop the exclusion constraint only
    op.execute("ALTER TABLE public.appointments DROP CONSTRAINT no_overlapping_appointments")
    # Do NOT drop btree_gist extension - it may be used by other objects