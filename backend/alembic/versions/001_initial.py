"""Initial database schema with overlap prevention.

Revision ID: 001_initial

Revises:
Create Date: 2026-11-16
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade database schema."""
    # Enable btree_gist extension for GiST exclusion constraints on UUIDs
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    # users table - use String with CHECK constraint instead of native enum
    op.create_table(
        "users",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=False)),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("role IN ('PATIENT', 'DOCTOR', 'ADMIN')", name="ck_users_role"),
    )
    op.create_index("ix_users_email_lower", "users", [sa.text("lower(email)")])
    op.create_index("ix_users_role", "users", ["role"])
    op.create_index("ix_users_active", "users", ["is_active"])
    # admin_profiles table
    op.create_table(
        "admin_profiles",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index("ix_admin_profiles_user_id", "admin_profiles", ["user_id"])

    # patient_profiles table
    op.create_table(
        "patient_profiles",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(50), nullable=False),
        sa.Column("date_of_birth", sa.DateTime(timezone=False), nullable=False),
        sa.Column("registered_on", sa.DateTime(timezone=False), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index("ix_patient_profiles_user_id", "patient_profiles", ["user_id"])

    # doctor_profiles table
    op.create_table(
        "doctor_profiles",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(50), nullable=False),
        sa.Column("specialization", sa.String(100), nullable=False),
        sa.Column("experience_years", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(500), nullable=False),
        sa.Column("languages", sa.Text(), nullable=False),
        sa.Column("bio", sa.Text(), nullable=False),
        sa.Column("rating", sa.Float(), nullable=False),
        sa.Column("review_count", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("slot_minutes", sa.Integer(), nullable=False),
        sa.Column("tone", sa.String(20), nullable=False),
        sa.Column("availability", sa.Text(), nullable=False),
        sa.Column("unavailable_dates", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
        sa.CheckConstraint(
            "experience_years >= 0 AND experience_years <= 60", name="chk_doctor_exp_years"
        ),
        sa.CheckConstraint(
            "slot_minutes >= 5 AND slot_minutes <= 240", name="chk_doctor_slot_minutes"
        ),
        sa.CheckConstraint("rating >= 0 AND rating <= 5", name="chk_doctor_rating"),
    )
    op.create_index("ix_doctor_profiles_user_id", "doctor_profiles", ["user_id"])
    op.create_index("ix_doctor_profiles_specialization", "doctor_profiles", ["specialization"])
    op.create_index("ix_doctor_profiles_active", "doctor_profiles", ["is_active"])
    # saved_doctors table
    op.create_table(
        "saved_doctors",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "patient_id",
            sa.UUID(),
            sa.ForeignKey("patient_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "doctor_id",
            sa.UUID(),
            sa.ForeignKey("doctor_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patient_id", "doctor_id", name="uq_saved_doctor_patient_doctor"),
    )
    op.create_index("ix_saved_doctors_patient_id", "saved_doctors", ["patient_id"])
    op.create_index("ix_saved_doctors_doctor_id", "saved_doctors", ["doctor_id"])

    # user_sessions table
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "user_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("token", sa.String(512), nullable=False),
        sa.Column("csrf_token", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("ip_address", sa.String(45)),
        sa.Column("user_agent", sa.String(500)),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token"),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_token", "user_sessions", ["token"])
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])
    op.create_index("ix_user_sessions_active", "user_sessions", ["is_active"])

    # doctor_invitations table
    op.create_table(
        "doctor_invitations",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "doctor_id",
            sa.UUID(),
            sa.ForeignKey("doctor_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=False)),
        sa.Column("expires_at", sa.DateTime(timezone=False), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index("ix_doctor_invitations_code", "doctor_invitations", ["code"])
    op.create_index("ix_doctor_invitations_doctor_id", "doctor_invitations", ["doctor_id"])
    op.create_index("ix_doctor_invitations_used", "doctor_invitations", ["used"])
    # appointments table with unique constraint for exact duplicate prevention
    op.create_table(
        "appointments",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=False), nullable=False),
        sa.Column(
            "doctor_id",
            sa.UUID(),
            sa.ForeignKey("doctor_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "patient_id",
            sa.UUID(),
            sa.ForeignKey("patient_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("date", sa.DateTime(timezone=False), nullable=False),
        sa.Column("appointment_time", sa.Time(), nullable=False),
        sa.Column("slot_minutes", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("history", sa.Text(), nullable=False),
        sa.Column("previous_slot_date", sa.DateTime(timezone=False)),
        sa.Column("previous_slot_time", sa.Time()),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("ends_at > starts_at", name="appointments_ends_after_starts"),
        sa.CheckConstraint(
            "status IN ('Scheduled', 'Completed', 'Cancelled', 'Rescheduled')",
            name="ck_appointments_status",
        ),
    )
    op.create_index("ix_appointments_doctor_id", "appointments", ["doctor_id"])
    op.create_index("ix_appointments_patient_id", "appointments", ["patient_id"])
    op.create_index("ix_appointments_date", "appointments", ["date"])
    op.create_index("ix_appointments_status", "appointments", ["status"])
    op.create_index(
        "ix_appointments_doctor_date_status", "appointments", ["doctor_id", "date", "status"]
    )
    op.create_index(
        "ix_appointments_patient_date_status", "appointments", ["patient_id", "date", "status"]
    )

    # Partial index for active appointment lookups
    op.create_index(
        "ix_appointments_active_slots",
        "appointments",
        ["doctor_id", "date", "appointment_time"],
        postgresql_where=sa.text("status IN ('Scheduled', 'Rescheduled')"),
    )

    # starts_at and ends_at are defined in the create_table above as TIMESTAMPTZ NOT NULL.
    # Clinic-timezone-to-UTC conversion is the responsibility of the application layer
    # when creating new appointments. The columns are NOT NULL with no DEFAULT to
    # require explicit population at insert time.


def downgrade() -> None:
    """Downgrade database schema."""
    # WARNING: Do NOT attempt to drop the exclusion constraint here.
    # It was created by add_exclusion_constraint, which has its own downgrade().
    # Dropping it here would fail because the migration order is 001_initial ->
    # add_exclusion_constraint, and downgrading past add_exclusion_constraint
    # first runs its own downgrade before reaching this one.

    tables = [
        "appointments",
        "doctor_invitations",
        "user_sessions",
        "saved_doctors",
        "doctor_profiles",
        "patient_profiles",
        "admin_profiles",
        "users",
    ]
    for table in tables:
        op.drop_table(table)


if __name__ == "__main__":
    print("Run with: python -m alembic upgrade head")
