#!/usr/bin/env python3
"""Migration State Detector for MediSlot.

Read-only utility that classifies database state using both Alembic version
records and actual schema inspection. Never executes DDL or DML.

Uses centralized db_safety module for all validation.
"""

import os
import sys
import re
from enum import Enum
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import create_engine, text, inspect
from sqlalchemy.engine import URL

# Import centralized safety functions
from tests.db_safety import (
    validate_db_name,
    validate_host_port,
    validate_password,
    validate_pg_version,
    validate_disposable_confirmation,
    DatabaseSafetyError,
    _ALLOWED_PG_DBS,
    _PG_HOST,
    _PG_PORT,
    _PG_USER,
    _EXPECTED_PG_MAJOR_VERSION,
)


class MigrationState(Enum):
    """Database migration state classifications."""
    EMPTY_DATABASE = "EMPTY_DATABASE"
    CLEAN_001 = "CLEAN_001"
    AT_ADD_EXCLUSION = "AT_ADD_EXCLUSION"
    AT_DOCTOR_TIMEZONE = "AT_DOCTOR_TIMEZONE"
    EXCLUSION_MISSING = "EXCLUSION_MISSING"
    EXCLUSION_MALFORMED = "EXCLUSION_MALFORMED"
    EXISTING_OVERLAPS = "EXISTING_OVERLAPS"
    UNKNOWN_REVISION = "UNKNOWN_REVISION"
    MULTIPLE_VERSION_ROWS = "MULTIPLE_VERSION_ROWS"
    SCHEMA_DRIFT = "SCHEMA_DRIFT"
    UNKNOWN_STATE = "UNKNOWN_STATE"


@dataclass
class DetectionResult:
    """Result of migration state detection."""
    state: MigrationState
    alembic_revisions: list[str]
    alembic_row_count: int
    exclusion_constraint_exists: bool
    exclusion_constraint_definition: Optional[str]
    exclusion_constraint_correct: bool
    overlap_count: int
    overlap_sample: list[dict]
    pg_version: Optional[int]
    pg_version_string: Optional[str]
    schema_tables: list[str]
    required_tables_present: bool
    required_columns_present: bool
    btree_gist_extension_present: bool
    errors: list[str]
    warnings: list[str]

    def is_safe(self) -> bool:
        """Return True if the database state is safe for migration operations."""
        return self.state in (
            MigrationState.EMPTY_DATABASE,
            MigrationState.CLEAN_001,
            MigrationState.AT_ADD_EXCLUSION,
            MigrationState.AT_DOCTOR_TIMEZONE,
        )

    def is_blocked(self) -> bool:
        """Return True if migration should be blocked."""
        return self.state in (
            MigrationState.EXCLUSION_MISSING,
            MigrationState.EXCLUSION_MALFORMED,
            MigrationState.EXISTING_OVERLAPS,
            MigrationState.UNKNOWN_REVISION,
            MigrationState.MULTIPLE_VERSION_ROWS,
            MigrationState.SCHEMA_DRIFT,
            MigrationState.UNKNOWN_STATE,
        )

    def exit_code(self) -> int:
        """Return appropriate exit code for the detected state."""
        if self.is_safe():
            return 0
        return 1


def get_expected_exclusion_constraint_def() -> str:
    """Return the expected exclusion constraint definition."""
    return (
        "EXCLUDE USING gist (doctor_id WITH =, "
        "tstzrange(starts_at, ends_at, '[)') WITH &&) "
        "WHERE (status IN ('Scheduled', 'Rescheduled'))"
    )


def normalize_constraint_def(definition: str) -> str:
    """Normalize constraint definition for comparison."""
    normalized = " ".join(definition.split())
    return normalized


def build_connection_url(password: str, database: str) -> str:
    """Build the connection URL using SQLAlchemy URL.create() with asyncpg driver."""
    validate_connection_params(_PG_HOST, _PG_PORT)
    url = URL.create(
        drivername="postgresql+asyncpg",
        username=_PG_USER,
        password=password,
        host=_PG_HOST,
        port=_PG_PORT,
        database=database,
    )
    return url.render_as_string(hide_password=False)


def validate_connection_params(host: str, port: int) -> tuple[str, int]:
    """Validate that host and port match the expected test configuration."""
    return validate_host_port(host, port)


