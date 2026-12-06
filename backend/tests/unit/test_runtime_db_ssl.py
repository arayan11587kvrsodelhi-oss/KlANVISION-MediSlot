"""Regression tests for the runtime database TLS and routing policy.

These tests cover the runtime connection path in ``app.db.session`` and prove it
applies the exact same validated asyncpg policy as the integration test and
Alembic paths. The real URL parser, the real ``create_engine`` builder, the real
SQLAlchemy asyncpg dialect and asyncpg's own DSN parser are all exercised --
nothing involved in the security decision is mocked away.

Two properties are covered:

* TLS: unsupported ``sslmode`` values fail closed instead of downgrading, and
  ``ssl=True`` is proven (via asyncpg itself) to mean ``verify_full`` with
  certificate *and* hostname verification.
* Routing: query parameters that can rewrite the host, port, user, password,
  database, passfile/service resolution, session targeting, or TLS material are
  rejected before an engine is built.

No database connection is opened. The only things patched are ``get_settings``
(to inject a runtime URL) and, in the builder tests, ``create_async_engine`` (to
capture the arguments instead of constructing a real engine).
"""

import runpy
import ssl
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from alembic.config import Config
from asyncpg.connect_utils import SSLMode, _parse_connect_dsn_and_args
from sqlalchemy.dialects.postgresql.asyncpg import PGDialect_asyncpg
from sqlalchemy.engine import make_url
from sqlalchemy.util import immutabledict

import alembic
import app.core.config as config_module
import app.db.session as session_module
from app.core.safety import DatabaseSafetyError, _parse_database_url

RUNTIME_URL = "postgresql+asyncpg://runtime_user:runtime_pass@db.example:5432/medislot"
TLS_RUNTIME_URL = RUNTIME_URL.replace("@db.example", "@ep-db.example.neon.tech")


def _runtime_url(query: dict[str, str], base: str = RUNTIME_URL) -> str:
    """Attach a query string to a real runtime URL using SQLAlchemy's URL API."""
    return make_url(base).set(query=query).render_as_string(hide_password=False)


@pytest.fixture
def capture_engine(monkeypatch):
    """Capture ``create_async_engine`` arguments without building an engine."""

    class FakeEngine:
        pass

    created: dict[str, object] = {}
    fake_engine = FakeEngine()

    def fake_create_async_engine(url, **kwargs):
        created["url"] = url
        created["kwargs"] = kwargs
        return fake_engine

    monkeypatch.setattr(session_module, "create_async_engine", fake_create_async_engine)
    return created, fake_engine


def _settings_for(url: str):
    """Minimal real-shaped settings object for the runtime engine factory."""
    return config_module.Settings.model_construct(
        DATABASE_URL=url,
        DEBUG=False,
        DATABASE_POOL_SIZE=5,
        DATABASE_MAX_OVERFLOW=10,
        DATABASE_POOL_TIMEOUT=30,
        DATABASE_POOL_RECYCLE=1800,
    )


class TestRuntimeParserRejectsUnsupportedSslModes:
    """Unsupported modes must fail closed, never silently downgrade to ssl=False."""

    @pytest.mark.parametrize(
        "sslmode",
        ["verify-ca", "verify-full", "prefer", "allow", "unknown", "REQUIRE"],
    )
    def test_unsupported_ssl_modes_raise_instead_of_downgrading(self, sslmode):
        with pytest.raises(DatabaseSafetyError, match="Unsupported asyncpg sslmode"):
            session_module._parse_database_url(_runtime_url({"sslmode": sslmode}))

    def test_verify_full_never_returns_ssl_false(self):
        with pytest.raises(DatabaseSafetyError):
            session_module._parse_database_url(_runtime_url({"sslmode": "verify-full"}))

    @pytest.mark.parametrize(
        "url",
        [
            RUNTIME_URL + "?sslmode=require&sslmode=disable",
            RUNTIME_URL + "?sslmode=",
            RUNTIME_URL + "?channel_binding=bogus",
        ],
    )
    def test_ambiguous_or_unsafe_parameters_raise(self, url):
        with pytest.raises(DatabaseSafetyError):
            session_module._parse_database_url(url)

    def test_bare_ssl_parameter_is_rejected_not_ignored(self):
        # A raw `ssl` query parameter is itself a routing/TLS override and must
        # be rejected rather than silently forwarded to asyncpg.
        with pytest.raises(DatabaseSafetyError, match="routing query parameter"):
            session_module._parse_database_url(_runtime_url({"ssl": "false", "sslmode": "require"}))


