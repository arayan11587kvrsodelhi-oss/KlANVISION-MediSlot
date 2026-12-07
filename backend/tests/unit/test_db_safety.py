"""Unit tests for database safety configuration.

Adversarial security review coverage:
- Disposable confirmation required in BOTH local and remote modes
- Exact-host allowlist (NEON_TEST_ALLOWED_HOSTS) rejects production endpoints
- Credential leakage prevention
- TLS enforcement via sslmode validation
- No fallback to DATABASE_URL or .env
"""

import os
from unittest.mock import patch

import pytest
from sqlalchemy.engine import make_url

from app.core.safety import _get_local_test_port, _get_neon_test_allowed_hosts, _parse_database_url
from tests.db_safety import (
    _ALLOWED_PG_DBS,
    _EXPECTED_PG_MAJOR_VERSION,
    _PG_DRIVER,
    _PG_HOST,
    _PG_PORT,
    MIGRATION_TEST_DATABASE_NAME,
    DatabaseSafetyError,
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

# Independent expected values: avoid deriving test expectations from the
# implementation constants being tested.
EXPECTED_TEST_DB_PORT = 5434
EXPECTED_POSTGRES_MAJOR_VERSION = 18

# Common remote-mode helper environment variables for passing tests.
_REMOTE_OK = {
    "TEST_DATABASE_MODE": "remote",
    "PGTEST_DISPOSABLE_CONFIRM": "YES",
    "NEON_TEST_ALLOWED_HOSTS": "ep-test.neon.tech,ep-staging.neon.tech",
}


def _remote_neon_url(
    host: str = "ep-test.neon.tech",
    db: str = "medislot_integration_test",
    password: str = "testpass",
    sslmode: str = "require",
) -> str:
    """Build a valid-looking Neon URL for testing."""
    return f"postgresql+asyncpg://postgres:{password}@{host}/{db}?sslmode={sslmode}"


# ---- validate_db_name ----


class TestValidateDbName:
    def test_allowed_database_name(self):
        assert validate_db_name("medislot_integration_test") == "medislot_integration_test"

    def test_allowed_database_name_with_whitespace(self):
        assert validate_db_name("  medislot_integration_test  ") == "medislot_integration_test"

    @pytest.mark.parametrize(
        "database_name",
        ["medislot_test", MIGRATION_TEST_DATABASE_NAME],
    )
    def test_disallowed_database_name_raises_error(self, database_name):
        with pytest.raises(DatabaseSafetyError, match="not approved"):
            validate_db_name(database_name)

    def test_production_database_name_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="not approved"):
            validate_db_name("medislot_production")

    def test_neon_database_name_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="not approved"):
            validate_db_name("my-db.neon.tech")

    def test_empty_database_name_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="not approved"):
            validate_db_name("")

    def test_allowlist_contains_expected_database(self):
        assert len(_ALLOWED_PG_DBS) == 1 and "medislot_integration_test" in _ALLOWED_PG_DBS


# ---- validate_host_port ----


class TestValidateHostPort:
    def test_correct_host_and_port_local(self):
        host, port = validate_host_port("localhost", EXPECTED_TEST_DB_PORT)
        assert host == "localhost"
        assert port == EXPECTED_TEST_DB_PORT

    def test_wrong_host_raises_error_local(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "local"},
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="require host 'localhost'",
            ),
        ):
            validate_host_port("127.0.0.1", EXPECTED_TEST_DB_PORT)

    def test_remote_host_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "local"},
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="Remote or non-localhost",
            ),
        ):
            validate_host_port("db.neon.tech", EXPECTED_TEST_DB_PORT)

    def test_wrong_port_5432_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "local"},
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="Port 5432 is reserved",
            ),
        ):
            validate_host_port("localhost", 5432)

    def test_wrong_port_5434_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "local"},
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="require port 5433",
            ),
        ):
            validate_host_port("localhost", 5434)

    def test_explicit_additional_local_port_is_allowed(self):
        with patch.dict(
            os.environ,
            {"TEST_DATABASE_MODE": "local", "PGTEST_LOCAL_PORT": "5434"},
            clear=True,
        ):
            assert _get_local_test_port() == 5434
            assert validate_host_port("localhost", 5434) == ("localhost", 5434)

    def test_non_local_host_is_rejected_with_additional_local_port(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "local", "PGTEST_LOCAL_PORT": "5434"},
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="Remote or non-localhost"),
        ):
            validate_host_port("db.neon.tech", 5434)

    def test_unapproved_local_port_override_is_rejected(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "local", "PGTEST_LOCAL_PORT": "5436"},
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="require port 5433"),
        ):
            validate_host_port("localhost", 5436)

    def test_correct_host_and_port_remote(self):
        # Remote mode allows different host/port values from the Neon URL.
        host, port = validate_host_port("localhost", EXPECTED_TEST_DB_PORT)
        assert host == "localhost"
        assert port == EXPECTED_TEST_DB_PORT

    def test_empty_host_raises_error_remote(self):
        with (
            patch.dict(
                os.environ,
                {"TEST_DATABASE_MODE": "remote"},
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="require host and port",
            ),
        ):
            validate_host_port("", EXPECTED_TEST_DB_PORT)


