"""Centralized database safety configuration for integration tests.

This module provides the single source of truth for database connection
validation. All integration tests and the Alembic test-mode path must obtain
their connection through this module.

Importers/callers:
- tests/db_safety (re-export shim preserving old import paths)
- alembic.env (test-mode path)
- tests/integration/conftest (fixture setup)
- tests/unit/test_db_safety (unit coverage)
- scripts/detect_migration_state (migration detection)
"""

import os
import re
import urllib.parse

from sqlalchemy.engine import URL, make_url

_ALLOWED_PG_DBS = frozenset({"medislot_integration_test"})
MIGRATION_TEST_DATABASE_NAME = "medislot_migration_test"

_PG_DRIVER = "postgresql+asyncpg"
_PG_HOST = "localhost"
_PG_PORT = 5433
_WINDOWS_PG_PORT = 5432
_ALLOWED_LOCAL_TEST_PORTS = frozenset({_PG_PORT, 5434, 5435})
_LOCAL_TEST_PORT_ENV = "PGTEST_LOCAL_PORT"
_PG_USER = "postgres"

_EXPECTED_PG_MAJOR_VERSION = 18

_ALLOWED_CHANNEL_BINDING_MODES = frozenset({"disable", "prefer", "require"})
_ALLOWED_SSL_MODES = frozenset({"require"})
_SUPPORTED_ASYNCPG_SSL_MODES = frozenset({"disable", "require"})
_NEON_HOST_SUFFIX = ".neon.tech"

_ROUTING_QUERY_PARAMETERS = frozenset(
    {
        "host",
        "hostaddr",
        "port",
        "user",
        "username",
        "password",
        "database",
        "dbname",
        "passfile",
        "service",
        "servicefile",
        "target_session_attrs",
        "ssl",
        "sslcert",
        "sslkey",
        "sslrootcert",
        "sslcrl",
        "sslpassword",
        "sslnegotiation",
        "ssl_min_protocol_version",
        "ssl_max_protocol_version",
    }
)

_SSL_CONTROL_QUERY_PARAMETERS = frozenset({"sslmode"})
_ALLOWED_COMPATIBILITY_QUERY_PARAMETERS = frozenset({"channel_binding"})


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

    def __init__(self, port: int, expected_port: int) -> None:
        if port == _WINDOWS_PG_PORT:
            message = "Port 5432 is reserved for native Windows PostgreSQL."
        else:
            message = (
                f"Integration tests (local mode) require port {expected_port} "
                f"(Docker PostgreSQL 18), got {port}."
            )
        super().__init__(message)


class InvalidDatabaseUrlFormat(DatabaseSafetyError):
    """Raised when a supplied SQLAlchemy URL cannot be parsed safely."""

    def __init__(self) -> None:
        super().__init__("Invalid database URL format.")


def _get_neon_test_allowed_hosts() -> frozenset[str]:
    """Read the Neon hostname allowlist on every call."""
    raw = os.environ.get("NEON_TEST_ALLOWED_HOSTS", "")
    return frozenset(
        hostname.strip().lower() for hostname in re.split(r"[,;\s]+", raw) if hostname.strip()
    )


def _get_test_database_mode() -> str:
    """Read the test database mode from the environment on every call."""
    return os.environ.get("TEST_DATABASE_MODE", "local")


def _get_local_test_port() -> int:
    """Return the approved Docker test port, defaulting to the shared test port."""
    raw_port = os.environ.get(_LOCAL_TEST_PORT_ENV)
    if raw_port is None or raw_port == "":
        return _PG_PORT

    try:
        port = int(raw_port)
    except ValueError as exc:
        allowed_ports = ", ".join(str(value) for value in sorted(_ALLOWED_LOCAL_TEST_PORTS))
        raise DatabaseSafetyError(
            f"{_LOCAL_TEST_PORT_ENV} must be one of the approved local ports: {allowed_ports}."
        ) from exc

    if port not in _ALLOWED_LOCAL_TEST_PORTS:
        raise InvalidLocalDatabasePortError(port, _PG_PORT)

    return port


def validate_db_name(db_name: str) -> str:
    """Validate a database name against the explicit disposable allowlist."""
    normalized = db_name.strip()
    if normalized not in _ALLOWED_PG_DBS:
        raise UnapprovedDatabaseNameError(normalized)
    return normalized