class TestRuntimeRejectsRoutingQueryParameters:
    """Query parameters that rewrite the connection are rejected before the engine."""

    ROUTING_PARAMETERS = [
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
    ]

    @pytest.mark.parametrize("parameter", ROUTING_PARAMETERS)
    def test_runtime_parser_rejects_routing_parameter(self, parameter):
        with pytest.raises(DatabaseSafetyError, match="routing query parameter"):
            session_module._parse_database_url(RUNTIME_URL + f"?{parameter}=attacker")

    @pytest.mark.parametrize("parameter", ROUTING_PARAMETERS)
    def test_create_engine_rejects_routing_parameter_before_engine(
        self, monkeypatch, capture_engine, parameter
    ):
        created, _ = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(RUNTIME_URL + f"?{parameter}=attacker"),
        )

        with pytest.raises(DatabaseSafetyError, match="routing query parameter"):
            session_module.create_engine()

        # The builder was never reached, so no engine/connection could exist.
        assert created == {}

    @pytest.mark.parametrize("value", ["", "none", "0"])
    def test_empty_or_disabling_routing_values_are_rejected(self, value):
        with pytest.raises(DatabaseSafetyError):
            session_module._parse_database_url(RUNTIME_URL + f"?host={value}")

    @pytest.mark.parametrize(
        "url",
        [
            RUNTIME_URL + "?host=evil.example&host=other.example",
            RUNTIME_URL + "?port=5432&port=6543",
            RUNTIME_URL + "?password=a&password=b",
            RUNTIME_URL + "?sslmode=require&sslmode=disable",
            RUNTIME_URL + "?target_session_attrs=any&target_session_attrs=read-write",
        ],
    )
    def test_repeated_query_parameters_are_rejected(self, url):
        with pytest.raises(DatabaseSafetyError, match="must not repeat"):
            session_module._parse_database_url(url)

    def test_repeated_routing_parameter_fails_before_engine(self, monkeypatch, capture_engine):
        created, _ = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(RUNTIME_URL + "?host=a.example&host=b.example"),
        )

        with pytest.raises(DatabaseSafetyError):
            session_module.create_engine()

        assert created == {}

    def test_unapproved_noninrouting_option_is_rejected(self, monkeypatch, capture_engine):
        # An operator option that is neither approved nor routing is refused
        # rather than blindly forwarded to asyncpg.
        created, _ = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(_runtime_url({"prepared_statement_cache_size": "64"})),
        )

        with pytest.raises(DatabaseSafetyError, match="unsupported connection query parameters"):
            session_module.create_engine()

        assert created == {}


