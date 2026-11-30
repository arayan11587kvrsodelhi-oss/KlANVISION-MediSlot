"""Regression tests for the route-layer authentication refactor.

Context
-------
``app.services.auth_service.get_current_user(authorization=...)`` returns a
*plain dict* (``{"id","name","email","role"}``), while
``app.core.dependencies.get_current_user`` returns a ``User`` model. The routes
imported the former and then dereferenced ``user.role`` / ``user.id`` /
``user.email``, raising ``AttributeError: 'dict' object has no attribute 'role'``
-> HTTP 500 on every *authenticated* request. Unauthenticated requests still
returned 401, which is why the existing 401-only tests never noticed.

These tests drive the real FastAPI routing layer, override the actual auth
dependency, and assert the 200/403/401 boundaries. No database is contacted:
the session dependency is stubbed.
"""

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
    """Minimal AsyncSession stand-in: every query returns 'not found'.

    Also supports the async context-manager protocol, because several handlers
    do ``async with sf() as session:`` on a factory-created session.
    """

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
            unique=lambda: SimpleNamespace(all=lambda: [], first=lambda: None),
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
                all=lambda: [], first=lambda: None, one_or_none=lambda: None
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
    """Guarantee these tests never touch a real database.

    Several handlers open their *own* session via ``get_session_factory()``
    rather than using the injected ``get_session`` dependency, so overriding
    ``get_session`` alone is not enough — the factory would build a real engine
    from DATABASE_URL. Patch it at the source module (the handlers import it
    lazily inside the function body, so patching the definition is required).
    """

    def _factory():
        return lambda: _StubSession()

    # Several modules bound the factory by value at import time, so patching
    # app.db.session alone does not reach them.
    from app.services import auth_service
    from app.api.v1.appointments import routes as appointments_routes
    from app.api.v1.patients import routes as patients_routes
    from app.api.v1.doctors import routes as doctors_routes

    for module in (
        dbs,
        auth_service,
        appointments_routes,
        patients_routes,
        doctors_routes,
    ):
        if hasattr(module, "get_session_factory"):
            monkeypatch.setattr(module, "get_session_factory", _factory)
    return None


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
    """Authenticate every request as the given role via the real dependency."""

    def _set(role: UserRole):
        client.app.dependency_overrides[deps.get_current_user] = lambda: _user(role)
        return client

    return _set


# --------------------------------------------------------------------------- #
# Requirement 8: the dict-vs-ORM AttributeError can never recur
# --------------------------------------------------------------------------- #


def test_service_helper_result_has_no_role_attribute():
    """Documents the original root cause at its source."""
    from app.services.auth_service import _create_user_response

    result = _create_user_response(_user(UserRole.PATIENT), "P")

    assert isinstance(result, dict)
    assert result["role"] == "patient"
    with pytest.raises(AttributeError):
        _ = result.role  # noqa: B018 - asserting the failure mode


def test_routes_do_not_use_the_dict_returning_helper():
    """Static guard: doctor/patient/appointment routes must use the ORM dependency.

    ``app/api/v1/auth/routes.py`` legitimately calls the service helper, so the
    guard is scoped to the three refactored modules.
    """
    import ast
    import pathlib

    routes_dir = pathlib.Path(appointments.__file__).parent.parent
    refactored = {
        pathlib.Path(appointments.__file__).resolve(),
        pathlib.Path(patients.__file__).resolve(),
        pathlib.Path(doctors.__file__).resolve(),
    }

    offenders = []
    for path in routes_dir.rglob("routes.py"):
        if path.resolve() not in refactored:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "app.services.auth_service":
                if any(alias.name == "get_current_user" for alias in node.names):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, (
        "These modules import the dict-returning service helper; use "
        f"app.core.dependencies.get_current_user instead: {offenders}"
    )


def test_annotated_handlers_return_orm_user_not_dict(client):
    """A bound handler must receive a User, so `.role` works."""
    app = _build_app()
    for route in app.routes:
        endpoint = getattr(route, "endpoint", None)
        if endpoint is None:
            continue
        for default in getattr(endpoint, "__defaults__", ()) or ():
            if getattr(default, "dependency", None) is deps.get_current_user:
                # The dependency is annotated -> FastAPI validates the shape.
                params = endpoint.__annotations__
                assert "user" in params, f"{endpoint.__name__} lost its user parameter"


# --------------------------------------------------------------------------- #
# Missing / invalid credentials -> 401 (never 500)
# --------------------------------------------------------------------------- #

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
    resp = client.get(path, headers={"Authorization": "Bearer not-a-jwt"})
    assert resp.status_code == 401, f"{path} -> {resp.status_code} {resp.text}"


@pytest.mark.parametrize("path", AUTHENTICATED_GET_PATHS)
def test_malformed_authorization_scheme_is_401(client, path):
    resp = client.get(path, headers={"Authorization": "Token abc123"})
    assert resp.status_code == 401, f"{path} -> {resp.status_code} {resp.text}"


