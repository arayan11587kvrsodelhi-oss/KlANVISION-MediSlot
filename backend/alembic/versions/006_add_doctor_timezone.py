"""Add timezone_name to doctor_profiles.

Revision ID: 006_add_doctor_timezone
Revises: add_exclusion_constraint
Create Date: 2026-11-18
"""

import sqlalchemy as sa

from alembic import op

revision = "006_add_doctor_timezone"
down_revision = "add_exclusion_constraint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add timezone_name column with server-side default 'UTC'
    op.add_column(
        "doctor_profiles",
        sa.Column(
            "timezone_name",
            sa.String(50),
            nullable=False,
            server_default="UTC",
        ),
    )


def downgrade() -> None:
    # Drop only the timezone_name column
    op.drop_column("doctor_profiles", "timezone_name")
