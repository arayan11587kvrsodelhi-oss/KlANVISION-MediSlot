#!/usr/bin/env python3
"""Migration State Detector for MediSlot.

Read-only utility that classifies database state using both Alembic version
records and actual schema inspection. Never executes DDL or DML.

Uses centralized db_safety module for all validation.
"""

import os
import sys
from dataclasses import dataclass
from enum import Enum

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL

# Import centralized safety functions
from tests.db_safety import (
    _PG_HOST,
    _PG_USER,
    DatabaseSafetyError,
    _get_local_test_port,
    validate_db_name,
    validate_disposable_confirmation,
    validate_host_port,
    validate_password,
    validate_pg_version,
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
    exclusion_constraint_definition: str | None
    exclusion_constraint_correct: bool
    overlap_count: int
    overlap_sample: list[dict]
    pg_version: int | None
    pg_version_string: str | None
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
    return " ".join(definition.split())


def build_connection_url(password: str, database: str) -> str:
    """Build the connection URL using SQLAlchemy URL.create() with asyncpg driver."""
    port = _get_local_test_port()
    validate_connection_params(_PG_HOST, port)
    url = URL.create(
        drivername="postgresql+asyncpg",
        username=_PG_USER,
        password=password,
        host=_PG_HOST,
        port=port,
        database=database,
    )
    return url.render_as_string(hide_password=False)


def validate_connection_params(host: str, port: int) -> tuple[str, int]:
    """Validate that host and port match the expected test configuration."""
    return validate_host_port(host, port)


def _inspect_pg_version(conn, errors: list[str]) -> tuple[int | None, str | None]:
    """Inspect and validate the PostgreSQL major version."""
    try:
        version_result = conn.execute(text("SELECT version()")).scalar()
        return validate_pg_version(version_result), version_result
    except DatabaseSafetyError as e:
        errors.append(f"PostgreSQL version validation failed: {e}")
        return None, version_result
    except Exception as e:
        errors.append(f"Failed to get PostgreSQL version: {e}")
        return None, None


def _inspect_schema_structure(engine, errors: list[str]) -> tuple[list[str], bool, bool]:
    """Inspect table names and required appointment columns."""
    schema_tables: list[str] = []
    inspector = None
    try:
        inspector = inspect(engine)
        schema_tables = inspector.get_table_names()
    except Exception as e:
        errors.append(f"Failed to inspect schema tables: {e}")

    required_tables = {"users", "doctor_profiles", "patient_profiles", "appointments"}
    required_tables_present = required_tables.issubset(set(schema_tables))

    required_columns_present = False
    if inspector is not None and "appointments" in schema_tables:
        try:
            columns = inspector.get_columns("appointments")
            column_names = {c["name"] for c in columns}
            required_columns = {
                "id",
                "doctor_id",
                "patient_id",
                "starts_at",
                "ends_at",
                "status",
            }
            required_columns_present = required_columns.issubset(column_names)
        except Exception as e:
            errors.append(f"Failed to inspect appointments columns: {e}")

    return schema_tables, required_tables_present, required_columns_present


def _inspect_btree_gist(conn, errors: list[str]) -> bool:
    """Check whether the btree_gist extension is installed."""
    try:
        ext_result = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'btree_gist'")
        ).scalar()
    except Exception as e:
        errors.append(f"Failed to check btree_gist extension: {e}")
        return False
    return ext_result is not None


def _inspect_alembic_version(
    conn,
    has_alembic_version: bool,
    errors: list[str],
) -> tuple[int, list[str]]:
    """Read Alembic version rows when alembic_version exists."""
    if not has_alembic_version:
        return 0, []
    try:
        version_rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        return len(version_rows), [row[0] for row in version_rows]
    except Exception as e:
        errors.append(f"Failed to read alembic_version table: {e}")
        return 0, []


def _inspect_exclusion_constraint(
    conn,
    errors: list[str],
    warnings: list[str],
) -> tuple[bool, str | None, bool]:
    """Check presence and definition of no_overlapping_appointments constraint."""
    try:
        constraint_rows = conn.execute(
            text("""
            SELECT conname, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conname = 'no_overlapping_appointments'
              AND conrelid = 'appointments'::regclass
        """)
        ).fetchall()
    except Exception as e:
        errors.append(f"Failed to check exclusion constraint: {e}")
        return False, None, False

    if not constraint_rows:
        return False, None, False

    actual_def = constraint_rows[0][1]
    expected_def = get_expected_exclusion_constraint_def()
    is_correct = normalize_constraint_def(actual_def) == normalize_constraint_def(expected_def)
    if not is_correct:
        warnings.append(
            f"Exclusion constraint definition mismatch. Expected: {expected_def}, Got: {actual_def}"
        )
    return True, actual_def, is_correct


