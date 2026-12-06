"""Alembic environment configuration.

Supports both non-test and test modes:

- Non-test: Requires MIGRATION_DATABASE_URL, a direct PostgreSQL connection.
  Never falls back to the runtime DATABASE_URL.
- Test: Requires explicit ALEMBIC_TEST_MODE=1 and
  ALEMBIC_TEST_DATABASE_KIND and ALEMBIC_TEST_DATABASE_URL, validated against
  the approved database for that kind.

Test mode requirements:
- ALEMBIC_TEST_MODE must be exactly "1".
- ALEMBIC_TEST_DATABASE_URL must match the approved disposable database URL.
- PGTEST_DISPOSABLE_CONFIRM must be set to "YES" and validated by the safety module.
- PostgreSQL server version is validated before migrations execute.
- Offline migration execution is not supported in test mode.

Importers/callers:
- Alembic CLI (alembic upgrade, alembic revision, etc.).
- Pytest integration tests (via subprocess with test-mode environment variables).

Important:
- Test mode never reads MIGRATION_DATABASE_URL or DATABASE_URL.
- Non-test mode always uses MIGRATION_DATABASE_URL.
- Percent signs are escaped for Alembic ConfigParser interpolation.
"""

import asyncio
import os
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import pool, text
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlmodel import SQLModel

from alembic import context
from app.core.config import get_settings
from app.core.safety import (
    DatabaseSafetyError,
    InvalidDatabaseUrlFormat,
    _parse_database_url,
    build_migration_test_database_url,
    build_test_database_url,
    validate_pg_version,
)


class AlembicConfigurationError(RuntimeError):
    """Raised when Alembic environment configuration is invalid."""


class AlembicTestModeNotEnabledError(AlembicConfigurationError):
    """Raised when test database settings exist without explicit test mode."""

    def __init__(self) -> None:
        super().__init__(
            "ALEMBIC test database settings are present but ALEMBIC_TEST_MODE "
            "is not '1'. Set ALEMBIC_TEST_MODE=1 to enable test mode, or "
            "remove the ALEMBIC_TEST_DATABASE_* settings for non-test execution."
        )


class InvalidAlembicTestModeError(AlembicConfigurationError):
    """Raised when ALEMBIC_TEST_MODE has an unsupported value."""

    def __init__(self, value: str) -> None:
        super().__init__(
            f"ALEMBIC_TEST_MODE has invalid value: '{value}'. "
            "Must be '1' for test mode, or unset/empty for non-test mode."
        )


class MissingAlembicTestDatabaseUrlError(AlembicConfigurationError):
    """Raised when test mode has no explicit database URL."""

    def __init__(self) -> None:
        super().__init__(
            "ALEMBIC_TEST_MODE=1 but ALEMBIC_TEST_DATABASE_URL is not set. "
            "Set the test mode, database kind, and approved disposable URL."
        )


class AlembicTestDatabaseValidationError(AlembicConfigurationError):
    """Raised when the safety module rejects the test database configuration."""

    def __init__(self, error: DatabaseSafetyError) -> None:
        super().__init__(f"Test database validation failed: {error}")


class AlembicTestDatabaseMismatchError(AlembicConfigurationError):
    """Raised when the supplied test URL differs from the approved URL."""

    def __init__(self, kind: str) -> None:
        super().__init__(
            f"ALEMBIC_TEST_DATABASE_URL does not match the approved database for kind '{kind}'."
        )


class AlembicOfflineTestModeError(AlembicConfigurationError):
    """Raised when offline migrations are attempted in test mode."""

    def __init__(self) -> None:
        super().__init__(
            "Offline migration mode is not supported in test mode. "
            "Use online mode with a live disposable test database."
        )


class InvalidAlembicTestDatabaseKind(RuntimeError):
    """Raised when test mode does not select a supported database kind."""

    def __init__(self) -> None:
        super().__init__("Invalid ALEMBIC_TEST_DATABASE_KIND.")


def _parse_database_url_for_asyncpg(url: str) -> tuple[str, bool | None]:
    """Use the shared SSL/routing policy for the Alembic URL.

    Test and non-test execution share one policy: approved compatibility
    options (e.g. channel_binding) are accepted, while query parameters
    that can override the connection identity or TLS material are rejected.
    """
    return _parse_database_url(url)


# Alembic Config object.
config = context.config

# Interpret the config file for Python logging.
if (
    config.config_file_name is not None
    and config.config_file_name.lower().endswith(".ini")
    and Path(config.config_file_name).is_file()
):
    fileConfig(config.config_file_name)


# ---------------------------------------------------------------------------
# Test-mode detection and validation
# ---------------------------------------------------------------------------

_ALEMBIC_TEST_MODE_RAW = os.environ.get("ALEMBIC_TEST_MODE")
_ALEMBIC_TEST_DATABASE_URL_RAW = os.environ.get("ALEMBIC_TEST_DATABASE_URL")
_ALEMBIC_TEST_DATABASE_KIND_RAW = os.environ.get("ALEMBIC_TEST_DATABASE_KIND")

if _ALEMBIC_TEST_MODE_RAW is None or _ALEMBIC_TEST_MODE_RAW == "":
    if _ALEMBIC_TEST_DATABASE_URL_RAW or _ALEMBIC_TEST_DATABASE_KIND_RAW:
        raise AlembicTestModeNotEnabledError

    ALEMBIC_TEST_MODE = False
    ALEMBIC_TEST_DATABASE_URL = ""
    ALEMBIC_TEST_DATABASE_KIND = ""