class TestRuntimeParserSupportedSslModes:
    """Approved options produce the expected connection arguments; overrides do not."""

    @pytest.mark.parametrize(
        ("sslmode", "expected_ssl"),
        [("require", True), ("disable", False)],
    )
    def test_supported_modes_map_to_connection_arguments(self, sslmode, expected_ssl):
        clean_url, ssl_arg = session_module._parse_database_url(_runtime_url({"sslmode": sslmode}))
        assert ssl_arg is expected_ssl
        assert "sslmode" not in make_url(clean_url).query

    def test_missing_sslmode_defaults_to_explicit_ssl_false(self):
        clean_url, ssl_arg = session_module._parse_database_url(RUNTIME_URL)
        assert ssl_arg is False
        assert make_url(clean_url).query == {}

    def test_channel_binding_is_stripped_but_sslmode_policy_applies(self):
        clean_url, ssl_arg = session_module._parse_database_url(
            _runtime_url({"sslmode": "require", "channel_binding": "require"})
        )
        assert ssl_arg is True
        assert make_url(clean_url).query == {}

    def test_approved_compatibility_option_survives_without_routing_override(self):
        # channel_binding is the sole approved compatibility option. It is
        # validated, then stripped so asyncpg never sees it as a raw kwarg.
        clean_url, ssl_arg = session_module._parse_database_url(
            _runtime_url({"channel_binding": "prefer", "sslmode": "require"})
        )
        assert ssl_arg is True
        assert make_url(clean_url).query == {}

    def test_unapproved_channel_binding_value_is_rejected(self):
        with pytest.raises(DatabaseSafetyError, match="channel_binding"):
            session_module._parse_database_url(_runtime_url({"channel_binding": "bogus"}))

    def test_connection_identity_is_not_altered(self):
        original = make_url(TLS_RUNTIME_URL)
        clean_url, ssl_arg = session_module._parse_database_url(
            _runtime_url({"sslmode": "require"}, base=TLS_RUNTIME_URL)
        )
        parsed = make_url(clean_url)
        assert ssl_arg is True
        assert (parsed.host, parsed.port, parsed.database) == (
            original.host,
            original.port,
            original.database,
        )

    def test_dialect_cannot_derive_routing_overrides_from_sanitised_url(self):
        # The sanitised URL carries no routing query keys, so the connect_args
        # SQLAlchemy derives only describe the validated URL authority and cannot
        # carry an attacker-supplied override. A rejected URL never reaches here.
        clean_url, _ = session_module._parse_database_url(_runtime_url({"sslmode": "require"}))
        parsed = make_url(clean_url)
        _, cparams = PGDialect_asyncpg().create_connect_args(parsed)
        for routing_key in ("host", "port", "user", "password", "database"):
            assert routing_key not in parsed.query
        assert cparams["host"] == parsed.host
        assert cparams["port"] == parsed.port
        assert cparams["database"] == parsed.database


class TestRuntimeVerificationIsEnforced:
    """Prove what asyncpg actually does with the validated ``ssl`` argument."""

    def test_require_flag_produces_a_verifying_ssl_context(self):
        _, ssl_arg = session_module._parse_database_url(_runtime_url({"sslmode": "require"}))
        assert ssl_arg is True

        # This is what asyncpg does with ssl=True: create_default_context(),
        # which verifies the certificate chain and the hostname.
        context = ssl.create_default_context()
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname is True

    def test_asyncpg_maps_ssl_true_to_verify_full_with_hostname_checking(self):
        _, ssl_arg = session_module._parse_database_url(_runtime_url({"sslmode": "require"}))
        _, params = _parse_connect_dsn_and_args(
            dsn=TLS_RUNTIME_URL.replace("postgresql+asyncpg://", "postgresql://"),
            host=None,
            port=None,
            user=None,
            password=None,
            passfile=None,
            database=None,
            ssl=ssl_arg,
            service=None,
            servicefile=None,
            direct_tls=None,
            server_settings=None,
            target_session_attrs=None,
            krbsrvname=None,
            gsslib=None,
        )
        assert params.sslmode == SSLMode.verify_full
        assert params.ssl.check_hostname is True
        assert params.ssl.verify_mode == ssl.CERT_REQUIRED

    def test_disable_produces_no_tls_context(self):
        _, ssl_arg = session_module._parse_database_url(_runtime_url({"sslmode": "disable"}))
        _, params = _parse_connect_dsn_and_args(
            dsn=TLS_RUNTIME_URL.replace("postgresql+asyncpg://", "postgresql://"),
            host=None,
            port=None,
            user=None,
            password=None,
            passfile=None,
            database=None,
            ssl=ssl_arg,
            service=None,
            servicefile=None,
            direct_tls=None,
            server_settings=None,
            target_session_attrs=None,
            krbsrvname=None,
            gsslib=None,
        )
        assert params.ssl is False

    def test_asyncpg_honours_host_kwarg_so_it_must_be_rejected(self):
        # Demonstrates the underlying risk: asyncpg lets a bare host kwarg
        # override the DSN. The runtime parser therefore rejects it above.
        addrs, params = _parse_connect_dsn_and_args(
            dsn="postgresql://u:p@real.example:5432/db",
            host="evil.example",
            port=None,
            user=None,
            password=None,
            passfile=None,
            database=None,
            ssl=None,
            service=None,
            servicefile=None,
            direct_tls=None,
            server_settings=None,
            target_session_attrs=None,
            krbsrvname=None,
            gsslib=None,
        )
        # asyncpg resolved the address from the kwarg, proving a query-level
        # ``host`` would redirect the connection if it were not rejected.
        assert addrs == [("evil.example", 5432)]
        assert params.password == "p"

    def test_asyncpg_honours_password_kwarg_so_it_must_be_rejected(self):
        _, params = _parse_connect_dsn_and_args(
            dsn="postgresql://u:p@real.example:5432/db",
            host=None,
            port=None,
            user=None,
            password="attacker",
            passfile=None,
            database=None,
            ssl=None,
            service=None,
            servicefile=None,
            direct_tls=None,
            server_settings=None,
            target_session_attrs=None,
            krbsrvname=None,
            gsslib=None,
        )
        assert params.password == "attacker"


