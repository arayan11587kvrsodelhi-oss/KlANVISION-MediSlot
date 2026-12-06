"""Exception handling and error responses."""

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError


class AppointmentOverlapError(HTTPException):
    """Raised when an appointment would overlap with an existing one."""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail="The selected time slot is no longer available. Please choose another time.",
        )


class AppointmentCancellationWindowClosedError(HTTPException):
    """Raised when cancellation window has passed (2 hours before appointment)."""

    def __init__(self) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "The cancellation window has closed. Appointments can be cancelled "
                "up to 2 hours before the start time."
            ),
        )


class InvalidStatusTransitionError(HTTPException):
    """Raised when an invalid status transition is attempted."""

    def __init__(self, current_status: str, requested_action: str) -> None:
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot {requested_action} an appointment with status '{current_status}'.",
        )


async def validation_exception_handler(request: Request, exc: ValidationError) -> JSONResponse:
    """Handle Pydantic validation errors."""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "detail": "Validation error",
            "errors": exc.errors(),
        },
    )


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Handle HTTP exceptions."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
    )


async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected exceptions."""
    # Log the exception for debugging
    request.state.exception = str(exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An internal server error occurred",
            "message": str(exc) if request.app.settings.DEBUG else None,
        },
    )