def detect_migration_state(password: str, database: str) -> DetectionResult:
    """Detect the migration state of the target database.

    This is a READ-ONLY operation. No DDL or DML is executed.
    """
    # Require explicit disposable database confirmation FIRST
    validate_disposable_confirmation()

    # Validate database name via centralized function
    approved_db = validate_db_name(database)

    # Validate password
    validate_password(password)

    # Build connection URL (uses centralized validation)
    conn_url = build_connection_url(password, approved_db)

    # Convert asyncpg URL to psycopg2 for synchronous inspection
    sync_url = conn_url.replace("postgresql+asyncpg://", "postgresql+psycopg2://")

    engine = create_engine(sync_url, pool_pre_ping=True)

    alembic_revisions = []
    alembic_row_count = 0
    exclusion_constraint_exists = False
    exclusion_constraint_definition = None
    exclusion_constraint_correct = False
    overlap_count = 0
    overlap_sample = []
    pg_version = None
    pg_version_string = None
    schema_tables = []
    required_tables_present = False
    required_columns_present = False
    btree_gist_extension_present = False
    errors = []
    warnings = []

    try:
        with engine.connect() as conn:
            # 1. Get PostgreSQL version - HARD FAILURE on mismatch
            try:
                version_result = conn.execute(text("SELECT version()")).scalar()
                pg_version_string = version_result
                pg_version = validate_pg_version(version_result)
            except DatabaseSafetyError as e:
                errors.append(f"PostgreSQL version validation failed: {e}")
            except Exception as e:
                errors.append(f"Failed to get PostgreSQL version: {e}")

            # 2. Get schema tables
            try:
                inspector = inspect(engine)
                schema_tables = inspector.get_table_names()
            except Exception as e:
                errors.append(f"Failed to inspect schema tables: {e}")

            # 3. Verify required tables exist
            required_tables = {"users", "doctor_profiles", "patient_profiles", "appointments"}
            required_tables_present = required_tables.issubset(set(schema_tables))

            # 4. Verify required columns on appointments table
            if "appointments" in schema_tables:
                try:
                    columns = inspector.get_columns("appointments")
                    column_names = {c["name"] for c in columns}
                    required_columns = {"id", "doctor_id", "patient_id", "starts_at", "ends_at", "status"}
                    required_columns_present = required_columns.issubset(column_names)
                except Exception as e:
                    errors.append(f"Failed to inspect appointments columns: {e}")

            # 5. Check btree_gist extension
            try:
                ext_result = conn.execute(text("""
                    SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'
                """)).scalar()
                btree_gist_extension_present = ext_result is not None
            except Exception as e:
                errors.append(f"Failed to check btree_gist extension: {e}")

            # 6. Check alembic_version table
            has_alembic_version = "alembic_version" in schema_tables
            if has_alembic_version:
                try:
                    version_rows = conn.execute(
                        text("SELECT version_num FROM alembic_version")
                    ).fetchall()
                    alembic_row_count = len(version_rows)
                    alembic_revisions = [row[0] for row in version_rows]
                except Exception as e:
                    errors.append(f"Failed to read alembic_version table: {e}")

            # 7. Check exclusion constraint
            try:
                constraint_rows = conn.execute(text("""
                    SELECT conname, pg_get_constraintdef(oid)
                    FROM pg_constraint
                    WHERE conname = 'no_overlapping_appointments'
                      AND conrelid = 'appointments'::regclass
                """)).fetchall()

                if constraint_rows:
                    exclusion_constraint_exists = True
                    exclusion_constraint_definition = constraint_rows[0][1]
                    expected_def = get_expected_exclusion_constraint_def()
                    normalized_actual = normalize_constraint_def(exclusion_constraint_definition)
                    normalized_expected = normalize_constraint_def(expected_def)
                    exclusion_constraint_correct = (normalized_actual == normalized_expected)
                    if not exclusion_constraint_correct:
                        warnings.append(
                            f"Exclusion constraint definition mismatch. "
                            f"Expected: {expected_def}, Got: {exclusion_constraint_definition}"
                        )
                else:
                    exclusion_constraint_exists = False
                    exclusion_constraint_definition = None
                    exclusion_constraint_correct = False
            except Exception as e:
                errors.append(f"Failed to check exclusion constraint: {e}")

            # 8. Check for existing overlaps
            try:
                overlap_rows = conn.execute(text("""
                    WITH active AS (
                        SELECT id, doctor_id, starts_at, ends_at
                        FROM appointments
                        WHERE status IN ('Scheduled', 'Rescheduled')
                    )
                    SELECT a1.doctor_id, a1.id as appt_1, a2.id as appt_2,
                           a1.starts_at, a1.ends_at, a2.starts_at as starts_at_2, a2.ends_at as ends_at_2
                    FROM active a1
                    JOIN active a2
                        ON a1.doctor_id = a2.doctor_id
                        AND a1.id < a2.id
                        AND a1.starts_at < a2.ends_at
                        AND a2.starts_at < a1.ends_at
                    LIMIT 10
                """)).fetchall()

                overlap_count = len(overlap_rows)
                overlap_sample = [
                    {
                        "doctor_id": str(row.doctor_id),
                        "appt_1": str(row.appt_1),
                        "appt_2": str(row.appt_2),
                        "starts_at": row.starts_at.isoformat() if row.starts_at else None,
                        "ends_at": row.ends_at.isoformat() if row.ends_at else None,
                        "starts_at_2": row.starts_at_2.isoformat() if row.starts_at_2 else None,
                        "ends_at_2": row.ends_at_2.isoformat() if row.ends_at_2 else None,
                    }
                    for row in overlap_rows
                ]
            except Exception as e:
                errors.append(f"Failed to check for overlaps: {e}")

    finally:
        engine.dispose()

    # 9. Classify state
    state = classify_state(
        alembic_revisions=alembic_revisions,
        alembic_row_count=alembic_row_count,
        exclusion_constraint_exists=exclusion_constraint_exists,
        exclusion_constraint_correct=exclusion_constraint_correct,
        overlap_count=overlap_count,
        schema_tables=schema_tables,
        required_tables_present=required_tables_present,
        required_columns_present=required_columns_present,
        btree_gist_extension_present=btree_gist_extension_present,
        has_alembic_version=has_alembic_version,
        errors=errors,
    )

    return DetectionResult(
        state=state,
        alembic_revisions=alembic_revisions,
        alembic_row_count=alembic_row_count,
        exclusion_constraint_exists=exclusion_constraint_exists,
        exclusion_constraint_definition=exclusion_constraint_definition,
        exclusion_constraint_correct=exclusion_constraint_correct,
        overlap_count=overlap_count,
        overlap_sample=overlap_sample,
        pg_version=pg_version,
        pg_version_string=pg_version_string,
        schema_tables=schema_tables,
        required_tables_present=required_tables_present,
        required_columns_present=required_columns_present,
        btree_gist_extension_present=btree_gist_extension_present,
        errors=errors,
        warnings=warnings,
    )


