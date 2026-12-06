"""Database session management with async SQLAlchemy."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel import SQLModel

from app.core.config import get_settings
from app.core.safety import _parse_database_url as _parse_shared_database_url


def _parse_database_url(url: str) -> tuple[str, bool | None]:
    """Apply the shared, validated asyncpg connection policy to the runtime URL.

    This is the single policy for every asyncpg connection path (runtime,
    integration tests, and Alembic). It is delegated to
    ``app.core.safety._parse_database_url`` so the parsing logic is not
    duplicated and cannot drift from the validated test/Alembic behaviour.

    Query parameters that could rewrite the destination, credentials, or TLS
    material (``host``, ``port``, ``user``, ``password``, ``database``,
    ``passfile``, ``service``, ``servicefile``, ``target_session_attrs``,
    ``ssl*`` and friends) are rejected before the engine is created. Only
    approved compatibility options (``channel_binding``) are accepted, and
    they are stripped before asyncpg sees them.

    Supported modes and the resulting asyncpg ``ssl`` connect argument:

    - ``sslmode=require`` -> ``ssl=True``. asyncpg turns ``True`` into
      ``ssl.create_default_context()`` and ``SSLMode.verify_full``, so the
      server certificate chain and hostname are verified.
    - ``sslmode=disable`` -> ``ssl=False`` (explicit, unencrypted).
    - no ``sslmode`` -> ``ssl=False`` (legacy local development URLs).
    - Other values -> ``DatabaseSafetyError``. Unsupported modes fail closed
      and are never silently downgraded to ``ssl=False``.
    """
    return _parse_shared_database_url(url)


def create_engine() -> AsyncEngine:
    """Create async SQLAlchemy engine."""
    settings = get_settings()
    clean_url, ssl_arg = _parse_database_url(settings.database_url_async)

    connect_kwargs = {}
    if ssl_arg is not None:
        connect_kwargs["ssl"] = ssl_arg

    return create_async_engine(
        clean_url,
        echo=settings.DEBUG,
        pool_size=settings.DATABASE_POOL_SIZE,
        max_overflow=settings.DATABASE_MAX_OVERFLOW,
        pool_timeout=settings.DATABASE_POOL_TIMEOUT,
        pool_recycle=settings.DATABASE_POOL_RECYCLE,
        pool_pre_ping=True,
        connect_args=connect_kwargs,
    )


# Module-level singletons: intentionally shared across application dependencies.
_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """Get or create the global engine instance."""
    global _engine  # noqa: PLW0603
    if _engine is None:
        _engine = create_engine()
    return _engine


_async_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Get or create the async session factory."""
    global _async_session_factory  # noqa: PLW0603
    if _async_session_factory is None:
        _async_session_factory = async_sessionmaker(
            get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _async_session_factory


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Dependency for FastAPI to get database session."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


@asynccontextmanager
async def get_session_context() -> AsyncGenerator[AsyncSession, None]:
    """Context manager for getting a session outside of FastAPI dependency injection."""
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db() -> None:
    """Initialize database - create all tables."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def close_db() -> None:
    """Close database connections."""
    global _engine, _async_session_factory  # noqa: PLW0603

    if _engine is not None:
        await _engine.dispose()
        _engine = None

    _async_session_factory = None
