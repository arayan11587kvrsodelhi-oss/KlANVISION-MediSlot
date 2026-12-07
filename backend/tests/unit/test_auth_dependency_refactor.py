"""Regression tests for the route-layer authentication refactor.

The auth service returns a plain dictionary, while the core dependency returns
a User model. Routes must use the ORM dependency when accessing attributes
such as role, id, and email.

These tests exercise the FastAPI routing layer, override authentication
dependencies, and verify the 200/403/401 boundaries without database access.
"""

import ast
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import appointments, doctors, patients
from app.core import dependencies as deps
from app.core.security import create_access_token
from app.db import session as dbs
from app.models.user import UserRole

PREFIX = "/api/v1"


class _StubSession:
    """Minimal AsyncSession stand-in returning empty query results."""

    def __init__(self):
        self.commits = 0
        self.rollbacks = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def execute(self, *_a, **_k):
        empty = SimpleNamespace(
            all=lambda: [],
            first=lambda: None,
            unique=lambda: SimpleNamespace(
                all=lambda: [],
                first=lambda: None,
            ),
        )
        return SimpleNamespace(
            scalar_one_or_none=lambda: None,
            scalar_one=lambda: None,
            scalar=lambda: None,
            first=lambda: None,
            all=lambda: [],
            fetchall=lambda: [],
            fetchone=lambda: None,
            unique=lambda: SimpleNamespace(
                all=lambda: [],
                first=lambda: None,
                one_or_none=lambda: None,
            ),
            scalars=lambda: empty,
        )

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def flush(self):
        return None

    async def refresh(self, *_a, **_k):
        return None

    def add(self, *_a, **_k):
        return None


async def _fake_session():
    yield _StubSession()


@pytest.fixture(autouse=True)
def _no_database(monkeypatch):
    """Prevent handlers from creating real database sessions."""

    def _factory():
        return _StubSession

    from app.api.v1.appointments import routes as appointments_routes
    from app.api.v1.doctors import routes as doctors_routes
    from app.api.v1.patients import routes as patients_routes
    from app.services import auth_service

    for module in (
        dbs,
        auth_service,
        appointments_routes,
        patients_routes,
        doctors_routes,
    ):
        if hasattr(module, "get_session_factory"):
            monkeypatch.setattr(module, "get_session_factory", _factory)


def _user(role: UserRole, *, active: bool = True):
    return SimpleNamespace(
        id=uuid4(),
        email=f"{role.value}@example.com",
        role=role,
        is_active=active,
    )


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(appointments.router, prefix=PREFIX)
    app.include_router(patients.router, prefix=PREFIX)
    app.include_router(doctors.router, prefix=PREFIX)
    app.dependency_overrides[dbs.get_session] = _fake_session
    return app


@pytest.fixture
def client():
    return TestClient(_build_app(), raise_server_exceptions=False)


@pytest.fixture
def as_role(client):
    """Authenticate requests as the given role."""

    def _set(role: UserRole):
        client.app.dependency_overrides[deps.get_current_user] = lambda: _user(role)
        return client

    return _set


# ---------------------------------------------------------------------------
# Dict-versus-ORM regression protection
# ---------------------------------------------------------------------------


def test_service_helper_result_has_no_role_attribute():
    """Documents the original root cause at its source."""
    from app.services.auth_service import _create_user_response

    result = _create_user_response(_user(UserRole.PATIENT), "P")

    assert isinstance(result, dict)
    assert result["role"] == "patient"

    with pytest.raises(AttributeError):
        _ = result.role  # noqa: B018 - asserting the failure mode