def validate_host_port(host: str, port: int) -> tuple[str, int]:
    """Validate host and port against the active test database mode."""
    mode = _get_test_database_mode()

    if mode == "local":
        expected_port = _get_local_test_port()
        if host != _PG_HOST:
            raise DatabaseSafetyError(
                f"Integration tests (local mode) require host '{_PG_HOST}', "
                f"got '{host}'. Remote or non-localhost databases are not permitted."
            )
        if port != expected_port:
            raise InvalidLocalDatabasePortError(port, expected_port)

    elif mode == "remote":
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
    """Require the SQLAlchemy asyncpg driver."""
    if driver != _PG_DRIVER:
        raise DatabaseSafetyError(
            f"Integration tests require driver '{_PG_DRIVER}', got '{driver}'. "
            "Synchronous drivers are not permitted for integration tests."
        )
    return driver


def validate_password(password: str) -> str:
    """Require a non-empty test database password."""
    if not password:
        raise DatabaseSafetyError(
            "Integration tests require PGTEST_PASS to be set with the test database password."
        )

    if not password.strip():
        raise DatabaseSafetyError("PGTEST_PASS cannot be whitespace-only. Set a valid password.")

    return password


def validate_pg_version(version_string: str) -> int:
    """Validate the PostgreSQL major version."""
    if not version_string:
        raise DatabaseSafetyError("PostgreSQL version string is empty.")

    match = re.search(r"PostgreSQL\s+(\d+)", version_string)
    if not match:
        raise DatabaseSafetyError(
            f"Could not parse PostgreSQL major version from: '{version_string}'"
        )

    major_version = int(match.group(1))
    if major_version != _EXPECTED_PG_MAJOR_VERSION:
        raise DatabaseSafetyError(
            f"Expected PostgreSQL {_EXPECTED_PG_MAJOR_VERSION}, "
            f"got version {major_version}. "
            f"Full version string: '{version_string}'"
        )

    return major_version


def validate_disposable_confirmation() -> None:
    """Require explicit confirmation that the target database is disposable."""
    if os.environ.get("PGTEST_DISPOSABLE_CONFIRM", "") != "YES":
        raise DatabaseSafetyError(
            "Integration tests require explicit disposable database confirmation. "
            "Set PGTEST_DISPOSABLE_CONFIRM=YES to confirm the target is disposable."
        )


def _single_query_parameter(
    query: dict,
    parameter: str,
    *,
    url_name: str,
) -> str | None:
    """Return one query parameter value, rejecting repeated values."""
    value = query.get(parameter)
    if value is None:
        return None

    values = (value,) if isinstance(value, str) else tuple(value)

    if len(values) != 1:
        raise DatabaseSafetyError(f"{url_name} must not repeat the '{parameter}' query parameter.")

    return values[0]


def _validate_asyncpg_query_parameters(
    query: dict,
    *,
    url_name: str,
) -> dict[str, str]:
    """Reject query parameters that can rewrite connection identity or TLS policy."""
    repeated = sorted(
        parameter
        for parameter, value in query.items()
        if not isinstance(value, str) and len(tuple(value)) != 1
    )
    if repeated:
        raise DatabaseSafetyError(
            f"{url_name} must not repeat the '{repeated[0]}' query parameter."
        )

    routing = sorted(set(query).intersection(_ROUTING_QUERY_PARAMETERS))
    if routing:
        raise DatabaseSafetyError(
            f"{url_name} contains the routing query parameter '{routing[0]}', "
            "which could override the validated connection identity."
        )

    accepted = _SSL_CONTROL_QUERY_PARAMETERS | _ALLOWED_COMPATIBILITY_QUERY_PARAMETERS
    unsupported = sorted(set(query).difference(accepted))

    if unsupported:
        raise DatabaseSafetyError(f"{url_name} contains unsupported connection query parameters.")

    values: dict[str, str] = {}

    for parameter in sorted(set(query).intersection(accepted)):
        value = _single_query_parameter(
            query,
            parameter,
            url_name=url_name,
        )

        if not value:
            raise DatabaseSafetyError(f"{url_name} has an empty '{parameter}' query parameter.")

        values[parameter] = value

    channel_binding = values.get("channel_binding")
    if channel_binding is not None and channel_binding not in _ALLOWED_CHANNEL_BINDING_MODES:
        raise DatabaseSafetyError(f"{url_name} has an unsupported channel_binding mode.")

    return values


