"""MediSlot FastAPI Application - Main entry point."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.middleware.cors import CORSMiddleware

from app.api.v1 import admin, appointments, auth, doctor_applications, doctors, patients
from app.api.v1.auth.controller import AuthController
from app.core.config import get_settings
from app.core.exceptions import (
    AppointmentCancellationWindowClosedError,
    AppointmentOverlapError,
    HTTPException,
    http_exception_handler,
    validation_exception_handler,
)
from app.core.middleware import CsrfProtectionMiddleware
from app.db.session import close_db, get_engine
from app.schemas.base import BaseResponse


class InvalidCorsConfigurationError(ValueError):
    """Raised when CORS allows wildcard origins alongside credentials."""

    def __init__(self) -> None:
        super().__init__(
            "CORS wildcard origin '*' is not allowed when CORS_ALLOW_CREDENTIALS is True. "
            "Set explicit trusted origins instead."
        )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return a generic 500 response for unhandled exceptions."""
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


async def _status_detail_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Return status and detail from domain HTTP exceptions."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup and shutdown events."""
    settings = get_settings()

    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    logger.info(f"Environment: {settings.ENVIRONMENT}")
    logger.info(f"Debug mode: {settings.DEBUG}")

    yield

    # Shutdown
    logger.info("Shutting down...")
    await close_db()
    logger.info("Shutdown complete")


# Create FastAPI application
app = FastAPI(
    title=get_settings().APP_NAME,
    version=get_settings().APP_VERSION,
    description="MediSlot Healthcare Appointment Platform API",
    docs_url="/docs" if get_settings().DEBUG else None,
    redoc_url="/redoc" if get_settings().DEBUG else None,
    openapi_url="/openapi.json" if get_settings().DEBUG else None,
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True},
)

# Add CORS middleware
settings = get_settings()
# Reject wildcard origins when credentials are enabled
_cors_origins = settings.CORS_ORIGINS or [settings.FRONTEND_URL]
if "*" in _cors_origins and settings.CORS_ALLOW_CREDENTIALS:
    raise InvalidCorsConfigurationError
app.add_middleware(CsrfProtectionMiddleware)

# CORS is registered AFTER CsrfProtectionMiddleware so it is the OUTERMOST
# middleware (Starlette wraps in reverse order). Otherwise a 403 from CSRF
# validation is returned without Access-Control-Allow-Origin, and the browser
# reports it as a CORS failure instead of the real status.
_cors_allow_credentials = settings.CORS_ALLOW_CREDENTIALS
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# Outermost: translates CSRF 403s and auth-service ValueErrors into JSON
# responses that carry CORS headers (see app/api/v1/auth/controller.py).
app.add_middleware(AuthController)

# Register exception handlers
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, _unhandled_exception_handler)

# Add custom exception handlers for business logic
app.add_exception_handler(AppointmentOverlapError, _status_detail_exception_handler)
app.add_exception_handler(
    AppointmentCancellationWindowClosedError,
    _status_detail_exception_handler,
)

# Include routers
prefix = get_settings().API_PREFIX
app.include_router(auth.router, prefix=prefix, tags=["Authentication"])
app.include_router(doctors.router, prefix=prefix, tags=["Doctors"])
app.include_router(patients.router, prefix=prefix, tags=["Patients"])
app.include_router(appointments.router, prefix=prefix, tags=["Appointments"])
app.include_router(admin.router, prefix=prefix, tags=["Admin"])
app.include_router(doctor_applications.router, prefix=prefix)


@app.get("/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "healthy", "service": get_settings().APP_NAME}


@app.get("/ready", tags=["Health"])
async def readiness_check() -> JSONResponse:
    """Readiness check - verifies database connectivity."""
    engine = get_engine()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return JSONResponse(content={"status": "ready"})
    except Exception as e:
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "detail": str(e)},
        )


@app.get("/", tags=["Root"])
async def root() -> BaseResponse:
    """Root endpoint with API information."""
    return BaseResponse(
        message="MediSlot API",
    )