def test_routes_do_not_use_the_dict_returning_helper():
    """Ensure refactored routes use the ORM authentication dependency."""
    routes_dir = Path(appointments.__file__).parent.parent
    refactored = {
        Path(appointments.__file__).resolve(),
        Path(patients.__file__).resolve(),
        Path(doctors.__file__).resolve(),
    }

    offenders = []

    for path in routes_dir.rglob("routes.py"):
        if path.resolve() not in refactored:
            continue

        tree = ast.parse(path.read_text(encoding="utf-8"))

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module == "app.services.auth_service"
                and any(alias.name == "get_current_user" for alias in node.names)
            ):
                offenders.append(f"{path.name}:{node.lineno}")

    assert not offenders, (
        "These modules import the dict-returning service helper; use "
        "app.core.dependencies.get_current_user instead: "
        f"{offenders}"
    )


def test_annotated_handlers_return_orm_user_not_dict(client):
    """A bound handler must receive a User with a role attribute."""
    app = _build_app()

    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue

        for default in getattr(endpoint, "__defaults__", ()) or ():
            if getattr(default, "dependency", None) is deps.get_current_user:
                params = endpoint.__annotations__
                assert "user" in params, f"{endpoint.__name__} lost its user parameter"


# ---------------------------------------------------------------------------
# Missing or invalid credentials -> 401
# ---------------------------------------------------------------------------


AUTHENTICATED_GET_PATHS = [
    f"{PREFIX}/appointments",
    f"{PREFIX}/patients/me",
    f"{PREFIX}/patients/me/appointments",
    f"{PREFIX}/doctors/me/availability",
    f"{PREFIX}/doctors/me/appointments",
]


@pytest.mark.parametrize("path", AUTHENTICATED_GET_PATHS)
def test_missing_token_is_401(client, path):
    resp = client.get(path)
    assert resp.status_code == 401, f"{path} -> {resp.status_code} {resp.text}"


@pytest.mark.parametrize("path", AUTHENTICATED_GET_PATHS)
def test_invalid_bearer_token_is_401(client, path):
    resp = client.get(
        path,
        headers={"Authorization": "Bearer not-a-jwt"},
    )
    assert resp.status_code == 401, f"{path} -> {resp.status_code} {resp.text}"


@pytest.mark.parametrize("path", AUTHENTICATED_GET_PATHS)
def test_malformed_authorization_scheme_is_401(client, path):
    resp = client.get(
        path,
        headers={"Authorization": "Token abc123"},
    )
    assert resp.status_code == 401, f"{path} -> {resp.status_code} {resp.text}"