def _extract_and_validate_neon_host(raw_host: str) -> str:
    """Validate an exact Neon hostname against NEON_TEST_ALLOWED_HOSTS."""
    if not raw_host:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL missing host component. "
            "Ensure the URL contains a valid hostname."
        )

    if ":" in raw_host:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL host '{raw_host}' must not contain a port number. "
            "Neon connection strings do not include ports."
        )

    if "@" in raw_host:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL contains unexpected '@' in host '{raw_host}'. "
            "Remove credentials from the host portion; place them before the hostname."
        )

    normalized = raw_host.lower()
    allowed = _get_neon_test_allowed_hosts()

    if not allowed:
        raise DatabaseSafetyError(
            "No Neon test endpoints configured. Set NEON_TEST_ALLOWED_HOSTS "
            "with one or more trusted Neon test hostnames."
        )

    if normalized not in allowed:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL host '{normalized}' is not in the approved "
            "NEON_TEST_ALLOWED_HOSTS allowlist."
        )

    return normalized


def _validate_neon_url(url_str: str) -> str:
    """Validate a remote Neon test URL and return its approved hostname."""
    if not url_str:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL is not set. Set it when TEST_DATABASE_MODE=remote."
        )

    validate_disposable_confirmation()

    try:
        url = make_url(url_str)
    except Exception as exc:
        raise DatabaseSafetyError(f"Invalid NEON_TEST_DATABASE_URL format: {exc}") from exc

    query_parameters = _validate_asyncpg_query_parameters(
        url.query,
        url_name="NEON_TEST_DATABASE_URL",
    )

    if url.drivername != _PG_DRIVER:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL must use driver '{_PG_DRIVER}', got '{url.drivername}'."
        )

    if url.database not in _ALLOWED_PG_DBS:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL must target an approved test database. "
            f"Approved databases: {', '.join(sorted(_ALLOWED_PG_DBS))}. "
            f"Got: '{url.database}'."
        )

    if url.port is not None:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL must not contain a port number ({url.port}). "
            "Neon connection strings use a hostname only."
        )

    validated_host = _extract_and_validate_neon_host(url.host or "")

    ssl_mode = query_parameters.get("sslmode")
    if ssl_mode is None:
        raise DatabaseSafetyError(
            "NEON_TEST_DATABASE_URL must include 'sslmode=require' for TLS encryption."
        )

    if ssl_mode not in _ALLOWED_SSL_MODES:
        raise DatabaseSafetyError(
            f"NEON_TEST_DATABASE_URL sslmode='{ssl_mode}' is not sufficient. "
            "Only sslmode=require is supported for remote asyncpg test connections."
        )

    return validated_host


def _strip_channel_binding_from_url(url_str: str) -> str:
    """Remove channel_binding, which asyncpg does not accept as a connect argument."""
    parsed = urllib.parse.urlparse(url_str)
    query_parameters = urllib.parse.parse_qs(
        parsed.query,
        keep_blank_values=True,
    )

    clean_query = urllib.parse.urlencode(
        {key: values for key, values in query_parameters.items() if key != "channel_binding"},
        doseq=True,
    )

    return urllib.parse.urlunparse(parsed._replace(query=clean_query))


def _parse_database_url(url: str) -> tuple[str, bool | None]:
    """Validate a PostgreSQL URL and derive the asyncpg SSL connect argument.

    sslmode is consumed here and converted to asyncpg's ssl argument.
    channel_binding is removed because asyncpg does not accept it as a
    direct connection keyword argument.

    Neon endpoints must explicitly request TLS with sslmode=require.
    Local Docker URLs may omit sslmode and retain the existing non-TLS behavior.
    """
    try:
        parsed = urllib.parse.urlparse(url)
        hostname = parsed.hostname
    except (TypeError, ValueError) as exc:
        raise InvalidDatabaseUrlFormat from exc

    if parsed.scheme != _PG_DRIVER:
        raise DatabaseSafetyError(f"Database URL must use the '{_PG_DRIVER}' driver.")

    query_parameters = urllib.parse.parse_qs(
        parsed.query,
        keep_blank_values=True,
    )

    validated_parameters = _validate_asyncpg_query_parameters(
        query_parameters,
        url_name="Database URL",
    )

    sslmode = validated_parameters.get("sslmode")

    if sslmode is not None and sslmode not in _SUPPORTED_ASYNCPG_SSL_MODES:
        raise DatabaseSafetyError("Unsupported asyncpg sslmode.")

    normalized_host = (hostname or "").lower()
    is_neon_host = normalized_host == "neon.tech" or normalized_host.endswith(_NEON_HOST_SUFFIX)

    if is_neon_host and sslmode != "require":
        raise DatabaseSafetyError(
            "Neon database URLs must include 'sslmode=require'. "
            "TLS encryption is required for Neon connections."
        )

    clean_query = urllib.parse.urlencode(
        {
            key: values
            for key, values in query_parameters.items()
            if key not in {"sslmode", "channel_binding"}
        },
        doseq=True,
    )

    ssl_arg = False if sslmode is None else sslmode == "require"

    clean_url = urllib.parse.urlunparse(parsed._replace(query=clean_query))

    return clean_url, ssl_arg


