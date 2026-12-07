"""Behavioral tests for the actual Alembic environment configuration.

The real alembic/env.py is executed with a mocked Alembic context.
No database connections or migrations are performed.
"""

import os
import runpy
import subprocess
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import make_url

import alembic
from app.core.safety import (
    MIGRATION_TEST_DATABASE_NAME,
    DatabaseSafetyError,
    _parse_database_url,
    get_migration_test_database_url,
)
from tests.integration import test_live_migration as live_migration

ENV_FILE = "alembic/env.py"

RUNTIME_URL = "postgresql+asyncpg://runtime_user:runtime_pass@pooler.example:5432/runtime_db"
MIGRATION_URL = (
    "postgresql+asyncpg://migration_user:migration_pass@direct.example:5432/migration_db"
)
TEST_URL = "postgresql+asyncpg://postgres:testpass@localhost:5433/medislot_integration_test"
MIGRATION_TEST_URL = "postgresql+asyncpg://postgres:testpass@localhost:5433/medislot_migration_test"
REMOTE_TEST_URL = (
    "postgresql+asyncpg://postgres:testpass@ep-test.neon.tech/"
    "medislot_integration_test?sslmode=require"
)


def _clear_database_environment(monkeypatch):
    """Remove database-related environment variables for isolation."""
    names = (
        "ALEMBIC_TEST_MODE",
        "ALEMBIC_TEST_DATABASE_KIND",
        "ALEMBIC_TEST_DATABASE_URL",
        "DATABASE_URL",
        "MIGRATION_DATABASE_URL",
        "SECRET_KEY",
        "PGDATABASE",
        "PGTEST_PASS",
        "PGTEST_DISPOSABLE_CONFIRM",
        "PGTEST_LOCAL_PORT",
        "TEST_DATABASE_MODE",
        "NEON_TEST_DATABASE_URL",
        "NEON_TEST_ALLOWED_HOSTS",
    )

    for name in names:
        monkeypatch.delenv(name, raising=False)


def _make_alembic_config():
    """Create a real Alembic Config without loading logging configuration."""
    config = Config("alembic.ini")
    config.config_file_name = None
    return config


def _install_mock_context(monkeypatch, config, *, offline=True):
    """Install a mocked context while retaining a real Alembic Config."""
    fake_context = SimpleNamespace(
        config=config,
        is_offline_mode=Mock(return_value=offline),
        configure=Mock(),
        begin_transaction=nullcontext,
        run_migrations=Mock(),
    )

    monkeypatch.setattr(alembic, "context", fake_context)

    return fake_context


def _execute_env_module(monkeypatch, config, *, offline=True):
    """Execute the actual Alembic env.py without connecting to a database."""
    fake_context = _install_mock_context(
        monkeypatch,
        config,
        offline=offline,
    )
    namespace = runpy.run_path(ENV_FILE, run_name="medislot_test_alembic_env")
    return fake_context, namespace


def _execute_env(monkeypatch, config):
    fake_context, _ = _execute_env_module(monkeypatch, config)
    return fake_context