# ---- validate_driver ----


class TestValidateDriver:
    def test_correct_driver(self):
        assert validate_driver("postgresql+asyncpg") == "postgresql+asyncpg"

    def test_psycopg2_driver_raises_error(self):
        with pytest.raises(
            DatabaseSafetyError,
            match="Synchronous drivers.*not permitted",
        ):
            validate_driver("postgresql+psycopg2")

    def test_psycopg_driver_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="not permitted"):
            validate_driver("postgresql+psycopg")

    def test_sqlite_driver_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="not permitted"):
            validate_driver("sqlite+aiosqlite")

    def test_empty_driver_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="not permitted"):
            validate_driver("")


# ---- validate_password ----


class TestValidatePassword:
    def test_valid_password(self):
        assert validate_password("test_password_123") == "test_password_123"

    def test_password_with_special_characters(self):
        password = "p@ss#w$rd!%^&*()"
        assert validate_password(password) == password

    def test_empty_password_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="require PGTEST_PASS"):
            validate_password("")

    def test_none_password_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="require PGTEST_PASS"):
            validate_password(None)


# ---- validate_pg_version ----


class TestValidatePgVersion:
    def test_postgresql_18_accepted(self):
        version = "PostgreSQL 18.0 on x86_64-pc-linux-gnu"
        assert validate_pg_version(version) == EXPECTED_POSTGRES_MAJOR_VERSION

    def test_postgresql_18_1_accepted(self):
        version = "PostgreSQL 18.1 on x86_64-pc-linux-gnu"
        assert validate_pg_version(version) == EXPECTED_POSTGRES_MAJOR_VERSION

    def test_postgresql_17_rejected(self):
        with pytest.raises(
            DatabaseSafetyError,
            match="Expected PostgreSQL 18, got version 17",
        ):
            validate_pg_version("PostgreSQL 17.4 on x86_64-pc-linux-gnu")

    def test_postgresql_16_rejected(self):
        with pytest.raises(
            DatabaseSafetyError,
            match="Expected PostgreSQL 18, got version 16",
        ):
            validate_pg_version("PostgreSQL 16.8 on x86_64-pc-linux-gnu")

    def test_postgresql_15_rejected(self):
        with pytest.raises(
            DatabaseSafetyError,
            match="Expected PostgreSQL 18, got version 15",
        ):
            validate_pg_version("PostgreSQL 15.5 on x86_64-pc-linux-gnu")

    def test_invalid_version_string_raises_error(self):
        with pytest.raises(
            DatabaseSafetyError,
            match="Could not parse PostgreSQL major version",
        ):
            validate_pg_version("MySQL 8.0")

    def test_empty_version_string_raises_error(self):
        with pytest.raises(
            DatabaseSafetyError,
            match="PostgreSQL version string is empty",
        ):
            validate_pg_version("")

    def test_version_string_without_postgresql_raises_error(self):
        with pytest.raises(DatabaseSafetyError, match="Could not parse"):
            validate_pg_version("17.4 on x86_64-pc-linux-gnu")


# ---- validate_disposable_confirmation ----


