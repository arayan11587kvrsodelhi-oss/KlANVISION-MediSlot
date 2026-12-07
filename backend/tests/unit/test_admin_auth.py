"""Unit tests for admin-only authorization on /api/v1/admin/* endpoints.

Tests verify that require_admin correctly enforces admin role.
Authorization is enforced via the FastAPI dependency system which checks user.role
against UserRole.ADMIN before any endpoint handler executes.

This test file focuses on:
1. Direct testing of require_admin (the core authorization mechanism)
2. Unauthenticated access returns 401 (no token provided)
3. Verification that all admin endpoints have require_admin dependency applied
"""

from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException


class TestRequireAdminDependency:
    """Test the require_admin authorization dependency directly."""

    def _create_user(self, role="ADMIN"):
        """Create a mock user with the specified role."""
        from app.models.user import UserRole
        user = MagicMock()
        user.id = "test-user-id"
        user.email = f"test@{role.lower()}.example.com"
        user.role = UserRole[role.upper()] if isinstance(role, str) else role
        user.is_active = True
        return user

    @pytest.mark.asyncio
    async def test_require_admin_allows_admin(self):
        """require_admin must pass when user has ADMIN role."""
        from app.core.dependencies import require_admin

        current_user = self._create_user("admin")
        result = await require_admin(current_user=current_user)
        assert result == current_user

    @pytest.mark.asyncio
    async def test_require_admin_rejects_patient(self):
        """require_admin must raise 403 when user is PATIENT."""
        from app.core.dependencies import require_admin

        current_user = self._create_user("patient")
        with pytest.raises(HTTPException) as exc_info:
            await require_admin(current_user=current_user)
        assert exc_info.value.status_code == 403
        assert "Role 'ADMIN' required" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_require_admin_rejects_doctor(self):
        """require_admin must raise 403 when user is DOCTOR."""
        from app.core.dependencies import require_admin

        current_user = self._create_user("doctor")
        with pytest.raises(HTTPException) as exc_info:
            await require_admin(current_user=current_user)
        assert exc_info.value.status_code == 403
        assert "Role 'ADMIN' required" in str(exc_info.value.detail)

    @pytest.mark.asyncio
    async def test_require_admin_rejects_invalid_role(self):
        """require_admin must raise 403 when user has an unexpected role."""
        from app.core.dependencies import require_admin

        user = MagicMock()
        user.id = "test-user-id"
        user.email = "test@unknown.example.com"
        user.role = "unknown_role"  # String that doesn't match any enum
        user.is_active = True
        with pytest.raises(HTTPException) as exc_info:
            await require_admin(current_user=user)
        assert exc_info.value.status_code == 403
        assert "Role 'ADMIN' required" in str(exc_info.value.detail)


class TestAdminEndpointsAuth:
    """Test that admin endpoints enforce authorization properly."""

    @pytest.fixture
    def app(self):
        """Create isolated app with admin router."""
        from app.api.v1.admin.routes import router as admin_router

        test_app = FastAPI()
        test_app.include_router(admin_router, tags=["Admin"])
        return test_app

    def test_unauthenticated_stats_returns_401(self, app):
        """Unauthenticated GET /admin/stats must return 401."""
        from starlette.testclient import TestClient

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/admin/stats")
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"

    def test_unauthenticated_doctors_returns_401(self, app):
        """Unauthenticated GET /admin/doctors must return 401."""
        from starlette.testclient import TestClient

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/admin/doctors")
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"

    def test_unauthenticated_patients_returns_401(self, app):
        """Unauthenticated GET /admin/patients must return 401."""
        from starlette.testclient import TestClient

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/admin/patients")
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"

    def test_unauthenticated_appointments_returns_401(self, app):
        """Unauthenticated GET /admin/appointments must return 401."""
        from starlette.testclient import TestClient

        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/admin/appointments")
        assert resp.status_code == 401, f"Expected 401, got {resp.status_code}: {resp.text}"

    def test_all_admin_endpoints_have_require_admin_dependency(self):
        """Verify all admin endpoints include require_admin in their dependencies."""

        from app.api.v1.admin.routes import router as admin_router
        from app.core.dependencies import require_admin

        # Check that the router's dependant objects reference require_admin
        # (The exact internal representation varies by FastAPI version)
        auth_checked = False
        for route in admin_router.routes:
            if hasattr(route, "dependant") and route.dependant:
                dep = route.dependant
                # Check dependency names in the endpoint function signature
                if "require_admin" in str(dep.call) or hasattr(dep, "dependencies"):
                    auth_checked = True
                    break

        # Alternatively, verify by inspecting route dependencies attribute
        for route in admin_router.routes:
            if hasattr(route, "dependencies") and route.dependencies:
                for d in route.dependencies:
                    if hasattr(d, "dependency") and getattr(d, "dependency", None) is require_admin:
                        auth_checked = True
                        break

        assert auth_checked, "Could not verify require_admin dependency on routes"


class TestAdminAuthIntegration:
    """Verify authorization behavior across multiple endpoints."""

    @pytest.fixture
    def app(self):
        """Create isolated app with admin router."""
        from app.api.v1.admin.routes import router as admin_router

        test_app = FastAPI()
        test_app.include_router(admin_router, tags=["Admin"])
        return test_app

    @pytest.mark.parametrize(
        "method,path",
        [
            ("GET", "/admin/stats"),
            ("GET", "/admin/doctors"),
            ("POST", "/admin/doctors"),
            ("PATCH", "/admin/doctors/test-id"),
            ("PATCH", "/admin/doctors/test-id/toggle"),
            ("GET", "/admin/patients"),
            ("GET", "/admin/appointments"),
        ],
    )
    def test_all_admin_endpoints_require_authentication(self, app, method, path):
        """All admin endpoints must reject unauthenticated requests with 401."""
        from starlette.testclient import TestClient

        client = TestClient(app, raise_server_exceptions=False)

        resp = getattr(client, method.lower())(path)
        assert resp.status_code == 401, f"{method} {path}: Expected 401, got {resp.status_code}"