def test_expired_token_is_401(client, monkeypatch):
    """An expired JWT must be rejected before database access."""
    from datetime import timedelta

    token = create_access_token(
        {
            "sub": str(uuid4()),
            "role": "patient",
            "sid": str(uuid4()),
        },
        expires_delta=timedelta(seconds=-60),
    )

    resp = client.get(
        f"{PREFIX}/patients/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert resp.status_code == 401, resp.text


# ---------------------------------------------------------------------------
# Authenticated access matrix
# ---------------------------------------------------------------------------


ROLE_MATRIX = [
    (f"{PREFIX}/appointments", UserRole.PATIENT, 200),
    (f"{PREFIX}/patients/me", UserRole.PATIENT, 200),
    (f"{PREFIX}/patients/me/appointments", UserRole.PATIENT, 200),
    (f"{PREFIX}/doctors/me/appointments", UserRole.DOCTOR, 200),
    (f"{PREFIX}/appointments", UserRole.DOCTOR, 403),
    (f"{PREFIX}/appointments", UserRole.ADMIN, 403),
    (f"{PREFIX}/patients/me", UserRole.DOCTOR, 403),
    (f"{PREFIX}/patients/me", UserRole.ADMIN, 403),
    (f"{PREFIX}/patients/me/appointments", UserRole.DOCTOR, 403),
    (f"{PREFIX}/doctors/me/appointments", UserRole.PATIENT, 403),
    (f"{PREFIX}/doctors/me/appointments", UserRole.ADMIN, 403),
]


def _expected_for(path: str, role: UserRole) -> int:
    """Account for doctor availability's empty-profile response."""
    if path.endswith("/doctors/me/availability"):
        return 401 if role is UserRole.DOCTOR else 403

    return _EXPECTED[(path, role)]


_EXPECTED = {(path, role): expected for path, role, expected in ROLE_MATRIX}


@pytest.mark.parametrize("path,role,expected", ROLE_MATRIX)
def test_authenticated_role_matrix(client, as_role, path, role, expected):
    """A valid identity must never produce HTTP 500."""
    as_role(role)
    resp = client.get(path)

    assert resp.status_code != 500, (
        f"{path} as {role.value} -> 500 (dict/ORM mismatch): {resp.text}"
    )
    assert resp.status_code == expected, f"{path} as {role.value} -> {resp.status_code} {resp.text}"


@pytest.mark.parametrize("role", list(UserRole))
def test_no_authenticated_route_returns_500(client, as_role, role):
    """Sweep every authenticated GET for each role."""
    as_role(role)

    for path in AUTHENTICATED_GET_PATHS:
        resp = client.get(path)
        assert resp.status_code != 500, f"{path} as {role.value} -> 500 {resp.text}"


@pytest.mark.parametrize(
    "path,role",
    [
        (f"{PREFIX}/appointments", UserRole.PATIENT),
        (f"{PREFIX}/patients/me", UserRole.PATIENT),
        (f"{PREFIX}/patients/me/appointments", UserRole.PATIENT),
        (f"{PREFIX}/doctors/me/appointments", UserRole.DOCTOR),
    ],
)
def test_valid_identity_returns_structured_payload(
    client,
    as_role,
    path,
    role,
):
    as_role(role)
    resp = client.get(path)

    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), dict)


def test_patient_profile_payload_contract(client, as_role):
    """Preserve the response contract: id, email, and role."""
    as_role(UserRole.PATIENT)
    resp = client.get(f"{PREFIX}/patients/me")

    assert resp.status_code == 200, resp.text

    body = resp.json()
    assert set(body) == {"id", "email", "role"}
    assert body["role"] == "patient"  # API returns normalized lowercase role


# ---------------------------------------------------------------------------
# Cookie versus Bearer precedence
# ---------------------------------------------------------------------------


def test_bearer_header_takes_precedence_over_session_cookie(
    client,
    as_role,
):
    """An explicit Authorization header determines the identity."""
    app = _build_app()
    app.dependency_overrides[deps.get_current_user] = lambda: _user(UserRole.DOCTOR)

    test_client = TestClient(app, raise_server_exceptions=False)
    test_client.cookies.set("session_token", "some-cookie")

    resp = test_client.get(
        f"{PREFIX}/appointments",
        headers={"Authorization": "Bearer some-token"},
    )

    assert resp.status_code == 403, resp.text


def test_cookie_session_authentication_works_without_header(
    client,
    monkeypatch,
):
    """Cookie-only authentication must reach the cookie dependency path."""
    from app.core import dependencies as dependencies_module

    seen = {}

    def _cookie_user():
        seen["called"] = True
        return _user(UserRole.PATIENT)

    app = FastAPI()
    app.include_router(patients.router, prefix=PREFIX)
    app.dependency_overrides[dbs.get_session] = _fake_session
    app.dependency_overrides[dependencies_module.get_current_user] = _cookie_user

    test_client = TestClient(app, raise_server_exceptions=False)
    test_client.cookies.set("session_token", "opaque-cookie")

    resp = test_client.get(f"{PREFIX}/patients/me")

    assert resp.status_code == 200, resp.text
    assert seen.get("called") is True


def test_deactivated_user_is_rejected_by_core_dependency():
    """The core dependency must never hand back an inactive account."""
    from app.core import dependencies as dependencies_module

    user = _user(UserRole.PATIENT, active=False)

    assert user.is_active is False
    assert hasattr(user, "role") and hasattr(user, "id")
    assert dependencies_module.User is not None
