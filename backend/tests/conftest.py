"""Test configuration and fixtures.

Importers/callers:
- tests/unit/test_appointment_endpoints.py (requires db_session fixture)
- tests/unit/test_appointment_service.py (unit tests)
- tests/unit/test_timezone_conversions.py (unit tests)
- tests/unit/test_db_safety.py (unit tests)
- tests/unit/test_alembic_env.py (unit tests)
- tests/unit/test_seed_doctors.py (unit tests)
- tests/unit/test_auth_service_doctors.py (unit tests)
- tests/integration/conftest.py (imports integration_db_url, integration_db_version)
- tests/integration/test_auth_integration.py (uses integration fixtures)
- tests/integration/test_overlap_constraint.py (uses integration fixtures)

Affected API:
- Adds db_session fixture for unit tests (in-memory SQLite)
- Preserves existing integration_db_url and integration_db_version fixtures

User instruction: Add db_session fixture for unit tests to run against in-memory SQLite
"""

import asyncio
from typing import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy import StaticPool
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.core.config import Settings
from tests.db_safety import get_test_database_url, validate_pg_version


# Import all application models before create_all() so that
# SQLModel.metadata.tables is populated with every __tablename__-defined model.
# This must happen before SQLModel.metadata.create_all() below,
# otherwise metadata.tables is empty and no application tables are created.
from app.models import __init__ as models_init  # noqa: F401  register models


# --- Unit test database (in-memory SQLite) ---

@pytest_asyncio.fixture(scope="function")
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an in-memory SQLite session for unit tests.

    Creates tables on demand and drops them after each test.
    """
    # Use in-memory SQLite for fast unit tests
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # Create all tables
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        yield session

    await engine.dispose()


# --- Integration test database (PostgreSQL) ---

@pytest.fixture(scope="session")
def integration_db_url() -> str:
    """Provide the integration test database URL, validated at fixture setup time.

    This fixture ensures the URL is only resolved when integration tests actually run,
    not at module import time, allowing unit tests to be collected without credentials.
    """
    return get_test_database_url()


@pytest.fixture(scope="session")
def integration_db_version(integration_db_url: str) -> int:
    """Validate PostgreSQL server version is 17 before integration tests proceed.

    Creates a temporary async engine, queries version(), and validates the major version.
    """
    import re
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy import text

    async def _validate() -> int:
        engine = create_async_engine(integration_db_url, pool_pre_ping=True)
        try:
            async with engine.connect() as conn:
                result = await conn.execute(text("SELECT version()"))
                version_string = result.scalar()
                match = re.search(r"PostgreSQL\s+(\d+)", version_string or "")
                if not match:
                    raise RuntimeError(f"Could not parse PostgreSQL version from: {version_string}")
                major_version = int(match.group(1))
                if major_version != 17:
                    raise RuntimeError(f"Expected PostgreSQL 17, got version {major_version}: {version_string}")
                return major_version
        finally:
            await engine.dispose()

    return asyncio.run(_validate())