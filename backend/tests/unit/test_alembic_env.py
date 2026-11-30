
"""Behavioral tests for the actual Alembic environment configuration.

The real alembic/env.py is executed with a mocked Alembic context.
No database connections or migrations are performed.
"""

import runpy
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import alembic
import pytest
from alembic.config import Config


ENV_FILE = "alembic/env.py"

RUNTIME_URL = (
    "postgresql+asyncpg://runtime_user:runtime_pass@pooler.example:5432/runtime_db"
)
MIGRATION_URL = (
    "postgresql+asyncpg://migration_user:migration_pass@direct.example:5432/migration_db"
)
TEST_URL = (
    "postgresql+asyncpg://postgres:testpass@localhost:5433/"
    "medislot_integration_test"
)


def _clear_database_environment(monkeypatch):
    """Remove database-related environment variables for isolation."""
    names = (
        "ALEMBIC_TEST_MODE",
        "ALEMBIC_TEST_DATABASE_URL",
        "DATABASE_URL",
        "MIGRATION_DATABASE_URL",
        "SECRET_KEY",
        "PGDATABASE",
        "PGTEST_PASS",
        "PGTEST_DISPOSABLE_CONFIRM",
    )

    for name in names:
        monkeypatch.delenv(name, raising=False)


def _make_alembic_config():
    """Create a real Alembic Config without loading logging configuration."""
    config = Config("alembic.ini")
    config.config_file_name = None
    return config


def _install_mock_context(monkeypatch, config):
    """Install a mocked context while retaining a real Alembic Config."""
    fake_context = SimpleNamespace(
        config=config,
        is_offline_mode=Mock(return_value=True),
        configure=Mock(),
        begin_transaction=nullcontext,
        run_migrations=Mock(),
    )

    monkeypatch.setattr(alembic, "context", fake_context)

    return fake_context


def _execute_env(monkeypatch, config):
    """Execute the actual Alembic env.py without connecting to a database."""
    fake_context = _install_mock_context(monkeypatch, config)

    runpy.run_path(ENV_FILE, run_name="medislot_test_alembic_env")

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

    def test_missing_migration_url_fails_without_runtime_fallback(
        self, monkeypatch
    ):
        _clear_database_environment(monkeypatch)

        settings = SimpleNamespace(
            database_url_async=RUNTIME_URL,
            migration_database_url_async=property(
                lambda self: None
            ),
        )

        class SettingsWithoutMigrationURL:
            database_url_async = RUNTIME_URL

            @property
            def migration_database_url_async(self):
                raise ValueError(
                    "MIGRATION_DATABASE_URL is required. "
                    "There is no fallback to DATABASE_URL."
                )

        get_settings = Mock(
            return_value=SettingsWithoutMigrationURL()
        )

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

    def test_runtime_url_is_never_selected_for_migrations(
        self, monkeypatch
    ):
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

    def test_test_mode_uses_approved_test_url_without_app_settings(
        self, monkeypatch
    ):
        _clear_database_environment(monkeypatch)

        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)

        # The safety module remains responsible for validating the URL.
        monkeypatch.setattr(
            "app.core.safety.build_test_database_url",
            Mock(return_value=TEST_URL),
        )

        # Accessing application settings in test mode is a failure.
        get_settings = Mock(
            side_effect=AssertionError(
                "Test mode must not load application database settings."
            )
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

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="ALEMBIC_TEST_DATABASE_URL is not set",
        ):
            _execute_env(monkeypatch, config)

    def test_test_mode_rejects_unapproved_test_url(
        self, monkeypatch
    ):
        _clear_database_environment(monkeypatch)

        wrong_url = (
            "postgresql+asyncpg://postgres:wrong@localhost:5433/"
            "some_other_database"
        )

        monkeypatch.setenv("ALEMBIC_TEST_MODE", "1")
        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", wrong_url)

        monkeypatch.setattr(
            "app.core.safety.build_test_database_url",
            Mock(return_value=TEST_URL),
        )

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="does not match the approved test database",
        ):
            _execute_env(monkeypatch, config)

    def test_test_url_without_test_mode_is_rejected(
        self, monkeypatch
    ):
        _clear_database_environment(monkeypatch)

        monkeypatch.setenv("ALEMBIC_TEST_DATABASE_URL", TEST_URL)

        config = _make_alembic_config()

        with pytest.raises(
            RuntimeError,
            match="ALEMBIC_TEST_DATABASE_URL is set",
        ):
            _execute_env(monkeypatch, config)

    @pytest.mark.parametrize(
        "invalid_value",
        ["0", "true", "yes", "True", "2"],
    )
    def test_invalid_test_mode_values_are_rejected(
        self, monkeypatch, invalid_value
    ):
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

    def test_percent_encoded_credentials_are_preserved(
        self, monkeypatch
    ):
        _clear_database_environment(monkeypatch)

        encoded_url = (
            "postgresql+asyncpg://user:p%40ss%3Aword%25value"
            "@direct.example:5432/medislot"
        )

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
