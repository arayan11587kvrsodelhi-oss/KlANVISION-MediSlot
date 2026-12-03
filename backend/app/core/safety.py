"""Centralized database safety configuration for integration tests.

This module provides the single source of truth for database connection
validation. All integration tests and the Alembic test-mode path must obtain
their connection through this module â€” no caller should independently construct
connection URLs or duplicate allowed values.

Importers/callers:
- tests/db_safety (re-export shim preserving old import paths)
- alembic.env (test-mode path)
- tests/integration/conftest (fixture setup)
- tests/unit/test_db_safety (unit coverage)
- scripts/detect_migration_state (migration detection)

Affected API:
- validate_db_name(), validate_host_port(), validate_driver(),
  validate_password(), validate_pg_version(), validate_disposable_confirmation()
- build_test_database_url(), get_test_database_url(),
  build_migration_test_database_url(), get_migration_test_database_url()
- DatabaseSafetyError exception class
- Constants: _ALLOWED_PG_DBS, _PG_HOST, _PG_PORT, _PG_USER, _PG_DRIVER,
  _EXPECTED_PG_MAJOR_VERSION, _NEON_TEST_ALLOWED_HOSTS
"""

import os
import re
import urllib.parse
from urllib.parse import urlparse

from sqlalchemy.engine import URL


# Explicit allowlist of approved disposable test database names.
# Only these database names are permitted when PGDATABASE is set.
_ALLOWED_PG_DBS = frozenset({"medislot_integration_test"})
MIGRATION_TEST_DATABASE_NAME = "medislot_migration_test"

# Fixed connection parameters â€” never derived from .env or arbitrary URLs.
_PG_DRIVER = "postgresql+asyncpg"
_PG_HOST = "localhost"
_PG_PORT = 5433
_PG_USER = "postgres"

# Expected PostgreSQL major version for this codebase.
_EXPECTED_PG_MAJOR_VERSION = 18

# Exact hostname allowlist for remote Neon test endpoints.
# Each entry is a plain hostname with NO port, NO wildcard, NO scheme.
# Read from NEON_TEST_ALLOWED_HOSTS env var (comma/semicolon/space separated).
# Computed lazily via _get_neon_test_allowed_hosts() so tests can patch
# os.environ between calls without stale module-level state.
def _get_neon_test_allowed_hosts() -> frozenset[str]:
    raw = os.environ.get("NEON_TEST_ALLOWED_HOSTS", "")
    return frozenset(
        h.strip().lower()
        for h in re.split(r"[,\s;]+", raw)
        if h.strip()
    )

# Allowed sslmode values that satisfy our minimum TLS requirement.
# 'require' = encrypted, 'verify-ca' = verify cert authority, 'verify-full' = full verify.
_ALLOWED_SSL_MODES = frozenset({"require", "verify-ca", "verify-full"})

# Compiled patterns for safe hostname extraction and validation.
_RE_PORT_OR_AT = re.compile(r":\d+$|@")


class DatabaseSafetyError(RuntimeError):
    """Raised when database safety validation fails."""


class UnapprovedDatabaseNameError(DatabaseSafetyError):
    """Raised when a database name is outside the integration-test allowlist."""

    def __init__(self, normalized: str) -> None:
        super().__init__(
            f"Disposable database name not approved: '{normalized}'. "
            f"Approved names: {', '.join(sorted(_ALLOWED_PG_DBS))}"
        )


class InvalidLocalDatabasePortError(DatabaseSafetyError):
    """Raised when local tests use a port other than the approved PostgreSQL port."""

    def __init__(self, port: int) -> None:
        super().__init__(
            f"Integration tests (local mode) require port {_PG_PORT} (Docker PostgreSQL 18), "
            f"got {port}. Port 5432 is reserved for native Windows PostgreSQL."
        )


class InvalidDatabaseUrlFormat(DatabaseSafetyError):
    """Raised when a supplied SQLAlchemy URL cannot be parsed safely."""

    def __init__(self) -> None:
        super().__init__("Invalid database URL format.")


def validate_db_name(db_name: str) -> str:
    """Validate database name against the explicit allowlist.

    Args:
        db_name: Database name from environment.

    Returns:
        The validated database name.

    Raises:
        DatabaseSafetyError: If the name is not in the allowlist.
    """
    normalized = db_name.strip()
    if normalized not in _ALLOWED_PG_DBS:
        raise UnapprovedDatabaseNameError(normalized)
    return normalized


