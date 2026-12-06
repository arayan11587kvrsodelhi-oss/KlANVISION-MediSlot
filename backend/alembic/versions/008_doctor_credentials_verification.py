"""Add doctor credential verification and normalized registration uniqueness.

Revision ID: 008_doctor_credentials_verification
Revises: 007_doctor_applications

Scope (Phase 2B remediation)
----------------------------
1. ``doctor_profiles.credentials_verified`` / ``credentials_verified_at`` /
   ``credentials_verified_by`` - clinical credential clearance is now a separate
   administrator decision, independent of account activation. Listing and booking
   services require this flag, so a doctor who has activated their account but
   has not been verified stays unbookable.

2. ``doctor_applications.medical_registration_number_normalized`` plus the
   partial unique index ``uq_doctor_applications_normalized_registration`` - the
   authoritative concurrency guard for registration-number uniqueness. The
   application-level pre-check cannot serialize simultaneous submissions; this
   index does.

3. ``doctor_applications.activated_at`` - audit timestamp for the
   approved -> activated transition.

Data safety
-----------
* Nothing is deleted or mutated destructively. The two new
  ``doctor_applications`` columns are nullable.
* ``doctor_profiles.credentials_verified`` defaults to ``false`` and is then
  back-filled **only** for doctors whose application already carries an
  administrator verification decision with an audit trail
  (``credentials_verified = true AND credentials_reviewer_id IS NOT NULL``).
  These are the doctors an administrator explicitly cleared, so they keep the
  bookability they had before this revision. Every other doctor becomes
  unverified and therefore unbookable until review - the fail-closed default.
* ``medical_registration_number_normalized`` is back-filled from the existing
  numbers using the same normalization as
  ``app.services.auth_service.normalize_registration_number`` (upper-case,
  alphanumeric only), so historical rows participate in the uniqueness index.
* If legacy non-rejected applications collide on a normalized number the index
  cannot be created and the upgrade aborts. That is intentional: this migration
  never silently merges, rewrites or deletes applications. Resolve the conflict
  manually (reject or correct one of the records) and re-run.

This revision has NOT been executed. Run it only through the approved
MIGRATION_DATABASE_URL procedure.
"""

import sqlalchemy as sa

from alembic import op

revision = "008_doctor_credentials_verification"
down_revision = "007_doctor_applications"
branch_labels = None
depends_on = None

_NORMALIZED_EXPRESSION = (
    # Mirrors normalize_registration_number(): strip everything that is not
    # a letter or digit and upper-case the remainder.
    "upper(regexp_replace(coalesce(medical_registration_number, ''), '[^A-Za-z0-9]', '', 'g'))"
)


def upgrade() -> None:
    # --- 1. Credential verification on the bookable profile -----------------
    op.add_column(
        "doctor_profiles",
        sa.Column(
            "credentials_verified",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "doctor_profiles",
        sa.Column(
            "credentials_verified_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "doctor_profiles",
        sa.Column("credentials_verified_by", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_doctor_profiles_credentials_verified_by_users",
        "doctor_profiles",
        "users",
        ["credentials_verified_by"],
        ["id"],
    )

    # Back-fill only explicit, attributable administrator decisions.
    op.execute(
        sa.text(
            """
            UPDATE doctor_profiles AS dp
            SET credentials_verified = true,
                credentials_verified_at = da.credentials_reviewed_at,
                credentials_verified_by = da.credentials_reviewer_id
            FROM doctor_applications AS da
            WHERE da.user_id = dp.user_id
              AND da.credentials_verified = true
              AND da.credentials_reviewer_id IS NOT NULL
            """
        )
    )

    # --- 2. Normalized registration number + uniqueness index --------------
    op.add_column(
        "doctor_applications",
        sa.Column(
            "medical_registration_number_normalized",
            sa.String(100),
            nullable=True,
        ),
    )
    op.execute(
        sa.text(
            "UPDATE doctor_applications "
            f"SET medical_registration_number_normalized = {_NORMALIZED_EXPRESSION}"
        )
    )
    # A single normalized value must never be shared across non-rejected rows,
    # otherwise the unique index would fail. Detect that first so the operator
    # gets an actionable error instead of a raw driver failure.
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE conflicting_count integer;
            BEGIN
                SELECT count(*) INTO conflicting_count
                FROM (
                    SELECT medical_registration_number_normalized
                    FROM doctor_applications
                    WHERE status != 'rejected'
                      AND medical_registration_number_normalized IS NOT NULL
                      AND medical_registration_number_normalized != ''
                    GROUP BY medical_registration_number_normalized
                    HAVING count(*) > 1
                ) AS duplicates;

                IF conflicting_count > 0 THEN
                    RAISE EXCEPTION
                        'Cannot create uq_doctor_applications_normalized_registration: '
                        '% normalized registration number(s) are shared by multiple '
                        'non-rejected applications. Resolve them manually; this '
                        'migration does not modify application records.',
                        conflicting_count;
                END IF;
            END
            $$;
            """
        )
    )
    op.create_index(
        "uq_doctor_applications_normalized_registration",
        "doctor_applications",
        ["medical_registration_number_normalized"],
        unique=True,
        postgresql_where=sa.text("status != 'rejected'"),
    )

    # --- 3. Activation audit timestamp --------------------------------------
    op.add_column(
        "doctor_applications",
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Reverse revision 008.

    Downgrading drops profile-level credential verification values and the
    ``activated_at`` audit timestamp. The normalized registration value can be
    recomputed from its source registration number, and the original credential
    review fields remain on ``doctor_applications``. ``activated_at`` has no
    source column and its values cannot be recovered after downgrade.

    WARNING - bookability regression: dropping
    ``doctor_profiles.credentials_verified`` removes the only per-profile
    record of clinical clearance. After rolling back, booking enforcement falls
    back to whatever the pre-008 code did (activation implied bookability). Take
    a backup before downgrading, and re-verify every doctor after any
    re-upgrade.
    """
    op.drop_column("doctor_applications", "activated_at")

    op.drop_index(
        "uq_doctor_applications_normalized_registration",
        table_name="doctor_applications",
    )
    op.drop_column("doctor_applications", "medical_registration_number_normalized")

    op.drop_constraint(
        "fk_doctor_profiles_credentials_verified_by_users",
        "doctor_profiles",
        type_="foreignkey",
    )
    op.drop_column("doctor_profiles", "credentials_verified_by")
    op.drop_column("doctor_profiles", "credentials_verified_at")
    op.drop_column("doctor_profiles", "credentials_verified")