def classify_state(
    alembic_revisions: list[str],
    alembic_row_count: int,
    exclusion_constraint_exists: bool,
    exclusion_constraint_correct: bool,
    overlap_count: int,
    schema_tables: list[str],
    required_tables_present: bool,
    required_columns_present: bool,
    btree_gist_extension_present: bool,
    has_alembic_version: bool,
    errors: list[str],
) -> MigrationState:
    """Classify the database state based on inspection results."""

    # Critical errors prevent classification
    if errors:
        return MigrationState.UNKNOWN_STATE

    # Handle Alembic version rows distinctly FIRST
    if alembic_row_count == 0:
        # No alembic_version table (or table doesn't exist)
        if not has_alembic_version:
            # No alembic_version table at all
            core_tables = {"users", "doctor_profiles", "patient_profiles", "appointments"}
            if not core_tables.intersection(set(schema_tables)):
                return MigrationState.EMPTY_DATABASE
            else:
                # Has core tables but no alembic version -> UNKNOWN_STATE
                return MigrationState.UNKNOWN_STATE
        # alembic_version table exists but has 0 rows -> UNKNOWN_STATE
        return MigrationState.UNKNOWN_STATE

    elif alembic_row_count > 1:
        return MigrationState.MULTIPLE_VERSION_ROWS

    # Single alembic revision - now validate required schema objects
    # Missing required schema objects -> UNKNOWN_STATE (cannot assess)
    if not required_tables_present:
        return MigrationState.UNKNOWN_STATE

    # Missing required columns -> UNKNOWN_STATE
    if not required_columns_present:
        return MigrationState.UNKNOWN_STATE

    # Missing btree_gist extension -> UNKNOWN_STATE (constraint can't exist)
    if not btree_gist_extension_present:
        return MigrationState.UNKNOWN_STATE

    elif alembic_row_count > 1:
        return MigrationState.MULTIPLE_VERSION_ROWS

    # Single alembic revision
    revision = alembic_revisions[0] if alembic_revisions else None

    # Check for existing overlaps first (blocks any constraint creation)
    if overlap_count > 0:
        return MigrationState.EXISTING_OVERLAPS

    # Classify by revision
    if revision == "001_initial":
        if exclusion_constraint_exists:
            if exclusion_constraint_correct:
                return MigrationState.SCHEMA_DRIFT
            else:
                return MigrationState.EXCLUSION_MALFORMED
        else:
            return MigrationState.CLEAN_001

    elif revision == "add_exclusion_constraint":
        if exclusion_constraint_exists:
            if exclusion_constraint_correct:
                return MigrationState.AT_ADD_EXCLUSION
            else:
                return MigrationState.EXCLUSION_MALFORMED
        else:
            return MigrationState.EXCLUSION_MISSING

    elif revision == "006_add_doctor_timezone":
        if exclusion_constraint_exists:
            if exclusion_constraint_correct:
                return MigrationState.AT_DOCTOR_TIMEZONE
            else:
                return MigrationState.EXCLUSION_MALFORMED
        else:
            return MigrationState.EXCLUSION_MISSING

    else:
        return MigrationState.UNKNOWN_REVISION