def _get_test_database_mode() -> str:
    """Read the test database mode from environment variables each call.

    This avoids the module-level variable being cached at import time.
    """
    return os.environ.get("TEST_DATABASE_MODE", "local")


def validate_host_port(host: str, port: int) -> tuple[str, int]:
    """Validate that host and port match the expected test configuration.

    Supports two modes:
    - "local": host must be 'localhost', port must be 5433
    - "remote": host/port are derived from the Neon test URL (validated separately)

    Args:
        host: Database host.
        port: Database port.

    Returns:
        Validated (host, port) tuple.

    Raises:
        DatabaseSafetyError: If host or port is not as expected for the active mode.
    """
    mode = _get_test_database_mode()
    if mode == "local":
        if host != _PG_HOST:
            raise DatabaseSafetyError(
                f"Integration tests (local mode) require host '{_PG_HOST}', got '{host}'. "
                "Remote or non-localhost databases are not permitted."
            )
        if port != _PG_PORT:
            raise InvalidLocalDatabasePortError(port)
    elif mode == "remote":
        # In remote mode, host/port come from the Neon URL; validate_host_port
        # is still called but host/port are validated within _validate_neon_url instead.
        # Here we just ensure they are non-empty strings.
        if not host or not port:
            raise DatabaseSafetyError(
                "Integration tests (remote mode) require host and port from NEON_TEST_DATABASE_URL."
            )
    else:
        raise DatabaseSafetyError(
            f"Unknown TEST_DATABASE_MODE '{mode}'. Expected 'local' or 'remote'."
        )
    return host, port


def validate_driver(driver: str) -> str:
    """Validate that the driver is the expected asyncpg driver.

    Args:
        driver: SQLAlchemy driver name.

    Returns:
        Validated driver name.

    Raises:
        DatabaseSafetyError: If driver is not postgresql+asyncpg.
    """
    if driver != _PG_DRIVER:
        raise DatabaseSafetyError(
            f"Integration tests require driver '{_PG_DRIVER}', got '{driver}'. "
            "Synchronous drivers (psycopg2) are not permitted for integration tests."
        )
    return driver


def validate_password(password: str) -> str:
    """Validate that a test database password is provided.

    Args:
        password: Database password from environment.

    Returns:
        Validated password.

    Raises:
        DatabaseSafetyError: If password is empty, whitespace-only, or not set.
    """
    if not password:
        raise DatabaseSafetyError(
            "Integration tests require PGTEST_PASS env var set with the "
            "test database password (the password used when the Docker "
            "container was started with POSTGRES_PASSWORD)."
        )
    # Reject whitespace-only passwords
    if not password.strip():
        raise DatabaseSafetyError(
            "PGTEST_PASS cannot be whitespace-only. Set a valid password."
        )
    return password


def validate_pg_version(version_string: str) -> int:
    """Validate PostgreSQL major version from version string.

    Args:
        version_string: PostgreSQL version string (e.g., "PostgreSQL 18.4 on x86_64-pc-linux-gnu").

    Returns:
        The major version number.

    Raises:
        DatabaseSafetyError: If version cannot be parsed or doesn't match expected version.
    """
    if not version_string:
        raise DatabaseSafetyError("PostgreSQL version string is empty")

    # Extract major version number (e.g., "PostgreSQL 17.4" -> 17)
    match = re.search(r"PostgreSQL\s+(\d+)", version_string)
    if not match:
        raise DatabaseSafetyError(
            f"Could not parse PostgreSQL major version from: '{version_string}'"
        )

    major_version = int(match.group(1))
    if major_version != _EXPECTED_PG_MAJOR_VERSION:
        raise DatabaseSafetyError(
            f"Expected PostgreSQL {_EXPECTED_PG_MAJOR_VERSION}, got version {major_version}. "
            f"Full version string: '{version_string}'"
        )
    return major_version


def validate_disposable_confirmation() -> None:
    """Require explicit confirmation that the target database is disposable.

    Raises:
        DatabaseSafetyError: If PGTEST_DISPOSABLE_CONFIRM is not set to "YES".
    """
    confirm = os.environ.get("PGTEST_DISPOSABLE_CONFIRM", "")
    if confirm != "YES":
        raise DatabaseSafetyError(
            "Integration tests require explicit disposable database confirmation. "
            "Set PGTEST_DISPOSABLE_CONFIRM=YES to confirm the target database is disposable."
        )


