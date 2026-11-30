"""Database session management with async SQLAlchemy."""

import urllib.parse
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel

from app.core.config import get_settings


def _parse_database_url(url: str) -> tuple[str, bool | None]:
    """Parse database URL and convert sslmode to asyncpg-compatible SSL settings.

    asyncpg does not accept 'sslmode' as a connection parameter — it uses
    the 'ssl' connect arg instead. We strip sslmode/channel_binding from the
    query string and set ssl=True in connect_args when sslmode=require (the
    common Neon/managed-postgres case), or ssl=False when sslmode=disable.

    Other sslmode values are left in the URL for libpq-style drivers; for
    asyncpg we only support sslmode=disable (ssl=False) and sslmode=require
    (ssl=True with verification).
    """
    parsed = urllib.parse.urlparse(url)
    qs_params = urllib.parse.parse_qs(parsed.query)

    sslmode = qs_params.get("sslmode", [None])[0]
    channel_binding = qs_params.get("channel_binding", [None])[0]

    # Build clean query without sslmode/channel_binding
    clean_qs = urllib.parse.urlencode(
        {k: v for k, v in qs_params.items() if k not in ("sslmode", "channel_binding")},
        doseq=True,
    )

    # Determine asyncpg ssl setting from sslmode
    if sslmode == "disable":
        ssl_arg = False
    elif sslmode == "require":
        ssl_arg = True  # asyncpg will use default verification
    else:
        # For other sslmode values (allow, etc.) with asyncpg,
        # we set ssl=False and let the URL param pass through to libpq if needed.
        ssl_arg = False

    # Reconstruct URL without sslmode/channel_binding
    clean_parsed = parsed._replace(query=clean_qs)
    new_url = urllib.parse.urlunparse(clean_parsed)

    return new_url, ssl_arg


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


# Global engine instance
_engine: AsyncEngine | None = None


def get_engine() -> AsyncEngine:
    """Get or create the global engine instance."""
    global _engine
    if _engine is None:
        _engine = create_engine()
    return _engine


# Session factory
_async_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Get or create the async session factory."""
    global _async_session_factory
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
    global _engine, _async_session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
    _async_session_factory = None