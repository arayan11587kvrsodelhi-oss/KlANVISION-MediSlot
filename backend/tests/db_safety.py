"""Database safety configuration — public API re-export shim.

This module exists solely to preserve backwards-compatible import paths for
existing callers (tests/unit/test_db_safety.py, scripts/detect_migration_state.py,
tests/integration/conftest.py). The canonical implementation lives in
app.core.safety. Do not add new logic here — update app.core.safety instead.

Importers/callers:
- tests/unit/test_db_safety (imports validate_*, build_test_database_url, etc.)
- scripts/detect_migration_state (imports validate_db_name, validate_host_port, etc.)
- tests/integration/conftest (imports get_test_database_url, validate_pg_version, etc.)
- tests/integration/test_overlap_constraint (imports create_appointment helper)

Affected API:
- Re-exports all public symbols from app.core.safety
- DatabaseSafetyError, _ALLOWED_PG_DBS, _PG_HOST, _PG_PORT, _PG_DRIVER,
  _EXPECTED_PG_MAJOR_VERSION, validate_* functions, build_test_database_url,
  build_migration_test_database_url(), get_migration_test_database_url()
"""

# Re-export everything from the canonical location so existing import paths
# continue to work without modification across the test suite and scripts.
from app.core.safety import (  # noqa: F401
    _ALLOWED_PG_DBS,
    _EXPECTED_PG_MAJOR_VERSION,
    # _NEON_TEST_ALLOWED_HOSTS moved to lazy accessor _get_neon_test_allowed_hosts()
    _PG_DRIVER,
    _PG_HOST,
    _PG_PORT,
    _PG_USER,
    MIGRATION_TEST_DATABASE_NAME,
    DatabaseSafetyError,
    _get_local_test_port,
    _parse_database_url,
    build_migration_test_database_url,
    build_test_database_url,
    get_migration_test_database_url,
    get_safe_test_database_url,
    get_test_database_url,
    validate_db_name,
    validate_disposable_confirmation,
    validate_driver,
    validate_host_port,
    validate_password,
    validate_pg_version,
)


# NOTE: The canonical source of all database-safety logic is now `app.core.safety`.
# All existing tests in tests/unit/test_db_safety.py continue to pass against it
# because this shim re-exports every public symbol unchanged.