class TestValidateDisposableConfirmation:
    def test_valid_confirmation(self):
        with patch.dict(os.environ, {"PGTEST_DISPOSABLE_CONFIRM": "YES"}):
            validate_disposable_confirmation()

    def test_missing_confirmation_raises_error(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            pytest.raises(
                DatabaseSafetyError,
                match="explicit disposable database confirmation",
            ),
        ):
            validate_disposable_confirmation()

    def test_invalid_confirmation_raises_error(self):
        with (
            patch.dict(os.environ, {"PGTEST_DISPOSABLE_CONFIRM": "NO"}),
            pytest.raises(
                DatabaseSafetyError,
                match="explicit disposable database confirmation",
            ),
        ):
            validate_disposable_confirmation()

    def test_empty_confirmation_raises_error(self):
        with (
            patch.dict(os.environ, {"PGTEST_DISPOSABLE_CONFIRM": ""}),
            pytest.raises(
                DatabaseSafetyError,
                match="explicit disposable database confirmation",
            ),
        ):
            validate_disposable_confirmation()


# ---- build_test_database_url — local mode ----


class TestBuildTestDatabaseUrlLocal:
    def test_builds_correct_url_with_valid_env(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": "medislot_integration_test",
                "PGTEST_PASS": "testpass",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            url = build_test_database_url()
            assert "postgresql+asyncpg://" in url
            assert "localhost:5433" in url
            assert "medislot_integration_test" in url
            assert "postgres:" in url

    def test_missing_pgdatabase_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PGTEST_PASS": "testpass",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="require PGDATABASE"),
        ):
            build_test_database_url()

    def test_missing_pgtest_pass_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PGDATABASE": "medislot_integration_test",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="require PGTEST_PASS"),
        ):
            build_test_database_url()

    def test_missing_disposable_confirmation_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PGDATABASE": "medislot_integration_test",
                    "PGTEST_PASS": "testpass",
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="explicit disposable database confirmation",
            ),
        ):
            build_test_database_url()

    def test_invalid_disposable_confirmation_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PGDATABASE": "medislot_integration_test",
                    "PGTEST_PASS": "testpass",
                    "PGTEST_DISPOSABLE_CONFIRM": "NO",
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="explicit disposable database confirmation",
            ),
        ):
            build_test_database_url()

    @pytest.mark.parametrize(
        "database_name",
        ["medislot_test", MIGRATION_TEST_DATABASE_NAME],
    )
    def test_disallowed_database_raises_error(self, database_name):
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "local",
                    "PGDATABASE": database_name,
                    "PGTEST_PASS": "testpass",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="not approved"),
        ):
            build_test_database_url()

    def test_integration_url_getter_rejects_migration_database(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "local",
                    "PGDATABASE": MIGRATION_TEST_DATABASE_NAME,
                    "PGTEST_PASS": "testpass",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="not approved"),
        ):
            get_test_database_url()

    def test_url_uses_sqlalchemy_url_create(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": "medislot_integration_test",
                "PGTEST_PASS": "p@ss:w0rd",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            url = build_test_database_url()
            assert "postgresql+asyncpg://" in url
            assert "localhost:5433" in url
            assert "medislot_integration_test" in url
            assert "postgres:p%40ss%3Aw0rd@" in url

    def test_password_preserved_with_reserved_chars(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": "medislot_integration_test",
                "PGTEST_PASS": "p@ss:w0rd!%^&*()",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            url_str = build_test_database_url()
            parsed = make_url(url_str)
            assert parsed.password == "p@ss:w0rd!%^&*()"

    def test_whitespace_only_password_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    "PGDATABASE": "medislot_integration_test",
                    "PGTEST_PASS": "   ",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="whitespace-only",
            ),
        ):
            build_test_database_url()


# ---- build_migration_test_database_url ----