def build_test_database_url() -> str:
    """Build a validated local or remote integration-test database URL."""
    mode = _get_test_database_mode()

    if mode == "local":
        validate_disposable_confirmation()

        db_name = os.environ.get("PGDATABASE", "")
        if not db_name:
            raise DatabaseSafetyError(
                "Integration tests (local mode) require PGDATABASE to be set. "
                f"Approved: {', '.join(sorted(_ALLOWED_PG_DBS))}."
            )

        approved_name = validate_db_name(db_name)

        password = os.environ.get("PGTEST_PASS", "")
        validate_password(password)

        port = _get_local_test_port()
        host, port = validate_host_port(_PG_HOST, port)
        validate_driver(_PG_DRIVER)

        url = URL.create(
            drivername=_PG_DRIVER,
            username=_PG_USER,
            password=password,
            host=host,
            port=port,
            database=approved_name,
        )

        return url.render_as_string(hide_password=False)

    if mode == "remote":
        if not _get_neon_test_allowed_hosts():
            raise DatabaseSafetyError(
                "Remote test mode requires NEON_TEST_ALLOWED_HOSTS to be set "
                "with at least one trusted Neon hostname."
            )

        neon_url = os.environ.get("NEON_TEST_DATABASE_URL", "")
        if not neon_url:
            raise DatabaseSafetyError("Remote test mode requires NEON_TEST_DATABASE_URL to be set.")

        _validate_neon_url(neon_url)

        # Credentials remain in the returned URL because the driver needs
        # them to authenticate. Never log or print this URL.
        return _strip_channel_binding_from_url(neon_url)

    raise DatabaseSafetyError(f"Unknown TEST_DATABASE_MODE '{mode}'. Expected 'local' or 'remote'.")


def build_migration_test_database_url() -> str:
    """Build a URL restricted to the dedicated local migration-test database."""
    if _get_test_database_mode() != "local":
        raise DatabaseSafetyError("Migration tests require local test database mode.")

    validate_disposable_confirmation()

    db_name = os.environ.get("PGDATABASE", "")
    if db_name != MIGRATION_TEST_DATABASE_NAME:
        raise DatabaseSafetyError(
            f"Migration tests require PGDATABASE to be exactly '{MIGRATION_TEST_DATABASE_NAME}'."
        )

    password = os.environ.get("PGTEST_PASS", "")
    validate_password(password)

    port = _get_local_test_port()
    host, port = validate_host_port(_PG_HOST, port)
    validate_driver(_PG_DRIVER)

    url = URL.create(
        drivername=_PG_DRIVER,
        username=_PG_USER,
        password=password,
        host=host,
        port=port,
        database=MIGRATION_TEST_DATABASE_NAME,
    )

    return url.render_as_string(hide_password=False)


def get_test_database_url() -> str:
    """Return a validated integration-test database URL without caching."""
    return build_test_database_url()


def get_migration_test_database_url() -> str:
    """Return the validated URL for the dedicated local migration-test database."""
    return build_migration_test_database_url()


def get_safe_test_database_url() -> str:
    """Return the test database URL with its password redacted."""
    url = make_url(build_test_database_url())

    safe_url = URL.create(
        drivername=url.drivername,
        username=url.username,
        password=None,
        host=url.host,
        port=url.port,
        database=url.database,
        query=url.query,
    )

    return safe_url.render_as_string(hide_password=True)