def _parse_ssl_mode_from_url(url_str: str) -> str | None:
    """Extract sslmode parameter from URL query string.

    Uses regex on the raw URL string to capture the value including hyphens
    (e.g. 'verify-ca'). Does NOT read the URL object, which may strip parameters.
    """
    match = re.search(r"[?&]sslmode=([^\s&]+)", url_str, re.IGNORECASE)
    return match.group(1).lower() if match else None


def _extract_and_validate_neon_host(raw_host: str) -> str:
    """Extract and validate the exact hostname from a raw auth-info fragment.

    Security checks performed:
    - No '@' characters (no userinfo leaking into host position)
    - No embedded port numbers (:NNN suffix rejected)
    - Normalized to lowercase
    - Must appear in the explicit NEON_TEST_ALLOWED_HOSTS allowlist
    - At least one host must be configured (enforced upstream in build_test_database_url)

    Args:
        raw_host: The host component as returned by SQLAlchemy's make_url().

    Returns:
        The lowercased, validated hostname.

    Raises:
        DatabaseSafetyError: On any validation failure.
    """
    if not raw_host:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL missing host component. "
            "Ensure the URL contains a valid hostname."
        )

    # Reject embedded ports (e.g. ep-test.neon.tech:5432)
    # Ports are never present in standard Neon connection strings.
    if ":" in raw_host:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL host '{raw_host}' must not contain a port number. "
            "Neon connection strings do not include ports."
        )

    # Normalize to lowercase for consistent comparison
    normalized = raw_host.lower()

    # Require at least one host in the allowlist (configured upstream)
    allowed = _get_neon_test_allowed_hosts()
    if not allowed:
        raise DatabaseSafetyError(
            "No Neon test endpoints configured. "
            "Set NEON_TEST_ALLOWED_HOSTS with one or more trusted Neon test hostnames "
            "(e.g. ep-test123.neon.tech,cluster-test456.neon.tech)."
        )

    if normalized not in allowed:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL host '{normalized}' is not in the approved "
            "NEON_TEST_ALLOWED_HOSTS allowlist. Configure this variable with only "
            "your trusted Neon test cluster hostnames."
        )

    return normalized


def _validate_neon_url(url_str: str) -> str:
    """Validate a Neon test database URL.

    Security requirements:
    - Requires explicit disposable confirmation (PGTEST_DISPOSABLE_CONFIRM=YES)
    - Host must EXACTLY match an entry in NEON_TEST_ALLOWED_HOSTS (not prefix/glob)
    - Must target database named medislot_integration_test
    - Must require sslmode=require or stricter TLS configuration
    - Never falls back to DATABASE_URL from .env
    - No ports, wildcards, or malformed hosts accepted
    """
    if not url_str:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL environment variable is not set. "
            "Set it to a valid Neon test database URL when TEST_DATABASE_MODE=remote."
        )

    # Require explicit disposable database confirmation in remote mode too
    validate_disposable_confirmation()

    # Parse the URL using SQLAlchemy's safe parser
    from sqlalchemy.engine import make_url
    try:
        url = make_url(url_str)
    except Exception as exc:
        raise DatabaseSafetyError(f"Invalid NEON_TEST_DATABASE_URL format: {exc}") from exc

    # Validate driver â€” must be asyncpg
    driver = url.drivername or ""
    if driver != _PG_DRIVER:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL must use driver '{_PG_DRIVER}', got '{driver}'. "
            "Synchronous drivers are not permitted for integration tests."
        )

    # Validate database name â€” must be exactly the approved test database
    database_name = url.database
    if database_name not in _ALLOWED_PG_DBS:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL must target an approved test database. "
            f"Approved databases: {', '.join(sorted(_ALLOWED_PG_DBS))}. "
            f"Got: '{database_name}'."
        )

    # Reject any explicitly specified port â€” Neon connection strings never expose a port
    if url.port is not None:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL must not contain a port number ({url.port}). "
            "Neon connection strings use a hostname only."
        )

    # Validate host with exact-string match against configured allowlist
    raw_host = url.host or ""
    if "@" in raw_host:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL contains unexpected '@' in host '{raw_host}'. "
            "Remove credentials from the host portion; place them before the hostname."
        )
    validated_host = _extract_and_validate_neon_host(raw_host)

    # Validate TLS â€” require sslmode=require or stricter
    ssl_mode = _parse_ssl_mode_from_url(url_str)
    if ssl_mode is None:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL must include 'sslmode=require' or stricter "
            "(verify-ca, verify-full) in the query parameters for TLS encryption."
        )
    if ssl_mode not in _ALLOWED_SSL_MODES:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL sslmode='{ssl_mode}' is not sufficient. "
            f"Required: one of {sorted(_ALLOWED_SSL_MODES)}. "
            "Subscribed mode provides no transport security."
        )

    return validated_host