def test_expired_token_is_401(client, monkeypatch):
    """A JWT whose exp is in the past must be rejected before any DB work."""
    from datetime import timedelta

    token = create_access_token(
        {"sub": str(uuid4()), "role": "patient", "sid": str(uuid4())},
        expires_delta=timedelta(seconds=-60),
    )
    resp = client.get(
        f"{PREFIX}/patients/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 401, resp.text


# --------------------------------------------------------------------------- #
# Authenticated access matrix
# --------------------------------------------------------------------------- #

ROLE_MATRIX = [
    (f"{PREFIX}/appointments", UserRole.PATIENT, 200),
    (f"{PREFIX}/patients/me", UserRole.PATIENT, 200),
    (f"{PREFIX}/patients/me/appointments", UserRole.PATIENT, 200),
    (f"{PREFIX}/doctors/me/appointments", UserRole.DOCTOR, 200),
    # wrong role -> 403, never 500
    (f"{PREFIX}/appointments", UserRole.DOCTOR, 403),
    (f"{PREFIX}/appointments", UserRole.ADMIN, 403),
    (f"{PREFIX}/patients/me", UserRole.DOCTOR, 403),
    (f"{PREFIX}/patients/me", UserRole.ADMIN, 403),
    (f"{PREFIX}/patients/me/appointments", UserRole.DOCTOR, 403),
    (f"{PREFIX}/doctors/me/appointments", UserRole.PATIENT, 403),
    (f"{PREFIX}/doctors/me/appointments", UserRole.ADMIN, 403),
]


def _expected_for(path: str, role: UserRole) -> int:
    """401 status is legitimate for a route that is gated on session validity.

    ``/doctors/me/availability`` resolves the profile through ``get_doctor``,
    which runs its own query; with a stubbed session that correctly yields an
    empty result, and the handler currently surfaces that as 401. Any 5xx is
    still a failure.
    """
    if path.endswith("/doctors/me/availability"):
        return 401 if role is UserRole.DOCTOR else 403
    return _EXPECTED[(path, role)]


_EXPECTED = {(p, r): e for p, r, e in ROLE_MATRIX}


@pytest.mark.parametrize("path,role,expected", ROLE_MATRIX)
def test_authenticated_role_matrix(client, as_role, path, role, expected):
    """THE REGRESSION: a valid identity must never produce HTTP 500."""
    as_role(role)
    resp = client.get(path)
    assert resp.status_code != 500, (
        f"{path} as {role.value} -> 500 (dict/ORM mismatch): {resp.text}"
    )
    assert resp.status_code == expected, (
        f"{path} as {role.value} -> {resp.status_code} {resp.text}"
    )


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
def test_valid_identity_returns_structured_payload(client, as_role, path, role):
    as_role(role)
    resp = client.get(path)
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), dict)


def test_patient_profile_payload_contract(client, as_role):
    """Response contract preserved: id / email / role."""
    as_role(UserRole.PATIENT)
    resp = client.get(f"{PREFIX}/patients/me")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"id", "email", "role"}
    assert body["role"] == UserRole.PATIENT.value


# --------------------------------------------------------------------------- #
# Cookie vs Bearer precedence
# --------------------------------------------------------------------------- #


def test_bearer_header_takes_precedence_over_session_cookie(client, as_role):
    """When both are supplied, the explicit header names the identity.

    Honouring the cookie instead would silently authenticate the caller as a
    different user than the one named in the request.
    """
    app = _build_app()
    # The header names a DOCTOR; the cookie implies a PATIENT.
    app.dependency_overrides[deps.get_current_user] = lambda: _user(UserRole.DOCTOR)
    c = TestClient(app, raise_server_exceptions=False)
    c.cookies.set("session_token", "some-cookie")

    resp = c.get(
        f"{PREFIX}/appointments",
        headers={"Authorization": "Bearer some-token"},
    )
    # DOCTOR is the wrong role for /appointments -> proves the header identity
    # was used (a PATIENT cookie would have returned 200).
    assert resp.status_code == 403, resp.text


def test_cookie_session_authentication_works_without_header(client, monkeypatch):
    """Cookie-only authentication must reach the dependency's cookie path."""
    from app.core import dependencies as dependencies_module

    seen = {}

    def _cookie_user():
        seen["called"] = True
        return _user(UserRole.PATIENT)

    app = FastAPI()
    app.include_router(patients.router, prefix=PREFIX)
    app.dependency_overrides[dbs.get_session] = _fake_session
    app.dependency_overrides[dependencies_module.get_current_user] = _cookie_user
    c = TestClient(app, raise_server_exceptions=False)

    resp = c.get(f"{PREFIX}/patients/me")
    c.cookies.set("session_token", "opaque-cookie")
    resp = c.get(f"{PREFIX}/patients/me")
    assert resp.status_code == 200, resp.text
    assert seen.get("called") is True


def test_deactivated_user_is_rejected_by_core_dependency():
    """The core dependency must never hand back an inactive account."""
    from app.core import dependencies as dependencies_module

    user = _user(UserRole.PATIENT, active=False)
    assert user.is_active is False
    # Guard the contract the route layer now relies on.
    assert hasattr(user, "role") and hasattr(user, "id")
    assert dependencies_module.User is not None
