
"""Integration tests for admin-only authorization on /api/v1/admin/* endpoints."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient


@pytest_asyncio.fixture
async def unauthenticated_client(integration_test_app):
    """Create a client without authentication cookies."""
    transport = ASGITransport(app=integration_test_app)

    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        client.cookies.clear()
        yield client


@pytest_asyncio.fixture
async def auth_client(integration_test_app):
    """Create a clean client for authenticated requests."""
    transport = ASGITransport(app=integration_test_app)

    async with AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        yield client


class TestAdminAuth:
    """Prove that admin endpoints enforce server-side authorization."""

    ADMIN_READ_ENDPOINTS = [
        ("GET", "/api/v1/admin/stats"),
        ("GET", "/api/v1/admin/doctors"),
        ("GET", "/api/v1/admin/patients"),
        ("GET", "/api/v1/admin/appointments"),
    ]

    @pytest.mark.asyncio
    async def test_unauthenticated_cannot_access_admin_endpoints(
        self, unauthenticated_client
    ):
        """Unauthenticated users must receive 401 on admin endpoints."""

        endpoints = self.ADMIN_READ_ENDPOINTS + [
            ("POST", "/api/v1/admin/doctors"),
            ("PATCH", "/api/v1/admin/doctors/dummy-id"),
            ("PATCH", "/api/v1/admin/doctors/dummy-id/toggle"),
        ]

        for method, path in endpoints:
            response = await unauthenticated_client.request(method, path)

            assert response.status_code == 401, (
                f"Expected 401 for {method} {path}, "
                f"got {response.status_code}. Body: {response.text}"
            )

    @pytest.mark.asyncio
    async def test_patients_cannot_access_admin_endpoints(
        self,
        auth_client,
        integration_patient_user,
    ):
        """Patients must receive 403 on admin endpoints."""

        headers = {
            "Authorization": (
                f"Bearer {integration_patient_user['session_token']}"
            )
        }

        for method, path in self.ADMIN_READ_ENDPOINTS:
            response = await auth_client.request(
                method,
                path,
                headers=headers,
            )

            assert response.status_code == 403, (
                f"Expected 403 for patient accessing {method} {path}, "
                f"got {response.status_code}. Body: {response.text}"
            )

    @pytest.mark.asyncio
    async def test_doctors_cannot_access_admin_endpoints(
        self,
        auth_client,
        integration_doctor_user,
    ):
        """Doctors must receive 403 on admin endpoints."""

        headers = {
            "Authorization": (
                f"Bearer {integration_doctor_user['session_token']}"
            )
        }

        for method, path in self.ADMIN_READ_ENDPOINTS:
            response = await auth_client.request(
                method,
                path,
                headers=headers,
            )

            assert response.status_code == 403, (
                f"Expected 403 for doctor accessing {method} {path}, "
                f"got {response.status_code}. Body: {response.text}"
            )

    @pytest.mark.asyncio
    async def test_admin_can_access_authorized_operations(
        self,
        auth_client,
        integration_admin_user,
    ):
        """Admins must receive 200 on authorized admin read endpoints."""

        headers = {
            "Authorization": (
                f"Bearer {integration_admin_user['session_token']}"
            )
        }

        for method, path in self.ADMIN_READ_ENDPOINTS:
            response = await auth_client.request(
                method,
                path,
                headers=headers,
            )

            assert response.status_code == 200, (
                f"Expected 200 for admin accessing {method} {path}, "
                f"got {response.status_code}. Body: {response.text}"
            )