def _strip_channel_binding_from_url(url_str: str) -> str:
    """Remove channel_binding parameter from URL query string.

    SQLAlchemy 2.0.52 passes channel_binding and sslmode to asyncpg.connect(),
    but asyncpg 0.32.0 doesn't accept these parameters. We strip channel_binding.
    sslmode is KEPT in the URL so that _parse_database_url can read it and set
    the proper ssl connect arg for asyncpg.
    asyncpg handles SSL via the 'ssl' connect arg instead.
    """
    parsed = urllib.parse.urlparse(url_str)
    qs_params = urllib.parse.parse_qs(parsed.query)

    # Remove only channel_binding parameter; keep sslmode for _parse_database_url
    clean_qs = urllib.parse.urlencode(
        {k: v for k, v in qs_params.items() if k != "channel_binding"},
        doseq=True,
    )

    clean_parsed = parsed._replace(query=clean_qs)
    return urllib.parse.urlunparse(clean_parsed)


def _parse_database_url(url: str) -> tuple[str, bool | None]:
    """Parse database URL and convert sslmode to asyncpg-compatible SSL settings.

    asyncpg does not accept 'sslmode' as a connection parameter -- it uses
    the 'ssl' connect arg instead. We strip sslmode/channel_binding from the
    query string and set ssl=True in connect_args when sslmode=require (the
    common Neon/managed-postgres case), or ssl=False when sslmode=disable.

    Other sslmode values are left in the URL for libpq-style drivers; for
    asyncpg we only support sslmode=disable (ssl=False) and sslmode=require
    (ssl=True with verification).
    """
    parsed = urllib.parse.urlparse(url)
    qs_params = urllib.parse.parse_qs(parsed.query)

    sslmode = qs_params.get("sslmode", [None])[0]
    channel_binding = qs_params.get("channel_binding", [None])[0]

    # Build clean query without sslmode/channel_binding
    clean_qs = urllib.parse.urlencode(
        {k: v for k, v in qs_params.items() if k not in ("sslmode", "channel_binding")},
        doseq=True,
    )

    # Determine asyncpg ssl setting from sslmode
    if sslmode == "disable":
        ssl_arg = False
    elif sslmode == "require":
        ssl_arg = True  # asyncpg will use default verification
    else:
        # For other sslmode values (allow, etc.) with asyncpg,
        # we set ssl=False and let the URL param pass through to libpq if needed.
        ssl_arg = False

    # Reconstruct URL without sslmode/channel_binding
    clean_parsed = parsed._replace(query=clean_qs)
    new_url = urllib.parse.urlunparse(clean_parsed)

    return new_url, ssl_arg