class TestRuntimeEngineBuilderUsesParser:
    """``create_engine`` must apply the validated policy to the runtime URL."""

    def test_create_engine_passes_ssl_true_for_require(self, monkeypatch, capture_engine):
        created, fake_engine = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(_runtime_url({"sslmode": "require"}, base=TLS_RUNTIME_URL)),
        )

        engine = session_module.create_engine()

        assert engine is fake_engine
        assert created["kwargs"]["connect_args"] == {"ssl": True}
        assert "sslmode" not in make_url(created["url"]).query

    def test_create_engine_passes_ssl_false_for_disable(self, monkeypatch, capture_engine):
        created, _ = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(_runtime_url({"sslmode": "disable"})),
        )

        session_module.create_engine()

        assert created["kwargs"]["connect_args"] == {"ssl": False}

    def test_create_engine_rejects_verify_full_before_connecting(self, monkeypatch, capture_engine):
        created, _ = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(_runtime_url({"sslmode": "verify-full"}, base=TLS_RUNTIME_URL)),
        )

        with pytest.raises(DatabaseSafetyError, match="Unsupported asyncpg sslmode"):
            session_module.create_engine()

        # The engine was never built, so nothing could have connected insecurely.
        assert created == {}

    def test_create_engine_rejects_prefer(self, monkeypatch, capture_engine):
        created, _ = capture_engine
        monkeypatch.setattr(
            session_module,
            "get_settings",
            lambda: _settings_for(_runtime_url({"sslmode": "prefer"})),
        )

        with pytest.raises(DatabaseSafetyError):
            session_module.create_engine()

        assert created == {}

    def test_create_engine_accepts_local_url_without_sslmode(self, monkeypatch, capture_engine):
        # The documented local development URL must keep working unchanged.
        created, _ = capture_engine
        local_url = "postgresql+asyncpg://postgres:local@localhost:5433/medislot_integration_test"
        monkeypatch.setattr(session_module, "get_settings", lambda: _settings_for(local_url))

        session_module.create_engine()

        assert created["kwargs"]["connect_args"] == {"ssl": False}
        assert created["url"] == local_url


