"""Unit tests for migration state detector.

Tests the classify_state function with mocked inputs covering all 11 states.
No database connections - purely tests the classification logic.

Importers/callers:
- pytest test runner

Affected API:
- scripts.detect_migration_state.classify_state
- scripts.detect_migration_state.normalize_constraint_def
- scripts.detect_migration_state.MigrationState
- scripts.detect_migration_state.DetectionResult.is_safe/is_blocked/exit_code

User instruction: "Create mocked unit tests for the migration state detector covering all 11 states. Must use mocked database connections, not connect to PostgreSQL. Test classify_state function with all MigrationState enum values."
"""
import pytest
from scripts.detect_migration_state import (
    classify_state,
    MigrationState,
    normalize_constraint_def,
    get_expected_exclusion_constraint_def,
)


class TestNormalizeConstraintDef:
    """Tests for constraint definition normalization."""

    def test_normalizes_whitespace(self):
        """Multiple spaces and newlines should be normalized to single spaces."""
        definition = "EXCLUDE  USING   gist\n(doctor_id WITH =)"
        result = normalize_constraint_def(definition)
        assert "  " not in result
        assert "\n" not in result
        assert result == "EXCLUDE USING gist (doctor_id WITH =)"

    def test_preserves_content(self):
        """Content should be preserved, only whitespace changed."""
        definition = "EXCLUDE USING gist (doctor_id WITH =)"
        result = normalize_constraint_def(definition)
        assert result == definition