class TestNonTestMode:
    """Non-test Alembic execution must use the direct migration URL."""

    def test_non_test_mode_uses_migration_url(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        settings = SimpleNamespace(
            database_url_async=RUNTIME_URL,
            migration_database_url_async=MIGRATION_URL,
        )
        get_settings = Mock(return_value=settings)

        monkeypatch.setattr(
            "app.core.config.get_settings",
            get_settings,
        )

        config = _make_alembic_config()
        _execute_env(monkeypatch, config)

        get_settings.assert_called_once()
        assert config.get_main_option("sqlalchemy.url") == MIGRATION_URL
        assert config.get_main_option("sqlalchemy.url") != RUNTIME_URL

    def test_missing_migration_url_fails_without_runtime_fallback(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        class SettingsWithoutMigrationURL:
            database_url_async = RUNTIME_URL

            @property
            def migration_database_url_async(self):
                raise ValueError(
                    "MIGRATION_DATABASE_URL is required. There is no fallback to DATABASE_URL."
                )

        get_settings = Mock(return_value=SettingsWithoutMigrationURL())

        monkeypatch.setattr(
            "app.core.config.get_settings",
            get_settings,
        )

        config = _make_alembic_config()

        with pytest.raises(
            ValueError,
            match="MIGRATION_DATABASE_URL is required",
        ):
            _execute_env(monkeypatch, config)

        get_settings.assert_called_once()
        assert config.get_main_option("sqlalchemy.url") is None

    def test_runtime_url_is_never_selected_for_migrations(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        settings = SimpleNamespace(
            database_url_async=RUNTIME_URL,
            migration_database_url_async=MIGRATION_URL,
        )

        monkeypatch.setattr(
            "app.core.config.get_settings",
            Mock(return_value=settings),
        )

        config = _make_alembic_config()
        _execute_env(monkeypatch, config)

        selected_url = config.get_main_option("sqlalchemy.url")

        assert selected_url == MIGRATION_URL
        assert "pooler.example" not in selected_url
        assert "direct.example" in selected_url


class TestTestMode:
    """Test mode must use only the approved disposable test URL."""

    def test_test_mode_uses_approved_test_url_without_app_settings(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "integration")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)
        monkeypatch.setenv("DATABASE_URL", "application-url-must-not-be-used")
        monkeypatch.setenv(
            "MIGRATION_DATABASE_URL",
            "migration-url-must-not-be-used",
        )

        # The safety module remains responsible for validating the URL.
        monkeypatch.setattr(
            "app.core.safety.build_test_database_url",
            Mock(return_value=TEST_URL),
        )

        # Accessing application settings in test mode is a failure.
        get_settings = Mock(
            side_effect=AssertionError("Test mode must not load application database settings.")
        )
        monkeypatch.setattr(
            "app.core.config.get_settings",
            get_settings,
        )

        config = _make_alembic_config()

        # env.py intentionally rejects offline test migrations.
        # URL selection happens before that rejection.
        with pytest.raises(
            RuntimeError,
            match="Offline migration mode is not supported",
        ):
            _execute_env(monkeypatch, config)

        assert config.get_main_option("sqlalchemy.url") == TEST_URL
        get_settings.assert_not_called()

    def test_test_mode_requires_test_database_url(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "integration")

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="ALEMBIC_TEST_DATABASE_URL is not set",
        ):
            _execute_env(monkeypatch, config)

    def test_test_mode_rejects_unapproved_test_url(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        wrong_url = "postgresql+asyncpg://postgres:wrong@localhost:5433/some_other_database"

        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "integration")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", wrong_url)

        monkeypatch.setattr(
            "app.core.safety.build_test_database_url",
            Mock(return_value=TEST_URL),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="does not match the approved database",
        ):
            _execute_env(monkeypatch, config)

    def test_test_mode_requires_explicit_database_kind(self, monkeypatch):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="Invalid ALEMBIC_TEST_DATABASE_KIND",
        ):
            _execute_env(monkeypatch, config)

    @pytest.mark.parametrize("kind", ["", "remote", "Migration", "migration-test"])
    def test_test_mode_rejects_invalid_database_kind(self, monkeypatch, kind):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", kind)
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="Invalid ALEMBIC_TEST_DATABASE_KIND",
        ):
            _execute_env(monkeypatch, config)

    def test_test_url_without_test_mode_is_rejected(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="ALEMBIC test database settings are present",
        ):
            _execute_env(monkeypatch, config)

    def test_database_kind_without_test_mode_is_rejected(self, monkeypatch):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "migration")

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="ALEMBIC test database settings are present",
        ):
            _execute_env(monkeypatch, config)

    def test_migration_kind_accepts_only_its_validated_database(self, monkeypatch):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "migration")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", MIGRATION_TEST_URL)
        monkeypatch.setattr(
            "app.core.safety.build_migration_test_database_url",
            Mock(return_value=MIGRATION_TEST_URL),
        )
        monkeypatch.setattr(
            "app.core.config.get_settings",
            Mock(side_effect=AssertionError("Application settings must not load.")),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="Offline migration mode is not supported",
        ):
            _execute_env(monkeypatch, config)

        assert config.get_main_option("sqlalchemy.url") == MIGRATION_TEST_URL

    @pytest.mark.parametrize(
        ("kind", "supplied_url", "approved_builder"),
        [
            ("integration", MIGRATION_TEST_URL, "build_test_database_url"),
            ("migration", TEST_URL, "build_migration_test_database_url"),
        ],
    )
    def test_database_kind_rejects_the_other_disposable_database(
        self, monkeypatch, kind, supplied_url, approved_builder
    ):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", kind)
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", supplied_url)
        expected_url = TEST_URL if kind == "integration" else MIGRATION_TEST_URL
        monkeypatch.setattr(
            f"app.core.safety.{approved_builder}",
            Mock(return_value=expected_url),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="does not match the approved database",
        ):
            _execute_env(monkeypatch, config)

    @pytest.mark.parametrize(
        ("kind", "database", "url"),
        [
            ("integration", "medislot_integration_test", TEST_URL),
            ("migration", MIGRATION_TEST_DATABASE_NAME, MIGRATION_TEST_URL),
        ],
    )
    @pytest.mark.parametrize(
        "query_override",
        [
            ("host", "remote.example.invalid"),
            ("port", "5432"),
            ("hostaddr", "192.0.2.10"),
            ("prepared_statement_cache_size", "64"),
        ],
    )
    def test_test_mode_rejects_connection_query_overrides(
        self, monkeypatch, kind, database, url, query_override
    ):
        _clear_database_environment(monkeypatch)
        parameter, value = query_override
        supplied_url = make_url(url).set(query={parameter: value})
        monkeypatch.setenv("TEST_DATABASE_MODE", "local")
        monkeypatch.setenv("PGDATABASE", database)
        monkeypatch.setenv("PGTEST_PASS", "testpass")
        monkeypatch.setenv("PGTEST_DISPOSABLE_CONFIRM", "YES")
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", kind)
        monkeypatch.setenv(
            "ALEMBIC_TEST_DATABASE_URL",
            supplied_url.render_as_string(hide_password=False),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="does not match the approved database",
        ) as exc_info:
            _execute_env(monkeypatch, config)

        assert "testpass" not in str(exc_info.value)

    @pytest.mark.parametrize(
        ("parameter", "value"),
        [
            ("host", "other.example.invalid"),
            ("port", "5432"),
            ("hostaddr", "192.0.2.10"),
            ("username", "other_user"),
            ("database", "medislot_production"),
        ],
    )
    def test_alembic_test_mode_uses_real_builder_for_remote_url_validation(
        self, monkeypatch, parameter, value
    ):
        _clear_database_environment(monkeypatch)
        supplied_url = f"{REMOTE_TEST_URL}&{parameter}={value}"
        monkeypatch.setenv("TEST_DATABASE_MODE", "remote")
        monkeypatch.setenv("PGTEST_DISPOSABLE_CONFIRM", "YES")
        monkeypatch.setenv("NEON_TEST_ALLOWED_HOSTS", "ep-test.neon.tech")
        monkeypatch.setenv("NEON_TEST_DATABASE_URL", supplied_url)
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "integration")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", supplied_url)
        monkeypatch.setattr(
            "app.core.config.get_settings",
            Mock(side_effect=AssertionError("Application settings must not load.")),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="Test database validation failed",
        ):
            _execute_env(monkeypatch, config)

    def test_alembic_asyncpg_parser_matches_shared_ssl_policy(self, monkeypatch):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("TEST_DATABASE_MODE", "local")
        monkeypatch.setenv("PGDATABASE", "medislot_integration_test")
        monkeypatch.setenv("PGTEST_PASS", "testpass")
        monkeypatch.setenv("PGTEST_DISPOSABLE_CONFIRM", "YES")
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "integration")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)
        monkeypatch.setattr("asyncio.run", lambda coroutine: coroutine.close())

        config = _make_alembic_config()
        _, namespace = _execute_env_module(
            monkeypatch,
            config,
            offline=False,
        )
        alembic_parser = namespace["_parse_database_url_for_asyncpg"]

        for sslmode in ("require", "disable"):
            url = f"{TEST_URL}?sslmode={sslmode}"
            assert alembic_parser(url) == _parse_database_url(url)

        for sslmode in ("verify-ca", "verify-full", "prefer", "allow"):
            url = f"{TEST_URL}?sslmode={sslmode}"
            with pytest.raises(
                DatabaseSafetyError,
                match="Unsupported asyncpg sslmode",
            ):
                alembic_parser(url)

    @pytest.mark.parametrize(
        ("kind", "url", "approved_builder"),
        [
            ("integration", TEST_URL, "build_test_database_url"),
            ("migration", MIGRATION_TEST_URL, "build_migration_test_database_url"),
        ],
    )
    def test_test_mode_rejects_credential_mismatch(self, monkeypatch, kind, url, approved_builder):
        _clear_database_environment(monkeypatch)
        supplied_url = make_url(url).set(password="different-test-credential")
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", kind)
        monkeypatch.setenv(
            "ALEMBIC_TEST_DATABASE_URL",
            supplied_url.render_as_string(hide_password=False),
        )
        monkeypatch.setattr(
            f"app.core.safety.{approved_builder}",
            Mock(return_value=url),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="does not match the approved database",
        ) as exc_info:
            _execute_env(monkeypatch, config)

        assert "different-test-credential" not in str(exc_info.value)

    @pytest.mark.parametrize(
        "invalid_value",
        ["0", "true", "yes", "True", "2"],
    )
    def test_invalid_test_mode_values_are_rejected(self, monkeypatch, invalid_value):
        _clear_database_environment(monkeypatch)
        monkeypatch.setenv("ALEMBIC_TEST_MODE", invalid_value)

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="ALEMBIC_TEST_MODE has invalid value",
        ):
            _execute_env(monkeypatch, config)