elif _ALEMBIC_TEST_MODE_RAW != "1":
    raise InvalidAlembicTestModeError(_ALEMBIC_TEST_MODE_RAW)

else:
    ALEMBIC_TEST_MODE = True
    ALEMBIC_TEST_DATABASE_URL = _ALEMBIC_TEST_DATABASE_URL_RAW or ""
    ALEMBIC_TEST_DATABASE_KIND = _ALEMBIC_TEST_DATABASE_KIND_RAW or ""


def _assert_valid_test_mode_setup() -> None:
    """Validate all required conditions for test-mode execution."""
    if ALEMBIC_TEST_DATABASE_KIND not in {"integration", "migration"}:
        raise InvalidAlembicTestDatabaseKind

    if not ALEMBIC_TEST_DATABASE_URL:
        raise MissingAlembicTestDatabaseUrlError

    # Build the approved URL first. Failure here indicates invalid trusted
    # configuration, not a mismatch in the supplied URL.
    try:
        if ALEMBIC_TEST_DATABASE_KIND == "integration":
            approved_url = build_test_database_url()
        else:
            approved_url = build_migration_test_database_url()
    except DatabaseSafetyError as exc:
        raise AlembicTestDatabaseValidationError(exc) from exc

    # Parse the supplied URL separately. A rejected override or unsupported
    # connection option means the supplied URL does not match the approved URL.
    try:
        supplied_clean_url, supplied_ssl = _parse_database_url(ALEMBIC_TEST_DATABASE_URL)
    except InvalidDatabaseUrlFormat:
        raise
    except DatabaseSafetyError:
        raise AlembicTestDatabaseMismatchError(ALEMBIC_TEST_DATABASE_KIND) from None

    # Parse the internally generated approved URL using the same policy.
    try:
        approved_clean_url, approved_ssl = _parse_database_url(approved_url)
    except InvalidDatabaseUrlFormat:
        raise
    except DatabaseSafetyError as exc:
        raise AlembicTestDatabaseValidationError(exc) from exc

    try:
        supplied = make_url(supplied_clean_url)
        approved = make_url(approved_clean_url)
    except Exception:
        raise InvalidDatabaseUrlFormat from None

    # SQLAlchemy URL equality includes credentials and connection identity.
    # SSL is compared separately because sslmode was consumed by the parser.
    if supplied != approved or supplied_ssl != approved_ssl:
        raise AlembicTestDatabaseMismatchError(ALEMBIC_TEST_DATABASE_KIND)


def _validate_pg_version_before_migration(connection: Connection) -> int:
    """Validate the connected PostgreSQL server version before migrations."""
    result = connection.execute(text("SELECT version()"))
    version_string = result.scalar()

    return validate_pg_version(version_string)


def _widen_version_table(connection: Connection) -> None:
    """Ensure alembic_version.version_num can hold long revision identifiers."""
    connection.execute(
        text("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(255)")
    )


def _prepare_version_table(connection: Connection) -> None:
    """Create the version table if needed and widen its revision column."""
    connection.execute(
        text(
            "CREATE TABLE IF NOT EXISTS alembic_version ("
            "version_num VARCHAR(255) NOT NULL, "
            "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)"
            ")"
        )
    )
    _widen_version_table(connection)


# ---------------------------------------------------------------------------
# Database URL selection
# ---------------------------------------------------------------------------

if ALEMBIC_TEST_MODE:
    # Test mode uses only the explicitly supplied, validated disposable URL.
    # It does not access application runtime or migration database settings.
    _assert_valid_test_mode_setup()

    config.set_main_option(
        "sqlalchemy.url",
        ALEMBIC_TEST_DATABASE_URL.replace("%", "%%"),
    )

else:
    # Every non-test Alembic execution requires the direct migration URL.
    # There is deliberately no fallback to DATABASE_URL.
    settings = get_settings()
    migration_url = settings.migration_database_url_async

    config.set_main_option(
        "sqlalchemy.url",
        migration_url.replace("%", "%%"),
    )


# Target metadata for Alembic autogenerate.
target_metadata = SQLModel.metadata


# ---------------------------------------------------------------------------
# Migration execution
# ---------------------------------------------------------------------------


def run_migrations_offline() -> None:
    """Run migrations in offline mode."""
    if ALEMBIC_TEST_MODE:
        raise AlembicOfflineTestModeError

    url = config.get_main_option("sqlalchemy.url")

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Run migrations using the supplied database connection."""
    # Do not pass config to context.configure here. The module-level Alembic
    # config already supplies the script location and revision environment.
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations using an async SQLAlchemy engine.

    In test mode, validates PostgreSQL server version before executing
    migrations. The engine is always disposed in a finally block.
    """
    raw_url = config.get_main_option("sqlalchemy.url")
    clean_url, ssl_arg = _parse_database_url_for_asyncpg(raw_url)

    connect_kwargs = {}
    if ssl_arg is not None:
        connect_kwargs["ssl"] = ssl_arg

    config_section = config.get_section(config.config_ini_section, {})
    config_section["sqlalchemy.url"] = clean_url

    connectable = async_engine_from_config(
        config_section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_kwargs,
    )

    try:
        async with connectable.connect() as connection:
            try:
                if ALEMBIC_TEST_MODE:
                    await connection.run_sync(_validate_pg_version_before_migration)

                # Prepare the version table before Alembic reads or writes
                # the revision, avoiding the default VARCHAR(32) limitation.
                await connection.run_sync(_prepare_version_table)
                await connection.commit()

                await connection.run_sync(do_run_migrations)
                await connection.commit()

            except Exception:
                await connection.rollback()
                raise
    finally:
        await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in online mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
