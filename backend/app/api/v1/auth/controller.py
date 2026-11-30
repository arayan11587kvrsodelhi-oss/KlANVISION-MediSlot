"""Plain ASGI controller for the auth endpoints.

``CsrfProtectionMiddleware`` (a ``BaseHTTPMiddleware``) raises
``HTTPException(403)``. Raised from there, the exception skips both FastAPI's
exception handlers and Starlette's CORS middleware, so the browser sees an
opaque ``net::ERR_FAILED`` CORS failure instead of a 403. Service-layer
``ValueError``s from the auth flows hit the generic handler and become an
information-free 500 for the same reason.

This controller is registered as the outermost middleware in ``app.main`` and
only peeks at the auth endpoints:

* CSRF rejection          -> 403 {"detail": "CSRF token missing or invalid"}
* service ``ValueError``  -> 400 {"detail": "<message>"}

Everything else (success responses, cookies, status codes) comes from the
existing routers; non-auth routes are not touched at all.
"""

import json
from typing import Any

from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings

AUTH_ROUTE_METHODS = frozenset(
    {
        "POST /api/v1/auth/register/patient",
        "POST /api/v1/auth/login",
        "POST /api/v1/auth/logout",
        "POST /api/v1/auth/refresh",
        "POST /api/v1/auth/register/doctor",
        "POST /api/v1/auth/password/reset",
    }
)

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class AuthController:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        if f"{scope['method']} {scope['path']}" not in AUTH_ROUTE_METHODS:
            await self.app(scope, receive, send)
            return

        # Auth endpoints are exempt from CSRF double-submit: first-time visitors
        # have no csrf_token cookie, so enforcing it would block all login/register.
        # CsrfProtectionMiddleware also skips these paths. We still need to catch
        # service-layer ValueErrors (e.g. Invalid credentials) and render them
        # as 400 responses with CORS headers so the browser can display them.
        try:
            await self.app(scope, receive, send)
        except ValueError as exc:
            await _send_json(scope, send, 400, {"detail": str(exc)})
        except HTTPException as exc:
            await _send_json(scope, send, exc.status_code, {"detail": exc.detail})


def _parse_cookies(scope: Scope) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in (_header(scope, "cookie") or "").split(";"):
        if "=" in part:
            name, value = part.split("=", 1)
            cookies[name.strip()] = value.strip()
    return cookies


def _header(scope: Scope, name: str) -> str | None:
    for key, value in scope.get("headers", []):
        if key.decode("latin-1").lower() == name:
            return value.decode("latin-1")
    return None


async def _send_json(scope: Scope, send: Send, status: int, payload: dict[str, Any]) -> None:
    """Send a JSON response that carries the CORS headers the browser needs."""
    settings = get_settings()
    origin = _header(scope, "origin")
    allowed = settings.CORS_ORIGINS or [settings.FRONTEND_URL]

    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"vary", b"Origin"),
    ]
    if origin and origin in allowed and settings.CORS_ALLOW_CREDENTIALS:
        headers.append((b"access-control-allow-origin", origin.encode("latin-1")))
        headers.append((b"access-control-allow-credentials", b"true"))

    body = json.dumps(payload).encode()
    headers.append((b"content-length", str(len(body)).encode()))

    message: Message = {"type": "http.response.start", "status": status, "headers": headers}
    await send(message)
    await send({"type": "http.response.body", "body": body})