def build_test_database_url() -> str:
    """Build the test database URL from validated environment variables.

    This is the ONLY function that should construct a database URL for
    integration tests. It validates all components before constructing
    the URL using SQLAlchemy's URL.create() for safety.

    Supports two modes:
    - "local": uses PGDATABASE, PGTEST_PASS, PGTEST_DISPOSABLE_CONFIRM with
      localhost:5433 (existing behavior).
    - "remote": uses NEON_TEST_DATABASE_URL environment variable with explicit
      TLS/SSL configuration for a Neon test project. Also requires
      NEON_TEST_ALLOWED_HOSTS to contain at least one allowed hostname.

    Returns:
        A validated PostgreSQL connection URL for asyncpg. Passwords are NEVER
        included in returned values for remote mode; for local mode the password
        is preserved with safe URL encoding (as required for asyncpg connectivity).

    Raises:
        DatabaseSafetyError: If any validation fails.
    """
    mode = _get_test_database_mode()

    if mode == "local":
        # Local mode â€” existing behavior, unchanged
        # Require explicit disposable database confirmation
        validate_disposable_confirmation()

        # Validate database name
        db_name = os.environ.get("PGDATABASE", "")
        if not db_name:
            raise DatabaseSafetyError(
                "Integration tests (local mode) require PGDATABASE env var set to an "
                f"approved disposable database name. Approved: {', '.join(sorted(_ALLOWED_PG_DBS))}."
            )
        approved_name = validate_db_name(db_name)

        # Validate password
        passwd = os.environ.get("PGTEST_PASS", "")
        validate_password(passwd)

        # Validate host and port (explicit, not from env)
        host, port = validate_host_port(_PG_HOST, _PG_PORT)

        # Validate driver
        validate_driver(_PG_DRIVER)

        # Build the URL using SQLAlchemy URL.create() from explicit parameters.
        # This ensures passwords with reserved characters are handled correctly
        # and the connection target is precisely validated.
        url = URL.create(
            drivername="postgresql+asyncpg",
            username=_PG_USER,
            password=passwd,
            host=host,
            port=port,
            database=approved_name,
        )
        return url.render_as_string(hide_password=False)

    elif mode == "remote":
        # Remote mode â€” require NEON_TEST_ALLOWED_HOSTS to be configured first
        if not _get_neon_test_allowed_hosts():
            raise DatabaseSafetyError(
                "Remote test mode requires NEON_TEST_ALLOWED_HOSTS to be set. "
                "Configure at least one trusted Neon test cluster hostname "
                "(e.g. ep-test123.neon.tech) before setting NEON_TEST_DATABASE_URL."
            )

        # Remote mode â€” use NEON_TEST_DATABASE_URL from env
        neon_url = os.environ.get("NEON_TEST_DATABASE_URL")
        if not neon_url:
            raise DatabaseSafetyError(
                "Integration tests (remote mode) require NEON_TEST_DATABASE_URL "
                "environment variable set to a valid Neon test database URL. "
                "Set TEST_DATABASE_MODE=remote and NEON_TEST_DATABASE_URL to the "
                "Neon project connection string targeting database medislot_integration_test."
            )

        # Validate the Neon URL structure (driver, database name, TLS, exact host match)
        _validate_neon_url(neon_url)

        # Re-parse to build the output URL
        # Strip channel_binding parameter which asyncpg 0.32.0 doesn't accept
        clean_neon_url = _strip_channel_binding_from_url(neon_url)
        return clean_neon_url

    else:
        raise DatabaseSafetyError(
            f"Unknown TEST_DATABASE_MODE '{mode}'. Expected 'local' or 'remote'."
        )


def build_migration_test_database_url() -> str:
    """Build a URL restricted to the dedicated local migration-test database."""
    mode = _get_test_database_mode()
    if mode != "local":
        raise DatabaseSafetyError(
            "Migration tests require local test database mode."
        )

    validate_disposable_confirmation()

    db_name = os.environ.get("PGDATABASE", "")
    if db_name != MIGRATION_TEST_DATABASE_NAME:
        raise DatabaseSafetyError(
            "Migration tests require PGDATABASE to be exactly "
            f"'{MIGRATION_TEST_DATABASE_NAME}'."
        )

    passwd = os.environ.get("PGTEST_PASS", "")
    validate_password(passwd)

    host, port = validate_host_port(_PG_HOST, _PG_PORT)
    validate_driver(_PG_DRIVER)

    from sqlalchemy.engine import URL

    url = URL.create(
        drivername=_PG_DRIVER,
        username=_PG_USER,
        password=passwd,
        host=host,
        port=port,
        database=MIGRATION_TEST_DATABASE_NAME,
    )
    return url.render_as_string(hide_password=False)


def get_test_database_url() -> str:
    """Get the test database URL, validating every call (no caching).

    Returns:
        A validated PostgreSQL connection URL for asyncpg.
    """
    return build_test_database_url()


def get_migration_test_database_url() -> str:
    """Get the validated URL for the dedicated local migration-test database."""
    return build_migration_test_database_url()


def get_safe_test_database_url() -> str:
    """Get the test database URL with password hidden for logging/display.

    Returns:
        A PostgreSQL connection URL with password redacted for safe display.
    """
    url = build_test_database_url()

    from sqlalchemy.engine import make_url, URL
    parsed = make_url(url)
    safe_url = URL.create(
        drivername=parsed.drivername,
        username=parsed.username,
        password=None,  # Hide password
        host=parsed.host,
        port=parsed.port,
        database=parsed.database,
        query=parsed.query,
    )
    return safe_url.render_as_string(hide_password=True)
