"""Create doctor applications and private evidence tables.

Revision ID: 007_doctor_applications
Revises: 006_add_doctor_timezone

DOWNGRADE IS DESTRUCTIVE - READ BEFORE ROLLING BACK
---------------------------------------------------
``downgrade()`` drops ``doctor_applications`` and
``doctor_application_documents``. That deletes every application record and all
document *metadata* (document type, size, SHA-256, storage filename). There is
no soft-delete and no automatic export: the downgrade does **not** preserve
application data.

Required pre-downgrade procedure:

1. Take a full backup / export of both tables, for example::

       pg_dump --data-only --table=doctor_applications \
               --table=doctor_application_documents <db> > applications.sql

   (or ``COPY (SELECT ...) TO ...``). Store the export somewhere other than
   the application host and confirm it restores into a scratch database.
2. Keep the export for at least as long as local privacy policy requires.
   Applications contain applicant PII (name, email, phone, clinic address).

Private PDF evidence is NOT stored in the database. ``downgrade()`` never
touches the filesystem and deliberately does not attempt to delete private
files: an Alembic migration must not perform destructive file I/O, and the
files are needed to restore the export above. Clean-up of
``backend/private_uploads/doctor_applications/`` is a **manual** operator step
performed after the export has been verified and retention obligations allow:

1. Record the list of ``storage_filename`` values from the export.
2. Delete only files in that list from the private upload directory.
3. Delete the directory only when it is empty; never use a wildcard glob.

Because of this data loss, ``downgrade()`` refuses to run while either table
still holds rows (it raises ``RuntimeError``). That guard is a safety net, not a
backup: it does not export anything for you.
"""

import sqlalchemy as sa

from alembic import op

revision = "007_doctor_applications"
down_revision = "006_add_doctor_timezone"
branch_labels = None
depends_on = None

_ACTIVE_STATUSES = (
    "status IN ('pending', 'under_review', 'more_information_required')"
)
_NONREJECTED_STATUS = "status != 'rejected'"


def upgrade() -> None:
    op.create_table(
        "doctor_applications",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column(
            "status",
            sa.String(40),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(50), nullable=False),
        sa.Column("specialization", sa.String(100), nullable=False),
        sa.Column("medical_degree", sa.String(255), nullable=False),
        sa.Column("medical_registration_number", sa.String(100), nullable=False),
        sa.Column("state_medical_council", sa.String(255), nullable=False),
        sa.Column("experience_years", sa.Integer(), nullable=False),
        sa.Column("current_clinic", sa.String(500), nullable=False),
        sa.Column("clinic_address", sa.String(500), nullable=False),
        sa.Column("languages_spoken", sa.Text(), nullable=False),
        sa.Column("bio", sa.Text(), server_default="", nullable=False),
        sa.Column("admin_notes", sa.Text(), nullable=True),
        sa.Column("admin_reviewer_id", sa.UUID(), nullable=True),
        sa.Column("admin_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("admin_rejection_reason", sa.String(2000), nullable=True),
        sa.Column("status_token_hash", sa.String(64), nullable=False),
        sa.Column(
            "status_token_expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "credentials_verified",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "credentials_reviewed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("credentials_reviewer_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_by",
            sa.String(100),
            server_default="public",
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'under_review', 'approved', 'rejected', "
            "'more_information_required')",
            name="ck_doctor_applications_status",
        ),
        sa.CheckConstraint(
            "experience_years >= 0 AND experience_years <= 60",
            name="ck_doctor_applications_experience_years",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["admin_reviewer_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["credentials_reviewer_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index(
        "ix_doctor_applications_id",
        "doctor_applications",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_doctor_applications_email",
        "doctor_applications",
        ["email"],
        unique=False,
    )
    op.create_index(
        "ix_doctor_applications_status",
        "doctor_applications",
        ["status"],
        unique=False,
    )
    op.create_index(
        "uq_doctor_applications_active_email",
        "doctor_applications",
        [sa.text("lower(email)")],
        unique=True,
        postgresql_where=sa.text(_ACTIVE_STATUSES),
    )
    op.create_index(
        "uq_doctor_applications_nonrejected_registration",
        "doctor_applications",
        [sa.text("lower(medical_registration_number)")],
        unique=True,
        postgresql_where=sa.text(_NONREJECTED_STATUS),
    )
    op.create_index(
        "uq_doctor_applications_status_token_hash",
        "doctor_applications",
        ["status_token_hash"],
        unique=True,
    )

    op.create_table(
        "doctor_application_documents",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("application_id", sa.UUID(), nullable=False),
        sa.Column("document_type", sa.String(32), nullable=False),
        sa.Column("storage_filename", sa.String(64), nullable=False),
        sa.Column("mime_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.CheckConstraint(
            "document_type IN ('resume', 'qualification', 'registration')",
            name="ck_doctor_application_documents_type",
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name="ck_doctor_application_documents_size",
        ),
        sa.CheckConstraint(
            "mime_type = 'application/pdf'",
            name="ck_doctor_application_documents_mime_type",
        ),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["doctor_applications.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_doctor_application_documents_id",
        "doctor_application_documents",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_doctor_application_documents_application_id",
        "doctor_application_documents",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        "uq_doctor_application_documents_storage_filename",
        "doctor_application_documents",
        ["storage_filename"],
        unique=True,
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_applications = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM doctor_applications)")
    ).scalar()
    has_documents = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM doctor_application_documents)")
    ).scalar()
    if has_applications or has_documents:
        raise RuntimeError(
            "Downgrade would delete doctor applications; export or remove "
            "application data and associated private files before retrying."
        )

    op.drop_index(
        "uq_doctor_application_documents_storage_filename",
        table_name="doctor_application_documents",
    )
    op.drop_index(
        "ix_doctor_application_documents_application_id",
        table_name="doctor_application_documents",
    )
    op.drop_index(
        "ix_doctor_application_documents_id",
        table_name="doctor_application_documents",
    )
    op.drop_table("doctor_application_documents")

    op.drop_index(
        "uq_doctor_applications_status_token_hash",
        table_name="doctor_applications",
    )
    op.drop_index(
        "uq_doctor_applications_nonrejected_registration",
        table_name="doctor_applications",
    )
    op.drop_index(
        "uq_doctor_applications_active_email",
        table_name="doctor_applications",
    )
    op.drop_index(
        "ix_doctor_applications_status",
        table_name="doctor_applications",
    )
    op.drop_index(
        "ix_doctor_applications_email",
        table_name="doctor_applications",
    )
    op.drop_index(
        "ix_doctor_applications_id",
        table_name="doctor_applications",
    )
    op.drop_table("doctor_applications")