def _inspect_overlaps(conn, errors: list[str]) -> tuple[int, list[dict]]:
    """Check for overlapping active appointments."""
    try:
        overlap_rows = conn.execute(
            text("""
            WITH active AS (
                SELECT id, doctor_id, starts_at, ends_at
                FROM appointments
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
            LIMIT 10
        """)
        ).fetchall()
    except Exception as e:
        errors.append(f"Failed to check for overlaps: {e}")
        return 0, []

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
    return len(overlap_rows), overlap_sample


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

    alembic_revisions: list[str] = []
    alembic_row_count = 0
    exclusion_constraint_exists = False
    exclusion_constraint_definition: str | None = None
    exclusion_constraint_correct = False
    overlap_count = 0
    overlap_sample: list[dict] = []
    pg_version: int | None = None
    pg_version_string: str | None = None
    schema_tables: list[str] = []
    required_tables_present = False
    required_columns_present = False
    btree_gist_extension_present = False
    has_alembic_version = False
    errors: list[str] = []
    warnings: list[str] = []

    try:
        with engine.connect() as conn:
            pg_version, pg_version_string = _inspect_pg_version(conn, errors)
            schema_tables, required_tables_present, required_columns_present = (
                _inspect_schema_structure(engine, errors)
            )
            btree_gist_extension_present = _inspect_btree_gist(conn, errors)
            has_alembic_version = "alembic_version" in schema_tables
            alembic_row_count, alembic_revisions = _inspect_alembic_version(
                conn, has_alembic_version, errors
            )
            (
                exclusion_constraint_exists,
                exclusion_constraint_definition,
                exclusion_constraint_correct,
            ) = _inspect_exclusion_constraint(conn, errors, warnings)
            overlap_count, overlap_sample = _inspect_overlaps(conn, errors)
    finally:
        engine.dispose()

    # Classify state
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


def _classify_missing_alembic(
    has_alembic_version: bool, schema_tables: list[str]
) -> MigrationState:
    """Classify database state when alembic_version has zero rows."""
    core_tables = {"users", "doctor_profiles", "patient_profiles", "appointments"}
    if not has_alembic_version and not core_tables.intersection(set(schema_tables)):
        return MigrationState.EMPTY_DATABASE
    return MigrationState.UNKNOWN_STATE


def _classify_by_revision(
    revision: str | None,
    *,
    exclusion_constraint_exists: bool,
    exclusion_constraint_correct: bool,
) -> MigrationState:
    """Classify state for known Alembic revisions once schema prerequisites pass."""
    if revision == "001_initial":
        if not exclusion_constraint_exists:
            return MigrationState.CLEAN_001
        if exclusion_constraint_correct:
            return MigrationState.SCHEMA_DRIFT
        return MigrationState.EXCLUSION_MALFORMED

    known_constraint_revisions = {
        "add_exclusion_constraint": MigrationState.AT_ADD_EXCLUSION,
        "006_add_doctor_timezone": MigrationState.AT_DOCTOR_TIMEZONE,
    }
    expected_state = known_constraint_revisions.get(revision or "")
    if expected_state is None:
        return MigrationState.UNKNOWN_REVISION
    if not exclusion_constraint_exists:
        return MigrationState.EXCLUSION_MISSING
    return expected_state if exclusion_constraint_correct else MigrationState.EXCLUSION_MALFORMED


def classify_state(  # noqa: PLR0913, PLR0917 - explicit keyword contract tested by unit suite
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
    if errors:
        return MigrationState.UNKNOWN_STATE

    if alembic_row_count == 0:
        return _classify_missing_alembic(has_alembic_version, schema_tables)

    if alembic_row_count > 1:
        return MigrationState.MULTIPLE_VERSION_ROWS

    if (
        not required_tables_present
        or not required_columns_present
        or not btree_gist_extension_present
    ):
        return MigrationState.UNKNOWN_STATE

    if overlap_count > 0:
        return MigrationState.EXISTING_OVERLAPS

    revision = alembic_revisions[0] if alembic_revisions else None
    return _classify_by_revision(
        revision,
        exclusion_constraint_exists=exclusion_constraint_exists,
        exclusion_constraint_correct=exclusion_constraint_correct,
    )


def format_result(result: DetectionResult) -> str:
    """Format detection result for human-readable output."""
    lines = []
    lines.append(f"Database safety: {'VERIFIED' if result.is_safe() else 'FAILED'}")
    lines.append(f"Target: {_PG_HOST}:{_get_local_test_port()}")
    lines.append(f"Database: {result.alembic_revisions[0] if result.alembic_revisions else 'N/A'}")
    revisions = ", ".join(result.alembic_revisions) if result.alembic_revisions else "NONE"
    lines.append(f"Alembic revision(s): {revisions}")
    lines.append(f"Alembic row count: {result.alembic_row_count}")
    lines.append(
        f"Schema verification: {'PASSED' if result.exclusion_constraint_correct else 'FAILED'}"
    )
    lines.append(
        f"Exclusion constraint: {'PRESENT' if result.exclusion_constraint_exists else 'MISSING'}"
    )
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