class TestBuildMigrationTestDatabaseUrl:
    def test_builds_url_for_dedicated_local_database_only(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": MIGRATION_TEST_DATABASE_NAME,
                "PGTEST_PASS": "testpass",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            parsed = make_url(build_migration_test_database_url())
            assert parsed.drivername == "postgresql+asyncpg"
            assert parsed.host == "localhost"
            assert parsed.port == _PG_PORT
            assert parsed.database == MIGRATION_TEST_DATABASE_NAME

    def test_builds_url_with_an_explicit_additional_local_port(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": MIGRATION_TEST_DATABASE_NAME,
                "PGTEST_PASS": "testpass",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
                "PGTEST_LOCAL_PORT": "5434",
            },
            clear=True,
        ):
            parsed = make_url(build_migration_test_database_url())
            assert parsed.host == "localhost"
            assert parsed.port == 5434
            assert parsed.database == MIGRATION_TEST_DATABASE_NAME

    @pytest.mark.parametrize(
        "database_name",
        ["medislot_integration_test", "medislot_test"],
    )
    def test_rejects_other_disposable_database_names(self, database_name):
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "local",
                    "PGDATABASE": database_name,
                    "PGTEST_PASS": "testpass",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError, match="exactly"),
        ):
            build_migration_test_database_url()

    @pytest.mark.parametrize(
        ("environment", "message"),
        [
            (
                {
                    "TEST_DATABASE_MODE": "local",
                    "PGDATABASE": MIGRATION_TEST_DATABASE_NAME,
                    "PGTEST_PASS": "testpass",
                },
                "explicit disposable database confirmation",
            ),
            (
                {
                    "TEST_DATABASE_MODE": "local",
                    "PGDATABASE": MIGRATION_TEST_DATABASE_NAME,
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                "require PGTEST_PASS",
            ),
        ],
    )
    def test_requires_existing_password_and_disposable_safeguards(self, environment, message):
        with (
            patch.dict(os.environ, environment, clear=True),
            pytest.raises(DatabaseSafetyError, match=message),
        ):
            build_migration_test_database_url()

    def test_remote_mode_is_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGDATABASE": MIGRATION_TEST_DATABASE_NAME,
                    "PGTEST_PASS": "testpass",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="local test database mode",
            ),
        ):
            build_migration_test_database_url()

    def test_getter_uses_the_dedicated_builder(self, monkeypatch):
        expected = "validated-migration-url"
        monkeypatch.setattr(
            "app.core.safety.build_migration_test_database_url",
            lambda: expected,
        )
        assert get_migration_test_database_url() == expected


# ---- build_test_database_url — remote mode (Neon) ----


