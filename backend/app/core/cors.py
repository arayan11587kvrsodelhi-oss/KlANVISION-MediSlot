"""CORS configuration."""

from typing import Sequence
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp

from app.core.config import get_settings


def build_cors_middleware(app: ASGIApp) -> ASGIApp:
    """Build CORS middleware with configured origins."""
    settings = get_settings()
    allowed_origins = settings.CORS_ORIGINS or []
    
    # Always allow localhost for development
    if settings.is_development:
        allowed_origins.extend([
            "http://localhost:5173",
            "http://localhost:8080",
            "http://127.0.0.1:5173",
        ])
    
    # Remove duplicates while preserving order
    seen = set()
    unique_origins = []
    for origin in allowed_origins:
        if origin not in seen:
            seen.add(origin)
            unique_origins.append(origin)
    
    return CORSMiddleware(
        app=app,
        allow_origins=list(unique_origins),
        allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["X-CSRF-Token"],
    )
