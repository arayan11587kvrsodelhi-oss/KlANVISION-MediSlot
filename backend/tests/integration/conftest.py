
"""Shared fixtures for integration tests.

Importers:
- tests/integration/test_auth_integration.py
- tests/integration/test_overlap_constraint.py
- tests/integration/test_admin_auth.py

Centralizes integration database configuration and PostgreSQL version
validation while keeping database access out of test collection.
"""

import uuid
from datetime import date

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.db.session as db_module

from app.api.v1.admin.routes import router as admin_router
from app.core.config import get_settings
from tests.db_safety import (
    get_test_database_url,
    validate_disposable_confirmation,
    validate_pg_version,
    _parse_database_url,
)


@pytest.fixture(scope="session")
def integration_test_app() -> FastAPI:
    """FastAPI app with admin router."""
    test_app = FastAPI()
    api_prefix = get_settings().API_PREFIX
    test_app.include_router(
        admin_router,
        prefix=api_prefix,
        tags=["Admin"],
    )
    return test_app


@pytest_asyncio.fixture
async def integration_client(integration_test_app: FastAPI):
    """Client without authentication credentials."""
    async with AsyncClient(
        transport=ASGITransport(app=integration_test_app),
        base_url="http://test",
    ) as client:
        client.cookies.clear()
        yield client


@pytest.fixture
def integration_db_url() -> str:
    """Resolve the disposable integration database URL."""
    return get_test_database_url()



@pytest_asyncio.fixture(scope="function", loop_scope="function")
async def integration_engine(integration_db_url: str):
    """Temporarily route application services to the disposable test database."""
    validate_disposable_confirmation()

    clean_url, ssl_arg = _parse_database_url(integration_db_url)

    engine = create_async_engine(
        clean_url,
        echo=False,
        pool_pre_ping=False,
        connect_args={"ssl": ssl_arg} if ssl_arg is not None else {},
    )

    # Preserve any engine initialized by other application/test setup.
    previous_engine = db_module._engine
    previous_factory = db_module._async_session_factory

    try:
        # Verify the integration database before exposing it to application code.
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT version()"))
            validate_pg_version(result.scalar_one())

        # Route application services to the validated integration database.
        db_module._engine = engine
        db_module._async_session_factory = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )

        yield engine

    finally:
        # Restore the original application database references.
        if db_module._engine is engine:
            db_module._engine = previous_engine
            db_module._async_session_factory = previous_factory

        # Dispose only the temporary integration engine.
        await engine.dispose()



@pytest_asyncio.fixture(loop_scope="function")
async def integration_patient_user(integration_engine) -> dict:
    """Create a patient and return an authenticated session token."""
    from app.services.auth_service import register_patient, login

    unique_suffix = uuid.uuid4().hex[:8]
    email = f"test.patient.{unique_suffix}@example.com"
    password = "TestPass123!"

    await register_patient(
        email=email,
        password=password,
        full_name="Test Patient",
        phone="+1555000001",
        age=30,
        gender="Male",
        date_of_birth=date(1996, 1, 1),
    )

    login_result = await login(
        email=email,
        password=password,
    )

    return {
        "email": email,
        "session_token": login_result["access_token"],
        "role": "patient",
    }


@pytest_asyncio.fixture(loop_scope="function")
async def integration_doctor_user(integration_engine) -> dict:
    """Create a doctor and return an authenticated session token."""
    from app.services.auth_service import register_doctor, login

    unique_suffix = uuid.uuid4().hex[:8]
    email = f"test.doctor.{unique_suffix}@example.com"
    password = "TestPass123!"

    await register_doctor(
        email=email,
        password=password,
        full_name="Test Doctor",
        specialization="General Practice",
        phone="+1555000002",
        experience_years=5,
        location="Test Clinic",
    )

    login_result = await login(
        email=email,
        password=password,
    )

    return {
        "email": email,
        "session_token": login_result["access_token"],
        "role": "doctor",
    }


@pytest_asyncio.fixture(loop_scope="function")
async def integration_admin_user(integration_engine) -> dict:
    """Create an admin and return an authenticated session token."""
    from app.core.security import hash_password
    from app.services.auth_service import login

    unique_suffix = uuid.uuid4().hex[:8]
    email = f"test.admin.{unique_suffix}@example.com"
    password = "TestPass123!"

    user_id = uuid.uuid4()

    async with integration_engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO users (
                    id,
                    created_at,
                    updated_at,
                    email,
                    password_hash,
                    role,
                    is_active
                )
                VALUES (
                    :id,
                    NOW(),
                    NOW(),
                    :email,
                    :password_hash,
                    :role,
                    TRUE
                )
                """
            ),
            {
                "id": user_id,
                "email": email,
                "password_hash": hash_password(password),
                "role": "admin",
            },
        )

    login_result = await login(
        email=email,
        password=password,
    )

    return {
        "email": email,
        "session_token": login_result["access_token"],
        "role": "admin",
    }


@pytest_asyncio.fixture(loop_scope="function")
async def db_session(integration_engine):
    """Provide an isolated transactional session for an integration test.

    The outer transaction is rolled back after the session closes.
    No schema changes or table drops are performed.
    """
    async with integration_engine.connect() as conn:
        outer_transaction = await conn.begin()

        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )

        try:
            yield session
        finally:
            await session.close()

            if outer_transaction.is_active:
                await outer_transaction.rollback()
