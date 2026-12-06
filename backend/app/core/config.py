"""Application configuration using Pydantic Settings."""

from functools import lru_cache
from typing import Annotated

from pydantic import Field, PostgresDsn, computed_field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class InsecureProductionCookieError(ValueError):
    """Raised when production environment is configured without secure cookies."""

    def __init__(self) -> None:
        super().__init__(
            "COOKIE_SECURE must be True when ENVIRONMENT is production. "
            "Set COOKIE_SECURE=True in your production .env file."
        )


class MissingMigrationDatabaseUrlError(ValueError):
    """Raised when MIGRATION_DATABASE_URL is omitted for Alembic operations."""

    def __init__(self) -> None:
        super().__init__(
            "MIGRATION_DATABASE_URL is required for all non-test "
            "Alembic executions. Set it to the direct PostgreSQL "
            "connection URL. There is no fallback to DATABASE_URL."
        )


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        protected_namespaces=(),
    )

    # Application
    APP_NAME: str = "MediSlot API"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    API_PREFIX: str = "/api/v1"

    # Server
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    # Database
    DATABASE_URL: Annotated[
        PostgresDsn,
        Field(
            description="PostgreSQL runtime connection URL",
        ),
    ]
    MIGRATION_DATABASE_URL: Annotated[
        PostgresDsn | None,
        Field(
            default=None,
            description=(
                "Direct PostgreSQL connection URL required for all non-test Alembic executions"
            ),
        ),
    ] = None

    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_POOL_TIMEOUT: int = 30
    DATABASE_POOL_RECYCLE: int = 1800

    # Security
    # SECRET_KEY must be supplied via the SECRET_KEY environment variable.
    # There is deliberately no hardcoded default: an absent key is a
    # configuration error that should fail loudly, not silently accept a
    # known-weak value.  During unit tests that do not start the full
    # application, patch settings directly rather than relying on a default.
    SECRET_KEY: Annotated[
        str,
        Field(
            min_length=32,
            description="Secret key for JWT/session signing — must be set via environment variable",
        ),
    ]
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    SESSION_COOKIE_NAME: str = "session_token"
    CSRF_COOKIE_NAME: str = "csrf_token"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"

    # Cookie settings
    COOKIE_SECURE: bool = False
    COOKIE_HTTPONLY: bool = True
    COOKIE_SAMESITE: str = "lax"
    COOKIE_DOMAIN: str | None = None

    @model_validator(mode="after")
    def validate_production_cookie_security(self) -> "Settings":
        """Require secure cookies when running in production."""
        if self.ENVIRONMENT.lower() == "production" and not self.COOKIE_SECURE:
            raise InsecureProductionCookieError
        return self

    # CORS
    CORS_ORIGINS: Annotated[
        list[str],
        Field(default_factory=list, description="Allowed CORS origins"),
    ]
    CORS_ALLOW_CREDENTIALS: bool = True

    # Rate limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REQUESTS: int = 100
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    # Email (for password reset)
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_TLS: bool = True
    EMAIL_FROM: str = "noreply@medislot.example"
    EMAIL_FROM_NAME: str = "MediSlot"

    # Frontend URL (for password reset links, etc.)
    FRONTEND_URL: str = "http://localhost:5173"

    # Logging
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"

    @computed_field
    @property
    def database_url_async(self) -> str:
        """Return the async runtime database URL for SQLAlchemy."""
        url = str(self.DATABASE_URL)

        if url.startswith("postgresql://"):
            return url.replace(
                "postgresql://",
                "postgresql+asyncpg://",
                1,
            )

        return url

    @property
    def migration_database_url_async(self) -> str:
        """
        Return the async direct database URL for Alembic migrations.

        All non-test Alembic executions require MIGRATION_DATABASE_URL.
        There is deliberately no fallback to DATABASE_URL.
        """
        if self.MIGRATION_DATABASE_URL is None:
            raise MissingMigrationDatabaseUrlError

        url = str(self.MIGRATION_DATABASE_URL)

        if url.startswith("postgresql://"):
            return url.replace(
                "postgresql://",
                "postgresql+asyncpg://",
                1,
            )

        return url

    @computed_field
    @property
    def is_production(self) -> bool:
        """Return whether the application is running in production."""
        return self.ENVIRONMENT.lower() == "production"

    @computed_field
    @property
    def is_development(self) -> bool:
        """Return whether the application is running in development."""
        return self.ENVIRONMENT.lower() == "development"


@lru_cache
def get_settings() -> Settings:
    """Get cached application settings."""
    return Settings()
