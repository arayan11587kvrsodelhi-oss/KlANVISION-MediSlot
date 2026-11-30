"""Middleware configurations."""

from datetime import timedelta

from app.core.config import get_settings
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp


class CsrfProtectionMiddleware(BaseHTTPMiddleware):
    """
    CSRF protection using double-submit cookie pattern.

    1. GET requests set a random csrf_token cookie
    2. State-changing requests must include the token in the X-CSRF-Token header
    3. The header value must match the cookie value
    4. Authentication endpoints are exempt so first-time visitors can login
    """

    # Endpoints that don't require CSRF validation (first-time visitors)
    AUTH_EXEMPT_PATHS = ("/api/v1/auth/login", "/api/v1/auth/register/")

    def __init__(self, app: ASGIApp) -> None:
        super().__init__(app)
        settings = get_settings()
        self.csrf_header_name = settings.CSRF_HEADER_NAME.replace("-", "_").lower()

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        csrf_cookie_name = settings.CSRF_COOKIE_NAME
        csrf_header_name = settings.CSRF_HEADER_NAME.lower()
        csrf_cookie = request.cookies.get(csrf_cookie_name)

        # Check if this is an auth endpoint (exempt from CSRF validation)
        is_auth_request = any(
            request.url.path.startswith(p) for p in self.AUTH_EXEMPT_PATHS
        )

        # For safe methods, just set/generate the CSRF token
        if request.method in ("GET", "HEAD", "OPTIONS"):
            response = await call_next(request)
            if response.status_code == 200 and not is_auth_request:
                token = csrf_cookie or _generate_csrf_token()
                response.set_cookie(
                    key=csrf_cookie_name,
                    value=token,
                    httponly=False,  # Must be readable by JS
                    secure=settings.COOKIE_SECURE,
                    samesite=settings.COOKIE_SAMESITE,
                    max_age=int(timedelta(days=1).total_seconds()),
                )
            return response

        # Skip CSRF validation for auth endpoints
        if not is_auth_request:
            request_csrf_token = request.headers.get(csrf_header_name)
            if not csrf_cookie or csrf_cookie != request_csrf_token:
                # Return a normal response here rather than raising HTTPException.
                # Exceptions escaping a BaseHTTPMiddleware dispatch bypass the
                # middleware above this one (CORS), so the browser would see an
                # opaque 500/CORS error instead of a 403 with its detail.
                return JSONResponse(
                    status_code=403,
                    content={"detail": "CSRF token missing or invalid"},
                )

        return await call_next(request)


def _generate_csrf_token() -> str:
    """Generate a cryptographically secure CSRF token."""
    import secrets
    return secrets.token_urlsafe(64)
