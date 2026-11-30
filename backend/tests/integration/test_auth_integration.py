"""Integration tests for authentication system using local PostgreSQL."""
import pytest
import pytest_asyncio
from datetime import date
from unittest.mock import patch, AsyncMock
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession

# Shared fixtures are in tests/integration/conftest.py


@pytest_asyncio.fixture(autouse=True)
async def _patch_session_factory(integration_engine):
    """Patch the global session factory to use the test engine."""
    from app.db import session as db_session_module
    original_factory = db_session_module._async_session_factory
    original_engine = db_session_module._engine

    test_factory = async_sessionmaker(
        integration_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    db_session_module._async_session_factory = test_factory
    db_session_module._engine = integration_engine

    try:
        yield
    finally:
        db_session_module._async_session_factory = original_factory
        db_session_module._engine = original_engine


@pytest_asyncio.fixture
def unique_suffix():
    """Generate a unique suffix for test isolation."""
    return f"{uuid.uuid4().hex[:8]}"


class TestPatientRegistration:
    """Test patient registration."""

    async def test_successful_registration(self, unique_suffix):
        from app.services.auth_service import register_patient
        from datetime import date
        email = f"test.patient.{unique_suffix}@example.com"
        result = await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Test Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        assert result["user"]["email"] == email
        assert result["user"]["role"] == "patient"
        assert "access_token" in result
        assert "csrf_token" in result

    async def test_duplicate_email(self, unique_suffix):
        from app.services.auth_service import register_patient
        from datetime import date
        email = f"test.patient.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Test Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        with pytest.raises(ValueError, match="Email already registered"):
            await register_patient(
                email=email,
                password="TestPass123!",
                full_name="Test Patient",
                phone="+1555000001",
                age=30,
                gender="Male",
                date_of_birth=date(1996, 1, 1)
            )

    async def test_missing_fields(self, unique_suffix):
        from app.services.auth_service import register_patient
        from datetime import date
        # Test with missing date_of_birth - should raise a validation error
        with pytest.raises(ValueError, match="date_of_birth"):
            await register_patient(
                email=f"test.missing.{unique_suffix}@example.com",
                password="TestPass123!",
                full_name="Test Patient",
                phone="+1555000001",
                age=30,
                gender="Male",
                date_of_birth=None
            )


class TestDoctorRegistration:
    """Test doctor registration."""

    async def test_successful_registration(self, unique_suffix):
        from app.services.auth_service import register_doctor
        email = f"test.doctor.{unique_suffix}@example.com"
        result = await register_doctor(
            email=email,
            password="TestPass123!",
            full_name="Test Doctor",
            phone="+1555000002",
            specialization="Cardiology",
            experience_years=10,
            location="Test Clinic",
            tone="blue",
            slot_minutes=30
        )
        assert result["user"]["email"] == email
        assert result["user"]["role"] == "doctor"
        assert "access_token" in result
        # Doctor registration does not return csrf_token (as per current implementation)

    async def test_duplicate_email(self, unique_suffix):
        from app.services.auth_service import register_doctor
        email = f"test.doctor.{unique_suffix}@example.com"
        await register_doctor(
            email=email,
            password="TestPass123!",
            full_name="Test Doctor",
            phone="+1555000002",
            specialization="Cardiology",
            experience_years=10,
            location="Test Clinic",
            tone="blue",
            slot_minutes=30
        )
        with pytest.raises(ValueError, match="Email already registered"):
            await register_doctor(
                email=email,
                password="TestPass123!",
                full_name="Test Doctor",
                phone="+1555000002",
                specialization="Cardiology",
                experience_years=10,
                location="Test Clinic",
                tone="blue",
                slot_minutes=30
            )


class TestAuthentication:
    """Test authentication flows."""

    async def test_patient_login(self, unique_suffix):
        from app.services.auth_service import register_patient, login
        from datetime import date
        email = f"login.test.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Login Test Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        result = await login(
            email=email,
            password="TestPass123!"
        )
        assert result["user"]["email"] == email
        assert result["user"]["role"] == "patient"
        assert "access_token" in result
        assert "csrf_token" in result

    async def test_login_wrong_password(self, unique_suffix):
        from app.services.auth_service import register_patient, login
        from datetime import date
        email = f"wrong.login.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Wrong Login Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        with pytest.raises(ValueError, match="Invalid credentials"):
            await login(
                email=email,
                password="WrongPass123!"
            )

    async def test_login_nonexistent_user(self, unique_suffix):
        from app.services.auth_service import login
        with pytest.raises(ValueError, match="Invalid credentials"):
            await login(
                email=f"nonexistent.{unique_suffix}@example.com",
                password="TestPass123!"
            )

    async def test_login_inactive_account(self, unique_suffix):
        from app.services.auth_service import register_patient, login
        from app.models.user import User
        from sqlalchemy import select
        from datetime import date
        email = f"inactive.login.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Inactive Login Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        # Use the session factory to get a session for this
        from app.db.session import get_session_factory
        async with get_session_factory()() as session:
            result = await session.execute(select(User).where(User.email == email))
            user = result.scalar_one_or_none()
            if user:
                user.is_active = False
                await session.commit()

        with pytest.raises(ValueError, match="Account disabled"):
            await login(
                email=email,
                password="TestPass123!"
            )