class TestBuildTestDatabaseUrlRemote:
    def test_builds_correct_url_with_neon_env(self):
        with patch.dict(
            os.environ,
            {
                **_REMOTE_OK,
                "NEON_TEST_DATABASE_URL": _remote_neon_url(),
            },
        ):
            url = build_test_database_url()
            assert "postgresql+asyncpg://" in url
            assert "neon.tech" in url
            assert "localhost:5433" not in url
            assert "testpass" in url

    def test_safe_url_hides_password(self):
        """get_safe_test_database_url() must hide password for logging."""
        with patch.dict(
            os.environ,
            {
                **_REMOTE_OK,
                "NEON_TEST_DATABASE_URL": _remote_neon_url(),
            },
        ):
            safe_url = get_safe_test_database_url()
            assert "postgresql+asyncpg://" in safe_url
            assert "neon.tech" in safe_url
            assert "localhost:5433" not in safe_url
            assert "testpass" not in safe_url.lower()
            assert "postgres@" in safe_url

    def test_missing_neon_url_raises_error(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                    "NEON_TEST_ALLOWED_HOSTS": "ep-test.neon.tech",
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="NEON_TEST_DATABASE_URL",
            ),
        ):
            build_test_database_url()

    def test_neon_url_targets_correct_database(self):
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(db="wrong_db"),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="must target an approved test database",
            ),
        ):
            build_test_database_url()

    def test_neon_url_requires_asyncpg_driver(self):
        invalid_url = _remote_neon_url(
            password="x",
            sslmode="disable",
        ).replace("postgresql+asyncpg", "postgresql+psycopg2")

        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": invalid_url,
                },
            ),
            pytest.raises(DatabaseSafetyError, match="must use driver"),
        ):
            build_test_database_url()

    def test_missing_confirmation_rejected_in_remote_mode(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "NEON_TEST_ALLOWED_HOSTS": (_REMOTE_OK["NEON_TEST_ALLOWED_HOSTS"]),
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(),
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="explicit disposable database confirmation",
            ),
        ):
            build_test_database_url()

    def test_missing_neon_test_allowed_hosts_rejected(self):
        """Without NEON_TEST_ALLOWED_HOSTS, remote mode fails immediately."""
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(),
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="NEON_TEST_ALLOWED_HOSTS",
            ),
        ):
            build_test_database_url()

    def test_unapproved_host_rejected(self):
        """Host not in the allowlist must be rejected by exact match."""
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(host="evil-neon.tech.evil.com"),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="not in the approved|not in.*allowlist",
            ),
        ):
            build_test_database_url()

    def test_missing_sslmode_rejected(self):
        url_no_ssl = _remote_neon_url().split("?")[0]
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": url_no_ssl,
                },
            ),
            pytest.raises(DatabaseSafetyError, match="sslmode"),
        ):
            build_test_database_url()

    def test_insecure_sslmode_disabled_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(sslmode="disable"),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="sslmode='disable'",
            ),
        ):
            build_test_database_url()

    def test_sslmode_subscribed_rejected(self):
        """'subscribed' is insecure and provides no transport security."""
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(sslmode="subscribed"),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="sslmode='subscribed'",
            ),
        ):
            build_test_database_url()

    def test_sslmode_require_is_accepted(self):
        with patch.dict(
            os.environ,
            {
                **_REMOTE_OK,
                "NEON_TEST_DATABASE_URL": _remote_neon_url(sslmode="require"),
            },
        ):
            url = build_test_database_url()
            assert "neon.tech" in url

    @pytest.mark.parametrize("sslmode", ["verify-ca", "verify-full"])
    def test_unimplemented_verification_ssl_modes_are_rejected(self, sslmode):
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(sslmode=sslmode),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="Only sslmode=require",
            ),
        ):
            build_test_database_url()

    @pytest.mark.parametrize(
        ("parameter", "value", "expected_message"),
        [
            ("host", "other.example.invalid", "routing query parameter"),
            ("port", "5432", "routing query parameter"),
            ("hostaddr", "192.0.2.10", "routing query parameter"),
            ("user", "other_user", "routing query parameter"),
            ("username", "other_user", "routing query parameter"),
            ("password", "other_password", "routing query parameter"),
            (
                "database",
                "medislot_production",
                "routing query parameter",
            ),
            ("dbname", "medislot_production", "routing query parameter"),
            ("service", "other_service", "routing query parameter"),
            ("ssl", "false", "routing query parameter"),
            (
                "prepared_statement_cache_size",
                "64",
                "unsupported connection query parameters",
            ),
        ],
    )
    def test_remote_url_rejects_unallowlisted_query_parameters(
        self, parameter, value, expected_message
    ):
        remote_url = f"{_remote_neon_url()}&{parameter}={value}"
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": remote_url,
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match=expected_message,
            ),
        ):
            build_test_database_url()

    def test_remote_url_allows_only_supported_nonrouting_query_parameters(
        self,
    ):
        remote_url = f"{_remote_neon_url()}&channel_binding=require"
        with patch.dict(
            os.environ,
            {
                **_REMOTE_OK,
                "NEON_TEST_DATABASE_URL": remote_url,
            },
            clear=True,
        ):
            parsed = make_url(build_test_database_url())
            assert parsed.query == {"sslmode": "require"}

    def test_remote_url_rejects_duplicate_query_parameters(self):
        remote_url = f"{_remote_neon_url()}&sslmode=require"
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": remote_url,
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="must not repeat",
            ),
        ):
            build_test_database_url()

    @pytest.mark.parametrize(
        ("sslmode", "expected_ssl"),
        [("require", True), ("disable", False)],
    )
    def test_asyncpg_ssl_modes_map_to_explicit_connection_arguments(self, sslmode, expected_ssl):
        if sslmode == "require":
            url = _remote_neon_url(sslmode=sslmode)
        else:
            url = (
                "postgresql+asyncpg://postgres:testpass@localhost:5433/"
                "medislot_integration_test?sslmode=disable"
            )

        clean_url, ssl_arg = _parse_database_url(url)
        assert ssl_arg is expected_ssl
        assert "sslmode" not in make_url(clean_url).query

    @pytest.mark.parametrize(
        "sslmode",
        ["verify-ca", "verify-full", "prefer", "allow", "unknown"],
    )
    def test_asyncpg_parser_rejects_unsupported_ssl_modes(self, sslmode):
        with pytest.raises(
            DatabaseSafetyError,
            match="Unsupported asyncpg sslmode",
        ):
            _parse_database_url(_remote_neon_url(sslmode=sslmode))

    @pytest.mark.parametrize(
        "parameter",
        [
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
        ],
    )
    def test_asyncpg_parser_rejects_routing_query_parameters(self, parameter):
        with pytest.raises(
            DatabaseSafetyError,
            match="routing query parameter",
        ):
            _parse_database_url(f"{_remote_neon_url()}&{parameter}=attacker")

    @pytest.mark.parametrize(
        "url",
        [
            _remote_neon_url() + "&host=a.example&host=b.example",
            _remote_neon_url() + "&sslmode=disable",
        ],
    )
    def test_asyncpg_parser_rejects_repeated_query_parameters(self, url):
        with pytest.raises(DatabaseSafetyError, match="must not repeat"):
            _parse_database_url(url)

    @pytest.mark.parametrize(
        "parameter",
        [
            "prepared_statement_cache_size",
            "options",
            "application_name",
        ],
    )
    def test_asyncpg_parser_rejects_unapproved_non_routing_options(self, parameter):
        # Unknown non-routing options are refused; there is no bypass flag.
        with pytest.raises(
            DatabaseSafetyError,
            match="unsupported connection query parameters",
        ):
            _parse_database_url(f"{_remote_neon_url()}&{parameter}=64")

    @pytest.mark.parametrize(
        "channel_binding",
        ["disable", "prefer", "require"],
    )
    def test_asyncpg_parser_accepts_approved_compatibility_option(self, channel_binding):
        clean_url, ssl_arg = _parse_database_url(
            f"{_remote_neon_url()}&channel_binding={channel_binding}"
        )
        assert ssl_arg is True
        assert "channel_binding" not in make_url(clean_url).query

    def test_wrong_database_name_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(db="wrong_db"),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="must target an approved test database",
            ),
        ):
            build_test_database_url()

    def test_malformed_url_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": "not-a-valid-url",
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="Invalid NEON_TEST_DATABASE_URL format",
            ),
        ):
            build_test_database_url()

    def test_empty_host_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": (
                        "postgresql+asyncpg://postgres:testpass@/"
                        "medislot_integration_test?sslmode=require"
                    ),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="missing host component",
            ),
        ):
            build_test_database_url()

    def test_port_embedded_in_host_rejected(self):
        """A non-default port in the URL must be rejected."""
        url = _remote_neon_url().replace(
            "@ep-test.neon.tech/",
            "@ep-test.neon.tech:5432/",
        )
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": url,
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="custom port|port number",
            ),
        ):
            build_test_database_url()

    def test_at_symbol_in_host_rejected(self):
        """An '@' in the host portion indicates a malformed URL."""
        malformed_url = (
            "postgresql+asyncpg://postgres:testpass@"
            "ep-test.neon.tech@nefarious.com/"
            "medislot_integration_test?sslmode=require"
        )
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": malformed_url,
                },
            ),
            pytest.raises(DatabaseSafetyError, match="@"),
        ):
            build_test_database_url()

    def test_custom_hostname_not_in_allowlist_rejected(self):
        """Any hostname not listed in NEON_TEST_ALLOWED_HOSTS is rejected."""
        with (
            patch.dict(
                os.environ,
                {
                    **_REMOTE_OK,
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(host="some-random-host.example.com"),
                },
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="not in the approved",
            ),
        ):
            build_test_database_url()