class TestAlembicUrlInterpolation:
    """Credentials containing percent-encoded characters must survive."""

    def test_percent_encoded_credentials_are_preserved(self, monkeypatch):
        _clear_database_environment(monkeypatch)

        encoded_url = "postgresql+asyncpg://user:p%40ss%3Aword%25value@direct.example:5432/medislot"

        settings = SimpleNamespace(
            migration_database_url_async=encoded_url,
        )

        monkeypatch.setattr(
            "app.core.config.get_settings",
            Mock(return_value=settings),
        )

        config = _make_alembic_config()
        _execute_env(monkeypatch, config)

        assert config.get_main_option("sqlalchemy.url") == encoded_url


class TestLiveMigrationPreparation:
    """Validate live-test subprocess setup without launching Alembic."""

    @staticmethod
    def _set_local_test_environment(monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_MODE", "local")
        monkeypatch.setenv("PGDATABASE", MIGRATION_TEST_DATABASE_NAME)
        monkeypatch.setenv("PGTEST_PASS", "unit-test-only")
        monkeypatch.setenv("PGTEST_DISPOSABLE_CONFIRM", "YES")
        monkeypatch.setenv("ALEMBIC_TEST_MODE", "0")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_KIND", "integration")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", "stale-test-url")
        monkeypatch.setenv("DATABASE_URL", "application-url-must-not-be-used")
        monkeypatch.setenv(
            "MIGRATION_DATABASE_URL",
            "migration-url-must-not-be-used",
        )

    def test_subprocess_uses_validated_local_database_in_test_mode(self, monkeypatch):
        self._set_local_test_environment(monkeypatch)
        captured = {}

        def capture_run(command, **kwargs):
            captured["env"] = kwargs["env"]
            return SimpleNamespace(returncode=0)

        monkeypatch.setattr(live_migration.subprocess, "run", capture_run)

        live_migration.run_alembic("current")

        child_env = captured["env"]
        supplied = make_url(child_env["ALEMBIC_TEST_DATABASE_URL"])
        validated = make_url(get_migration_test_database_url())
        if supplied != validated:
            pytest.fail("Subprocess URL did not match the validated test database.")
        if (
            child_env.get("ALEMBIC_TEST_MODE") != "1"
            or child_env.get("ALEMBIC_TEST_DATABASE_KIND") != "migration"
            or supplied.drivername != "postgresql+asyncpg"
            or supplied.database != live_migration.TEST_DATABASE_NAME
            or supplied.host != live_migration.TEST_DATABASE_HOST
            or supplied.port != live_migration.TEST_DATABASE_PORT
        ):
            pytest.fail("Subprocess was not restricted to the approved local database.")
        if (
            child_env.get("PGDATABASE") != os.environ.get("PGDATABASE")
            or child_env.get("PGTEST_PASS") != os.environ.get("PGTEST_PASS")
            or child_env.get("PGTEST_DISPOSABLE_CONFIRM")
            != os.environ.get("PGTEST_DISPOSABLE_CONFIRM")
        ):
            pytest.fail("Validated disposable database settings were not inherited.")
        if child_env["ALEMBIC_TEST_DATABASE_URL"] in {
            child_env["DATABASE_URL"],
            child_env["MIGRATION_DATABASE_URL"],
        }:
            pytest.fail("Application or migration URL was selected for the test.")

    def test_subprocess_refuses_remote_database_mode(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_MODE", "remote")
        subprocess_called = False

        def capture_run(*_args, **_kwargs):
            nonlocal subprocess_called
            subprocess_called = True

        monkeypatch.setattr(live_migration.subprocess, "run", capture_run)

        with pytest.raises(RuntimeError, match="requires local test database mode"):
            live_migration.run_alembic("current")

        if subprocess_called:
            pytest.fail("Alembic subprocess launched for non-local database mode.")

    def test_live_migration_revision_constants_match_script_chain(self):
        config = Config()
        config.set_main_option(
            "script_location",
            str(Path(__file__).resolve().parents[2] / "alembic"),
        )
        script_directory = ScriptDirectory.from_config(config)

        expected_chain = (
            ("008_doctor_credentials_verification", "007_doctor_applications"),
            ("007_doctor_applications", "006_add_doctor_timezone"),
            ("006_add_doctor_timezone", "add_exclusion_constraint"),
            ("add_exclusion_constraint", "001_initial"),
            ("001_initial", None),
        )
        if script_directory.get_current_head() != live_migration.CURRENT_HEAD_REVISION:
            pytest.fail("Live migration expected revision does not match Alembic head.")
        for revision_id, expected_parent in expected_chain:
            revision = script_directory.get_revision(revision_id)
            if revision is None or revision.down_revision != expected_parent:
                pytest.fail("Live migration revision chain does not match the scripts.")


class TestLiveMigrationRecovery:
    """Recovery behavior is tested with mocked Alembic subprocesses only."""

    @staticmethod
    def _result(returncode=0, stdout=""):
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")

    def test_timeout_after_downgrade_attempt_inspects_and_restores(self, monkeypatch):
        calls = []

        def fake_run_alembic(*args):
            calls.append(args)
            if args[0] == "downgrade":
                raise subprocess.TimeoutExpired("alembic", timeout=180)
            if args == ("current",):
                if calls.count(("current",)) == 1:
                    return self._result(stdout="001_initial")
                return self._result(stdout=live_migration.CURRENT_HEAD_REVISION)
            if args == ("upgrade", "head"):
                return self._result()
            raise AssertionError

        monkeypatch.setattr(live_migration, "run_alembic", fake_run_alembic)

        with (
            pytest.raises(subprocess.TimeoutExpired),
            live_migration._downgraded_schema(),
        ):
            pytest.fail("Timed-out downgrade must not enter the test body.")

        assert calls == [
            ("downgrade", live_migration.BASE_REVISION),
            ("current",),
            ("upgrade", "head"),
            ("current",),
        ]

    def test_subprocess_exception_still_inspects_database_state(self, monkeypatch):
        calls = []

        def fake_run_alembic(*args):
            calls.append(args)
            if args[0] == "downgrade":
                raise OSError
            if args == ("current",):
                if calls.count(("current",)) == 1:
                    return self._result(stdout="001_initial")
                return self._result(stdout=live_migration.CURRENT_HEAD_REVISION)
            if args == ("upgrade", "head"):
                return self._result()
            raise AssertionError

        monkeypatch.setattr(live_migration, "run_alembic", fake_run_alembic)

        with (
            pytest.raises(OSError),
            live_migration._downgraded_schema(),
        ):
            pytest.fail("Failed subprocess must not enter the test body.")

        assert calls == [
            ("downgrade", live_migration.BASE_REVISION),
            ("current",),
            ("upgrade", "head"),
            ("current",),
        ]

    def test_partial_downgrade_is_restored_to_head(self, monkeypatch):
        calls = []

        def fake_run_alembic(*args):
            calls.append(args)
            if args[0] == "downgrade":
                return self._result()
            if args == ("current",):
                if calls.count(("current",)) == 1:
                    return self._result(stdout="006_add_doctor_timezone")
                return self._result(stdout=live_migration.CURRENT_HEAD_REVISION)
            if args == ("upgrade", "head"):
                return self._result()
            raise AssertionError

        monkeypatch.setattr(live_migration, "run_alembic", fake_run_alembic)

        with live_migration._downgraded_schema():
            pass

        assert calls == [
            ("downgrade", live_migration.BASE_REVISION),
            ("current",),
            ("upgrade", "head"),
            ("current",),
        ]

    def test_restoration_failure_is_reported_without_replacing_test_failure(self, monkeypatch):
        calls = []

        def fake_run_alembic(*args):
            calls.append(args)
            if args[0] == "downgrade":
                return self._result()
            if args == ("current",):
                return self._result(stdout="001_initial")
            if args == ("upgrade", "head"):
                return self._result(returncode=1)
            raise AssertionError

        monkeypatch.setattr(live_migration, "run_alembic", fake_run_alembic)

        with (
            pytest.raises(ValueError) as exc_info,
            live_migration._downgraded_schema(),
        ):
            raise ValueError

        assert any(
            "Schema restoration also failed" in note
            for note in getattr(exc_info.value, "__notes__", [])
        )
        assert calls == [
            ("downgrade", live_migration.BASE_REVISION),
            ("current",),
            ("upgrade", "head"),
        ]

    @pytest.mark.asyncio
    async def test_engine_is_disposed_when_connection_acquisition_fails(self, monkeypatch):
        class FailingEngine:
            disposed = False

            def connect(self):
                return self

            async def __aenter__(self):
                raise ConnectionError

            async def __aexit__(self, *_args):
                return False

            async def dispose(self):
                self.disposed = True

        engine = FailingEngine()
        monkeypatch.setattr(
            live_migration,
            "get_migration_test_database_url",
            lambda: "validated-test-url",
        )
        monkeypatch.setattr(
            live_migration,
            "_parse_database_url",
            lambda _url: ("validated-test-url", None),
        )
        monkeypatch.setattr(
            live_migration,
            "create_async_engine",
            lambda *_args, **_kwargs: engine,
        )

        with pytest.raises(ConnectionError):
            async with live_migration._migration_test_engine_context():
                pytest.fail("Connection failure must prevent yielding the engine.")

        assert engine.disposed