def format_result(result: DetectionResult) -> str:
    """Format detection result for human-readable output."""
    lines = []
    lines.append(f"Database safety: {'VERIFIED' if result.is_safe() else 'FAILED'}")
    lines.append(f"Target: {_PG_HOST}:{_PG_PORT}")
    lines.append(f"Database: {result.alembic_revisions[0] if result.alembic_revisions else 'N/A'}")
    lines.append(f"Alembic revision(s): {', '.join(result.alembic_revisions) if result.alembic_revisions else 'NONE'}")
    lines.append(f"Alembic row count: {result.alembic_row_count}")
    lines.append(f"Schema verification: {'PASSED' if result.exclusion_constraint_correct else 'FAILED'}")
    lines.append(f"Exclusion constraint: {'PRESENT' if result.exclusion_constraint_exists else 'MISSING'}")
    if result.exclusion_constraint_exists and not result.exclusion_constraint_correct:
        lines.append(f"  Definition: {result.exclusion_constraint_definition}")
    lines.append(f"Existing appointment overlaps: {result.overlap_count}")
    if result.overlap_sample:
        lines.append(f"  Sample: {result.overlap_sample[0]}")
    lines.append(f"Required tables present: {result.required_tables_present}")
    lines.append(f"Required columns present: {result.required_columns_present}")
    lines.append(f"btree_gist extension present: {result.btree_gist_extension_present}")
    lines.append(f"Detected state: {result.state.value}")
    lines.append(f"Migration safety: {'OK' if result.is_safe() else 'BLOCKED'}")

    if result.warnings:
        lines.append("Warnings:")
        for w in result.warnings:
            lines.append(f"  - {w}")

    if result.errors:
        lines.append("Errors:")
        for e in result.errors:
            lines.append(f"  - {e}")

    if result.pg_version_string:
        lines.append(f"PostgreSQL version: {result.pg_version_string}")

    return "\n".join(lines)


def main():
    """Main entry point for the migration state detector."""
    password = os.environ.get("PGTEST_PASS", "")
    database = os.environ.get("PGDATABASE", "")

    if not password:
        print("ERROR: PGTEST_PASS environment variable not set", file=sys.stderr)
        sys.exit(2)

    if not database:
        print("ERROR: PGDATABASE environment variable not set", file=sys.stderr)
        sys.exit(2)

    try:
        result = detect_migration_state(password, database)
        print(format_result(result))
        sys.exit(result.exit_code())
    except DatabaseSafetyError as e:
        print(f"SAFETY ERROR: {e}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:
        print(f"UNEXPECTED ERROR: {e}", file=sys.stderr)
        sys.exit(3)


if __name__ == "__main__":
    main()