# ---- Adversarial: production endpoint rejection ----


class TestProductionEndpointRejection:
    """Prove arbitrary production Neon endpoints are rejected unless allowed."""

    PRODUCTION_PROBES = [
        (
            "ep-production-main.neon.tech",
            "production cluster with 'production' keyword",
        ),
        (
            "cluster-prod-primary.neon.tech",
            "production cluster starting with 'cluster-'",
        ),
        (
            "ep-main-001.neon.tech",
            "realistic production ID-style endpoint",
        ),
        (
            "cluster-prod-x.neon.tech",
            "compact production cluster hostname",
        ),
        (
            "prod-cluster.x.neon.tech",
            "hostname starting with prod- prefix",
        ),
    ]

    TEST_HOSTS = ["ep-test.neon.tech", "cluster-dev.neon.tech"]

    @pytest.mark.parametrize("host,description", PRODUCTION_PROBES)
    def test_production_probes_rejected_by_allowlist(self, host, description):
        """Any host not in the allowlist is rejected, including production."""
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                    "NEON_TEST_ALLOWED_HOSTS": ",".join(self.TEST_HOSTS),
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(host=host),
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="not in the approved",
            ),
        ):
            build_test_database_url()

    def test_allowlist_exact_match_only(self):
        """Only exact matches in NEON_TEST_ALLOWED_HOSTS are accepted."""
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                    "NEON_TEST_ALLOWED_HOSTS": "ep-staging.neon.tech",
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(host="ep-staging-forked.neon.tech"),
                },
                clear=True,
            ),
            pytest.raises(
                DatabaseSafetyError,
                match="not in the approved",
            ),
        ):
            build_test_database_url()

    def test_case_insensitive_allowlist(self):
        """Hostname comparison should be case-insensitive."""
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "remote",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
                "NEON_TEST_ALLOWED_HOSTS": "ep-Test.Neon.Tech",
                "NEON_TEST_DATABASE_URL": _remote_neon_url(host="ep-test.neon.tech"),
            },
            clear=True,
        ):
            url = build_test_database_url()
            assert "neon.tech" in url