class TestClassifyState:
    """Tests for the classify_state function covering all 11 states."""

    # Common test data
    def _make_args(self, **overrides):
        defaults = {
            "alembic_revisions": [],
            "alembic_row_count": 0,
            "exclusion_constraint_exists": False,
            "exclusion_constraint_correct": False,
            "overlap_count": 0,
            "schema_tables": [],
            "required_tables_present": False,
            "required_columns_present": False,
            "btree_gist_extension_present": False,
            "has_alembic_version": False,
            "errors": [],
        }
        defaults.update(overrides)
        return defaults

    # --- EMPTY_DATABASE ---
    def test_empty_database_no_alembic_no_core_tables(self):
        """Empty database (no alembic, no core tables) -> EMPTY_DATABASE."""
        args = self._make_args(
            alembic_revisions=[],
            alembic_row_count=0,
            has_alembic_version=False,
            schema_tables=[],
            required_tables_present=False,
            required_columns_present=False,
            btree_gist_extension_present=False,
        )
        result = classify_state(**args)
        assert result == MigrationState.EMPTY_DATABASE

    def test_empty_database_no_alembic_only_other_tables(self):
        """No alembic, only non-core tables -> EMPTY_DATABASE."""
        args = self._make_args(
            alembic_revisions=[],
            alembic_row_count=0,
            has_alembic_version=False,
            schema_tables=["some_other_table", "another_table"],
            required_tables_present=False,
            required_columns_present=False,
            btree_gist_extension_present=False,
        )
        result = classify_state(**args)
        assert result == MigrationState.EMPTY_DATABASE

    # --- UNKNOWN_STATE ---
    def test_unknown_state_no_alembic_has_core_tables(self):
        """No alembic but has core tables -> UNKNOWN_STATE."""
        args = self._make_args(
            alembic_revisions=[],
            alembic_row_count=0,
            has_alembic_version=False,
            schema_tables=["users", "appointments"],
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_STATE

    def test_unknown_state_errors_present(self):
        """Errors during inspection -> UNKNOWN_STATE."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            errors=["Failed to check exclusion constraint: connection refused"],
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_STATE

    def test_unknown_state_missing_required_tables(self):
        """Missing required tables -> UNKNOWN_STATE."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            required_tables_present=False,
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_STATE

    def test_unknown_state_missing_required_columns(self):
        """Missing required columns -> UNKNOWN_STATE."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            required_tables_present=True,
            required_columns_present=False,
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_STATE

    def test_unknown_state_missing_btree_gist(self):
        """Missing btree_gist extension -> UNKNOWN_STATE."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=False,
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_STATE

    # --- MULTIPLE_VERSION_ROWS ---
    def test_multiple_version_rows(self):
        """Multiple rows in alembic_version -> MULTIPLE_VERSION_ROWS."""
        args = self._make_args(
            alembic_revisions=["001_initial", "add_exclusion_constraint"],
            alembic_row_count=2,
            has_alembic_version=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.MULTIPLE_VERSION_ROWS

    # --- EXISTING_OVERLAPS ---
    def test_existing_overlaps_blocks_all(self):
        """Overlaps present -> EXISTING_OVERLAPS regardless of revision."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            overlap_count=1,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXISTING_OVERLAPS

    def test_existing_overlaps_at_add_exclusion_revision(self):
        """Overlaps at add_exclusion_constraint revision -> EXISTING_OVERLAPS."""
        args = self._make_args(
            alembic_revisions=["add_exclusion_constraint"],
            alembic_row_count=1,
            has_alembic_version=True,
            overlap_count=2,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXISTING_OVERLAPS

    # --- CLEAN_001 ---
    def test_clean_001_revision_no_constraint(self):
        """Revision 001_initial, no constraint -> CLEAN_001."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=False,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.CLEAN_001

    # --- EXCLUSION_MISSING ---
    def test_exclusion_missing_at_add_exclusion_revision(self):
        """Revision add_exclusion_constraint, constraint missing -> EXCLUSION_MISSING."""
        args = self._make_args(
            alembic_revisions=["add_exclusion_constraint"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=False,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXCLUSION_MISSING

    def test_exclusion_missing_at_doctor_timezone_revision(self):
        """Revision 006_add_doctor_timezone, constraint missing -> EXCLUSION_MISSING."""
        args = self._make_args(
            alembic_revisions=["006_add_doctor_timezone"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=False,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXCLUSION_MISSING

    # --- EXCLUSION_MALFORMED ---
    def test_exclusion_malformed_at_001_revision(self):
        """Revision 001_initial, constraint exists but malformed -> EXCLUSION_MALFORMED."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=False,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXCLUSION_MALFORMED

    def test_exclusion_malformed_at_add_exclusion_revision(self):
        """Revision add_exclusion_constraint, constraint malformed -> EXCLUSION_MALFORMED."""
        args = self._make_args(
            alembic_revisions=["add_exclusion_constraint"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=False,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXCLUSION_MALFORMED

    def test_exclusion_malformed_at_doctor_timezone_revision(self):
        """Revision 006_add_doctor_timezone, constraint malformed -> EXCLUSION_MALFORMED."""
        args = self._make_args(
            alembic_revisions=["006_add_doctor_timezone"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=False,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.EXCLUSION_MALFORMED

    # --- AT_ADD_EXCLUSION ---
    def test_at_add_exclusion_revision_constraint_correct(self):
        """Revision add_exclusion_constraint, constraint correct -> AT_ADD_EXCLUSION."""
        args = self._make_args(
            alembic_revisions=["add_exclusion_constraint"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.AT_ADD_EXCLUSION

    # --- AT_DOCTOR_TIMEZONE ---
    def test_at_doctor_timezone_revision_constraint_correct(self):
        """Revision 006_add_doctor_timezone, constraint correct -> AT_DOCTOR_TIMEZONE."""
        args = self._make_args(
            alembic_revisions=["006_add_doctor_timezone"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.AT_DOCTOR_TIMEZONE

    # --- SCHEMA_DRIFT ---
    def test_schema_drift_constraint_exists_at_001(self):
        """Revision 001_initial, constraint exists and correct -> SCHEMA_DRIFT."""
        args = self._make_args(
            alembic_revisions=["001_initial"],
            alembic_row_count=1,
            has_alembic_version=True,
            exclusion_constraint_exists=True,
            exclusion_constraint_correct=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.SCHEMA_DRIFT

    # --- UNKNOWN_REVISION ---
    def test_unknown_revision(self):
        """Unknown revision -> UNKNOWN_REVISION."""
        args = self._make_args(
            alembic_revisions=["some_random_revision"],
            alembic_row_count=1,
            has_alembic_version=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_REVISION

    def test_unknown_revision_empty_string(self):
        """Empty revision string -> UNKNOWN_REVISION."""
        args = self._make_args(
            alembic_revisions=[""],
            alembic_row_count=1,
            has_alembic_version=True,
            required_tables_present=True,
            required_columns_present=True,
            btree_gist_extension_present=True,
        )
        result = classify_state(**args)
        assert result == MigrationState.UNKNOWN_REVISION


class TestIsSafeIsBlocked:
    """Tests for DetectionResult.is_safe() and is_blocked() methods."""

    def test_safe_states_are_safe(self):
        """Safe states return True for is_safe()."""
        from scripts.detect_migration_state import DetectionResult

        safe_states = [
            MigrationState.EMPTY_DATABASE,
            MigrationState.CLEAN_001,
            MigrationState.AT_ADD_EXCLUSION,
            MigrationState.AT_DOCTOR_TIMEZONE,
        ]
        for state in safe_states:
            result = DetectionResult(
                state=state,
                alembic_revisions=[],
                alembic_row_count=0,
                exclusion_constraint_exists=False,
                exclusion_constraint_definition=None,
                exclusion_constraint_correct=False,
                overlap_count=0,
                overlap_sample=[],
                pg_version=None,
                pg_version_string=None,
                schema_tables=[],
                required_tables_present=False,
                required_columns_present=False,
                btree_gist_extension_present=False,
                errors=[],
                warnings=[],
            )
            assert result.is_safe() is True, f"{state} should be safe"
            assert result.is_blocked() is False, f"{state} should not be blocked"

    def test_blocked_states_are_blocked(self):
        """Blocked states return False for is_safe() and True for is_blocked()."""
        from scripts.detect_migration_state import DetectionResult

        blocked_states = [
            MigrationState.EXCLUSION_MISSING,
            MigrationState.EXCLUSION_MALFORMED,
            MigrationState.EXISTING_OVERLAPS,
            MigrationState.UNKNOWN_REVISION,
            MigrationState.MULTIPLE_VERSION_ROWS,
            MigrationState.SCHEMA_DRIFT,
            MigrationState.UNKNOWN_STATE,
        ]
        for state in blocked_states:
            result = DetectionResult(
                state=state,
                alembic_revisions=[],
                alembic_row_count=0,
                exclusion_constraint_exists=False,
                exclusion_constraint_definition=None,
                exclusion_constraint_correct=False,
                overlap_count=0,
                overlap_sample=[],
                pg_version=None,
                pg_version_string=None,
                schema_tables=[],
                required_tables_present=False,
                required_columns_present=False,
                btree_gist_extension_present=False,
                errors=[],
                warnings=[],
            )
            assert result.is_safe() is False, f"{state} should not be safe"
            assert result.is_blocked() is True, f"{state} should be blocked"

    def test_exit_codes(self):
        """Safe states exit 0, blocked states exit 1."""
        from scripts.detect_migration_state import DetectionResult

        safe_states = [
            MigrationState.EMPTY_DATABASE,
            MigrationState.CLEAN_001,
            MigrationState.AT_ADD_EXCLUSION,
            MigrationState.AT_DOCTOR_TIMEZONE,
        ]
        for state in safe_states:
            result = DetectionResult(
                state=state,
                alembic_revisions=[],
                alembic_row_count=0,
                exclusion_constraint_exists=False,
                exclusion_constraint_definition=None,
                exclusion_constraint_correct=False,
                overlap_count=0,
                overlap_sample=[],
                pg_version=None,
                pg_version_string=None,
                schema_tables=[],
                required_tables_present=False,
                required_columns_present=False,
                btree_gist_extension_present=False,
                errors=[],
                warnings=[],
            )
            assert result.exit_code() == 0

        blocked_states = [
            MigrationState.EXCLUSION_MISSING,
            MigrationState.EXCLUSION_MALFORMED,
            MigrationState.EXISTING_OVERLAPS,
            MigrationState.UNKNOWN_REVISION,
            MigrationState.MULTIPLE_VERSION_ROWS,
            MigrationState.SCHEMA_DRIFT,
            MigrationState.UNKNOWN_STATE,
        ]
        for state in blocked_states:
            result = DetectionResult(
                state=state,
                alembic_revisions=[],
                alembic_row_count=0,
                exclusion_constraint_exists=False,
                exclusion_constraint_definition=None,
                exclusion_constraint_correct=False,
                overlap_count=0,
                overlap_sample=[],
                pg_version=None,
                pg_version_string=None,
                schema_tables=[],
                required_tables_present=False,
                required_columns_present=False,
                btree_gist_extension_present=False,
                errors=[],
                warnings=[],
            )
            assert result.exit_code() == 1