class TestCrossPathSslPolicyConsistency:
    """Runtime, integration-test, and Alembic parsing must agree exactly."""

    @pytest.fixture
    def alembic_parser(self, monkeypatch):
        """Load the real Alembic env.py and return its asyncpg parser."""
        migration_url = "postgresql+asyncpg://postgres:testpass@localhost:5433/scoped_db"
        for name in (
            "ALEMBIC_TEST_MODE",
            "ALEMBIC_TEST_DATABASE_URL",
            "ALEMBIC_TEST_DATABASE_KIND",
            "DATABASE_URL",
        ):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("MIGRATION_DATABASE_URL", migration_url)

        fake_context = SimpleNamespace(
            config=Config("alembic.ini"),
            is_offline_mode=Mock(return_value=True),
            configure=Mock(),
            begin_transaction=nullcontext,
            run_migrations=Mock(),
        )
        fake_context.config.config_file_name = None
        monkeypatch.setattr(alembic, "context", fake_context)
        monkeypatch.setattr(
            "app.core.config.get_settings",
            lambda: SimpleNamespace(migration_database_url_async=migration_url),
        )

        namespace = runpy.run_path("alembic/env.py", run_name="medislot_runtime_tls_env")
        return namespace["_parse_database_url_for_asyncpg"]

    @pytest.mark.parametrize("sslmode", ["require", "disable"])
    def test_supported_modes_produce_identical_arguments(self, alembic_parser, sslmode):
        url = _runtime_url({"sslmode": sslmode}, base=RUNTIME_URL)
        runtime = session_module._parse_database_url(url)
        test_path = _parse_database_url(url)
        alembic_path = alembic_parser(url)
        assert runtime == test_path == alembic_path

    def test_missing_sslmode_produces_identical_arguments(self, alembic_parser):
        assert (
            session_module._parse_database_url(RUNTIME_URL)
            == _parse_database_url(RUNTIME_URL)
            == alembic_parser(RUNTIME_URL)
        )

    @pytest.mark.parametrize(
        "sslmode",
        ["verify-ca", "verify-full", "prefer", "allow", "bogus"],
    )
    def test_unsupported_modes_are_rejected_on_every_path(self, alembic_parser, sslmode):
        url = _runtime_url({"sslmode": sslmode}, base=RUNTIME_URL)
        parsers = (
            session_module._parse_database_url,
            _parse_database_url,
            alembic_parser,
        )
        for parser in parsers:
            with pytest.raises(DatabaseSafetyError, match="Unsupported asyncpg sslmode"):
                parser(url)

    def test_runtime_parser_is_delegated_to_shared_policy(self):
        # Guard against re-introducing a local, duplicated SSL parser.
        assert session_module._parse_shared_database_url is _parse_database_url

    @pytest.mark.parametrize(
        "parameter",
        [
            "host",
            "port",
            "user",
            "password",
            "database",
            "passfile",
            "service",
            "target_session_attrs",
            "sslrootcert",
        ],
    )
    def test_nontest_alembic_parser_rejects_routing_parameter(self, alembic_parser, parameter):
        # The non-test Alembic path keeps approved options but must not allow the
        # migration URL to be re-routed before the engine is created.
        url = RUNTIME_URL + f"?{parameter}=attacker"
        with pytest.raises(DatabaseSafetyError, match="routing query parameter"):
            alembic_parser(url)

    @pytest.mark.parametrize(
        "url",
        [
            RUNTIME_URL + "?host=a.example&host=b.example",
            RUNTIME_URL + "?sslmode=require&sslmode=disable",
        ],
    )
    def test_nontest_alembic_parser_rejects_repeated_parameters(self, alembic_parser, url):
        with pytest.raises(DatabaseSafetyError, match="must not repeat"):
            alembic_parser(url)

    def test_nontest_alembic_parser_accepts_approved_option(self, alembic_parser):
        url = _runtime_url({"channel_binding": "require"}, base=RUNTIME_URL)
        runtime = session_module._parse_database_url(url)
        alembic_path = alembic_parser(url)
        assert runtime == alembic_path
        assert make_url(alembic_path[0]).query == {}

    @pytest.mark.parametrize("parameter", ["host", "port", "password", "service"])
    def test_alembic_parser_rejects_routing_override_before_engine_creation(
        self, alembic_parser, parameter
    ):
        # The Alembic URL parser is the single gate before
        # async_engine_from_config; a rejection here means no engine/connection
        # is ever created for a re-routed URL.
        url = f"{RUNTIME_URL}?{parameter}=attacker"
        with pytest.raises(DatabaseSafetyError, match="routing query parameter"):
            alembic_parser(url)


class TestConnectArgsOverrideUrlQuery:
    """The validated ``ssl`` connect arg must win over URL query parameters."""

    def test_asyncpg_dialect_forwards_ssl_query_parameter(self):
        url = make_url(RUNTIME_URL + "?ssl=false")
        _, cparams = PGDialect_asyncpg().create_connect_args(url)
        assert cparams["ssl"] == "false"

    def test_sqlalchemy_merges_connect_args_after_url_parameters(self):
        # SQLAlchemy builds connection kwargs as
        # ``immutabledict(dialect_cparams).union(connect_args)`` (engine/create.py),
        # so the validated ``ssl`` argument always overrides a URL-provided one.
        url = make_url(RUNTIME_URL + "?ssl=false")
        _, dialect_cparams = PGDialect_asyncpg().create_connect_args(url)
        merged = immutabledict(dialect_cparams).union({"ssl": True})
        assert merged["ssl"] is True