# ---- Credential leakage ----


class TestCredentialLeakage:
    def test_error_message_no_password_leak(self):
        """Error messages must never contain the actual password value."""
        secret = "supersecret123"
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                    "NEON_TEST_ALLOWED_HOSTS": "ep-test.neon.tech",
                    "NEON_TEST_DATABASE_URL": _remote_neon_url(
                        password=secret,
                        db="wrong_db",
                    ),
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError) as exc_info,
        ):
            build_test_database_url()

        assert secret not in str(exc_info.value)

    def test_error_message_no_connection_string_leak(self):
        """Full connection strings must not appear in error messages."""
        connection_url = (
            "postgresql+asyncpg://postgres:secret@ep-test.neon.tech/wrong_db?sslmode=require"
        )
        with (
            patch.dict(
                os.environ,
                {
                    "TEST_DATABASE_MODE": "remote",
                    "PGTEST_DISPOSABLE_CONFIRM": "YES",
                    "NEON_TEST_ALLOWED_HOSTS": "ep-test.neon.tech",
                    "NEON_TEST_DATABASE_URL": connection_url,
                },
                clear=True,
            ),
            pytest.raises(DatabaseSafetyError) as exc_info,
        ):
            build_test_database_url()

        error_message = str(exc_info.value)
        assert "postgresql+asyncpg://postgres:secret@" not in error_message
        assert "secret" not in error_message.lower()

    def test_returned_remote_url_has_no_password(self):
        """get_safe_test_database_url() must hide the password."""
        with patch.dict(
            os.environ,
            {
                **_REMOTE_OK,
                "NEON_TEST_DATABASE_URL": _remote_neon_url(password="hunter2"),
            },
            clear=True,
        ):
            url = get_safe_test_database_url()
            assert "hunter2" not in url
            assert "postgresql+asyncpg://" in url
            assert "ep-test.neon.tech" in url


# ---- Caching / env-read behaviour ----


class TestNoCaching:
    def test_validates_every_call_no_caching(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": "medislot_integration_test",
                "PGTEST_PASS": "testpass",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            url1 = get_test_database_url()
            url2 = get_test_database_url()
            assert url1 == url2
            assert url1 is not url2

    def test_revalidates_on_env_change(self):
        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": "medislot_integration_test",
                "PGTEST_PASS": "testpass1",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            url1 = get_test_database_url()

        with patch.dict(
            os.environ,
            {
                "TEST_DATABASE_MODE": "local",
                "PGDATABASE": "medislot_integration_test",
                "PGTEST_PASS": "testpass2",
                "PGTEST_DISPOSABLE_CONFIRM": "YES",
            },
            clear=True,
        ):
            url2 = get_test_database_url()
            assert url1 is not url2
            assert url1 == (
                "postgresql+asyncpg://postgres:testpass1@localhost:5433/medislot_integration_test"
            )
            assert url2 == (
                "postgresql+asyncpg://postgres:testpass2@localhost:5433/medislot_integration_test"
            )


# ---- Module constants ----


class TestConstants:
    def test_allowed_pg_dbs_is_frozenset(self):
        assert isinstance(_ALLOWED_PG_DBS, frozenset)

    def test_pg_host_is_localhost(self):
        assert _PG_HOST == "localhost"

    def test_pg_port_is_5433(self):
        assert _PG_PORT == 5433  # Default port in constants

    def test_pg_driver_is_asyncpg(self):
        assert _PG_DRIVER == "postgresql+asyncpg"

    def test_expected_pg_major_version_is_18(self):
        assert _EXPECTED_PG_MAJOR_VERSION == EXPECTED_POSTGRES_MAJOR_VERSION

    def test_neon_test_allowed_hosts_type(self):
        with patch.dict(os.environ, {}, clear=True):
            result = _get_neon_test_allowed_hosts()
            assert isinstance(result, frozenset)
            assert len(result) == 0
