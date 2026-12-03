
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

import os
import urllib.parse
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlmodel import SQLModel

from app.core.config import get_settings


def _parse_database_url_for_asyncpg(url: str) -> tuple[str, bool | None]:
    """Parse database URL and convert sslmode to asyncpg-compatible SSL settings.

    asyncpg does not accept 'sslmode' as a connection parameter — it uses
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


class InvalidAlembicTestDatabaseKind(RuntimeError):
    """Raised when test mode does not select a supported database kind."""

    def __init__(self) -> None:
        super().__init__("Invalid ALEMBIC_TEST_DATABASE_KIND.")


if _ALEMBIC_TEST_MODE_RAW is None or _ALEMBIC_TEST_MODE_RAW == "":
    if _ALEMBIC_TEST_DATABASE_URL_RAW or _ALEMBIC_TEST_DATABASE_KIND_RAW:
        raise RuntimeError(
            "ALEMBIC test database settings are present but ALEMBIC_TEST_MODE "
            "is not '1'. "
            "Set ALEMBIC_TEST_MODE=1 to enable test mode, or remove "
            "the ALEMBIC_TEST_DATABASE_* settings for non-test execution."
        )

    ALEMBIC_TEST_MODE = False
    ALEMBIC_TEST_DATABASE_URL = ""
    ALEMBIC_TEST_DATABASE_KIND = ""

elif _ALEMBIC_TEST_MODE_RAW != "1":
    raise RuntimeError(
        f"ALEMBIC_TEST_MODE has invalid value: '{_ALEMBIC_TEST_MODE_RAW}'. "
        "Must be '1' for test mode, or unset/empty for non-test mode."
    )

else:
    ALEMBIC_TEST_MODE = True
    ALEMBIC_TEST_DATABASE_URL = _ALEMBIC_TEST_DATABASE_URL_RAW or ""
    ALEMBIC_TEST_DATABASE_KIND = _ALEMBIC_TEST_DATABASE_KIND_RAW or ""


def _assert_valid_test_mode_setup() -> None:
    """Validate all required conditions for test-mode execution."""
    from app.core.safety import (
        DatabaseSafetyError,
        InvalidDatabaseUrlFormat,
        build_migration_test_database_url,
        build_test_database_url,
    )
    from sqlalchemy.engine import make_url

    if ALEMBIC_TEST_DATABASE_KIND not in {"integration", "migration"}:
        raise InvalidAlembicTestDatabaseKind

    if not ALEMBIC_TEST_DATABASE_URL:
        raise RuntimeError(
            "ALEMBIC_TEST_MODE=1 but ALEMBIC_TEST_DATABASE_URL is not set. "
            "Set the test mode, database kind, and approved disposable URL."
        )

    try:
        if ALEMBIC_TEST_DATABASE_KIND == "integration":
            approved_url = build_test_database_url()
        else:
            approved_url = build_migration_test_database_url()
    except DatabaseSafetyError as exc:
        raise RuntimeError(
            f"Test database validation failed: {exc}"
        ) from exc

    # Compare the complete URL so credentials and connection overrides match.
    try:
        supplied = make_url(ALEMBIC_TEST_DATABASE_URL)
        approved = make_url(approved_url)
    except Exception:
        raise InvalidDatabaseUrlFormat from None

    # URL equality includes credentials and query parameters, which asyncpg
    # applies after the authority fields and can otherwise use to override host.
    if supplied != approved:
        raise RuntimeError(
            "ALEMBIC_TEST_DATABASE_URL does not match the approved database "
            f"for kind '{ALEMBIC_TEST_DATABASE_KIND}'."
        )


def _validate_pg_version_before_migration(connection: Connection) -> int:
    """Validate the connected PostgreSQL server version before migrations."""
    from app.core.safety import validate_pg_version

    result = connection.execute(text("SELECT version()"))
    version_string = result.scalar()

    return validate_pg_version(version_string)


def _widen_version_table(connection: Connection) -> None:
    """Ensure ``alembic_version.version_num`` can hold the longest revision id.

    Alembic creates the bookkeeping table with ``version_num VARCHAR(32)`` and
    offers no option to change that width. The revision id
    ``008_doctor_credentials_verification`` is 37 characters, so without this the
    upgrade reaches 007 and then fails with "value too long for type character
    varying(32)", leaving a half-migrated database.

    Widening is safe and idempotent: an existing, already-wide column is left
    untouched, and a table that does not exist yet is created by Alembic itself
    afterwards at the default width, so it is widened again on the next run.
    """
    connection.execute(
        text(
            "ALTER TABLE alembic_version "
            "ALTER COLUMN version_num TYPE VARCHAR(255)"
        )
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
        raise RuntimeError(
            "Offline migration mode is not supported in test mode. "
            "Use online mode with a live disposable test database."
        )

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
    # Keep target_metadata for autogenerate support, but do NOT pass ``config``.
    # Passing it replaces ``context.opts`` with the plain Config's defaults, which
    # drops ``script_location`` and makes the script directory resolve to the CWD.
    # Revisions then fail to import their ``down_revision`` (silently starting the
    # chain at 008) or fail to import at all. env.py is also run with
    # ``alembic -c <file>``, which only overrides the script location via this
    # module's import-time ``config``, so that is the correct source.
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
    # Get the SQLAlchemy URL and parse it for asyncpg compatibility
    raw_url = config.get_main_option("sqlalchemy.url")
    clean_url, ssl_arg = _parse_database_url_for_asyncpg(raw_url)

    # Build connect_args with ssl setting for asyncpg
    connect_kwargs = {}
    if ssl_arg is not None:
        connect_kwargs["ssl"] = ssl_arg

    # Get config section and override the URL with cleaned version
    config_section = config.get_section(config.config_ini_section, {})
    config_section["sqlalchemy.url"] = clean_url

    connectable = async_engine_from_config(
        config_section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_kwargs,
    )

    try:
        # Use explicit connection with transaction management
        async with connectable.connect() as connection:
            try:
                if ALEMBIC_TEST_MODE:
                    await connection.run_sync(
                        _validate_pg_version_before_migration
                    )

                # Widen alembic_version.version_num before Alembic reads or writes
                # it, otherwise revision 008 (37 chars) overflows VARCHAR(32).
                await connection.run_sync(_prepare_version_table)
                await connection.commit()

                await connection.run_sync(do_run_migrations)
                # Commit the transaction explicitly
                await connection.commit()
            except Exception:
                await connection.rollback()
                raise
    finally:
        await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in online mode."""
    import asyncio

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
