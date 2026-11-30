"""Base models and common mixins."""

import uuid
from datetime import datetime, timezone
from typing import Annotated

from sqlalchemy import DateTime, UUID, func
from sqlmodel import Field, SQLModel


class UUIDModel(SQLModel):
    """Mixin for UUID primary key."""

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs={"index": True},
    )


class TimestampMixin(SQLModel):
    """Mixin for created_at and updated_at timestamps."""

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column_kwargs={"nullable": False, "server_default": func.now()},
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column_kwargs={"nullable": False, "server_default": func.now(), "onupdate": func.now()},
    )


class SoftDeleteMixin(SQLModel):
    """Mixin for soft delete support."""

    deleted_at: datetime | None = Field(default=None, nullable=True, index=True)
    is_deleted: bool = Field(default=False, nullable=False, index=True)


# Type annotations for common column types
uuid_pk = Annotated[uuid.UUID, Field(default_factory=uuid.uuid4, primary_key=True, index=True, nullable=False)]