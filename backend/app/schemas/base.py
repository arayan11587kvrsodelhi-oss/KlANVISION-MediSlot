"""Base schema definitions."""

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class BaseResponse(BaseModel, Generic[T]):
    """Generic response wrapper with metadata."""

    success: bool = True
    message: str | None = None
    data: T | None = None
    meta: dict[str, object] | None = None

    @classmethod
    def ok(cls, data: T, message: str | None = None, **meta: object) -> "BaseResponse[T]":
        return cls(
            success=True,
            message=message,
            data=data,
            meta={"page_size": 0, "total": 0, **meta} if meta else None,
        )

    @classmethod
    def error(
        cls,
        message: str,
        status_code: int = 400,  # noqa: ARG003 - preserved for caller API compatibility
        **extra: object,
    ) -> "BaseResponse[None]":
        return cls(success=False, message=message, data=None, meta={**extra})


class ErrorResponse(BaseModel):
    """Standard error response."""

    detail: str
    code: str | None = None
    field: str | None = None


class PaginatedResponse(BaseModel, Generic[T]):
    """Paginated list response."""

    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def has_prev(self) -> bool:
        return self.page > 1