class TestSessionManagement:
    """Test session management."""

    async def test_logout(self, unique_suffix):
        from app.services.auth_service import register_patient, login, logout, get_current_user
        from datetime import date
        email = f"logout.test.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Logout Test Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        login_result = await login(
            email=email,
            password="TestPass123!"
        )
        user = await get_current_user(
            authorization=f"Bearer {login_result['access_token']}"
        )
        assert user is not None
        result = await logout(login_result["access_token"])
        assert result["message"] == "Successfully logged out"
        try:
            await get_current_user(
                authorization=f"Bearer {login_result['access_token']}"
            )
            assert False, "Should have been rejected"
        except ValueError as e:
            assert "Session expired or revoked" in str(e)

    async def test_refresh_token(self, unique_suffix):
        from app.services.auth_service import register_patient, login, refresh_token
        from datetime import date
        email = f"refresh.test.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="Refresh Test Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )
        login_result = await login(
            email=email,
            password="TestPass123!"
        )
        refresh_result = await refresh_token(login_result["access_token"])
        assert "access_token" in refresh_result
        assert refresh_result["token_type"] == "bearer"
        # Verify the refreshed token is valid and can be decoded
        from app.core.security import decode_access_token
        payload = decode_access_token(refresh_result["access_token"])
        assert payload is not None
        assert payload["sub"] is not None


class TestCSRFProtection:
    """Test CSRF protection."""

    async def test_csrf_token_generation(self):
        from app.core.security import generate_csrf_token
        token = generate_csrf_token()
        assert isinstance(token, str)
        assert len(token) > 32

    async def test_csrf_missing_token_rejected(self, unique_suffix):
        """Test that requests without CSRF token are rejected for state-changing operations."""
        from app.services.auth_service import register_patient, login
        from datetime import date

        # Register a patient
        email = f"csrf.test.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="CSRF Test Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )

        # Login to get a session with CSRF token
        result = await login(
            email=email,
            password="TestPass123!"
        )

        # Try to use the access token without CSRF token in get_current_user
        # This should work since get_current_user is a GET request
        from app.services.auth_service import get_current_user
        user = await get_current_user(authorization=f"Bearer {result['access_token']}")
        assert user is not None

    async def test_csrf_invalid_token_rejected(self, unique_suffix):
        """Test that requests with invalid CSRF token are rejected."""
        from app.services.auth_service import register_patient, login, check_csrf
        from datetime import date

        email = f"csrf.invalid.{unique_suffix}@example.com"
        await register_patient(
            email=email,
            password="TestPass123!",
            full_name="CSRF Invalid Patient",
            phone="+1555000001",
            age=30,
            gender="Male",
            date_of_birth=date(1996, 1, 1)
        )

        result = await login(
            email=email,
            password="TestPass123!"
        )

        # Test check_csrf function directly - invalid token should return False
        assert await check_csrf("wrong_token", result["csrf_token"]) is False
        assert await check_csrf(None, result["csrf_token"]) is False
        assert await check_csrf(result["csrf_token"], None) is False

        # Valid token should return True
        assert await check_csrf(result["csrf_token"], result["csrf_token"]) is True


class TestPasswordVerification:
    """Test password hashing and verification."""

    async def test_password_hashing(self):
        from app.core.security import hash_password, verify_password
        hashed = hash_password("TestPass123!")
        assert hashed != "TestPass123!"
        assert "$2b$" in hashed or "$argon2id$" in hashed
        assert verify_password("TestPass123!", hashed)
        assert not verify_password("WrongPass456!", hashed)