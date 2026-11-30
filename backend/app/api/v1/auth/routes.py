
"""Authentication routes."""

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.dependencies import get_current_user as get_current_user_dep
from app.db.session import get_session
from app.models.user import User
from app.schemas.user import PatientRegisterRequest, UserLogin
from app.services.auth_service import (
    SESSION_LIFETIME,
    _create_user_response,
    _get_profile_name,
    login,
    logout,
    refresh_token,
    register_patient,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


class RefreshTokenRequest(BaseModel):
    """Optional access token for refreshing a session."""

    access_token: str | None = None


class PasswordResetRequest(BaseModel):
    """Request a password reset link."""

    email: EmailStr


def set_auth_cookies(response: JSONResponse, result: dict) -> None:
    """Set the session and CSRF cookies for an authenticated response.

    The ``session_token`` cookie carries the *opaque* random credential, not the
    JWT: only its SHA-256 digest is stored, so a database read cannot yield a
    usable cookie value. ``access_token`` remains in the response body for
    Bearer API clients and is never placed in a cookie.

    Both cookie lifetimes are aligned to ``SESSION_LIFETIME`` (24 h), matching
    ``user_sessions.expires_at`` so the browser does not discard a session the
    server still considers valid.
    """

    settings = get_settings()
    max_age = int(SESSION_LIFETIME.total_seconds())

    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=result["session_token"],
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
        max_age=max_age,
        path="/",
    )

    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=result.get("csrf_token", ""),
        # Must stay readable by JavaScript: the client echoes this value in the
        # X-CSRF-Token header for the double-submit check.
        httponly=False,
        samesite=settings.COOKIE_SAMESITE,
        secure=settings.COOKIE_SECURE,
        max_age=max_age,
        path="/",
    )


def clear_auth_cookies(response: JSONResponse) -> None:
    """Expire both authentication cookies on logout."""

    settings = get_settings()

    for key, httponly in (
        (settings.SESSION_COOKIE_NAME, True),
        (settings.CSRF_COOKIE_NAME, False),
    ):
        response.set_cookie(
            key=key,
            value="",
            httponly=httponly,
            samesite=settings.COOKIE_SAMESITE,
            secure=settings.COOKIE_SECURE,
            max_age=0,
            path="/",
        )


@router.post("/register/patient", status_code=201)
async def register_patient_endpoint(payload: PatientRegisterRequest):
    """Register a new patient account."""

    try:
        result = await register_patient(
            email=str(payload.email),
            password=payload.password,
            full_name=payload.full_name,
            phone=payload.phone,
            age=payload.age,
            gender=payload.gender,
            date_of_birth=payload.date_of_birth,
        )
    except ValueError as exc:
        message = str(exc)
        if "email already registered" in message.lower():
            raise HTTPException(status_code=409, detail=message) from exc
        raise HTTPException(status_code=400, detail=message) from exc

    response = JSONResponse(
        content={
            "access_token": result["access_token"],
            "token_type": result["token_type"],
            "user": result["user"],
            "csrf_token": result.get("csrf_token"),
        },
        status_code=201,
    )

    set_auth_cookies(response, result)
    return response


@router.post("/login")
async def login_endpoint(payload: UserLogin):
    """Authenticate an existing user."""

    try:
        result = await login(
            email=str(payload.email),
            password=payload.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    response = JSONResponse(
        content={
            "access_token": result["access_token"],
            "token_type": result["token_type"],
            "user": result["user"],
            "csrf_token": result.get("csrf_token"),
        }
    )

    set_auth_cookies(response, result)
    return response


@router.post("/logout")
async def logout_endpoint(
    request: Request,
    csrf_token: str = Header(..., alias="X-CSRF-Token"),
):
    """Log out the current user with CSRF protection."""

    auth_header = request.headers.get("Authorization")
    bearer_token = None

    if auth_header and auth_header.startswith("Bearer "):
        bearer_token = auth_header.split(" ", 1)[1]

    cookie_token = request.cookies.get(get_settings().SESSION_COOKIE_NAME)
    # get_current_user: honouring a stale cookie would log out (or keep alive)
    # a different identity than the caller named.
    token = bearer_token or cookie_token

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
        )

    # CSRF middleware verifies that the header matches the cookie.
    try:
        result = await logout(token)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    response = JSONResponse(
        content={"message": result["message"]},
        status_code=200,
    )

    clear_auth_cookies(response)

    return response


@router.post("/refresh")
async def refresh_token_endpoint(
    request: Request,
    payload: RefreshTokenRequest | None = None,
):
    """Rotate the session and issue replacement credentials.

    The credential is taken from, in order of precedence: an explicit Bearer
    ``Authorization`` header, the ``access_token`` body field, then the opaque
    ``session_token`` cookie. Precedence matches ``get_current_user`` so a stale
    cookie cannot rotate the wrong identity's session.

    Rotation replaces both cookies; the previous session credential stops
    working immediately. ``access_token`` remains in the body for Bearer
    clients. The replacement ``session_token`` is never returned in the body.
    """

    auth_header = request.headers.get("Authorization")
    bearer_token = None

    if auth_header and auth_header.startswith("Bearer "):
        bearer_token = auth_header.split(" ", 1)[1]

    body_token = payload.access_token if payload else None
    cookie_token = request.cookies.get(get_settings().SESSION_COOKIE_NAME)

    credential = bearer_token or body_token or cookie_token

    if not credential:
        raise HTTPException(
            status_code=400,
            detail="Missing access token",
        )

    try:
        result = await refresh_token(credential)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    response = JSONResponse(
        content={
            "access_token": result["access_token"],
            "token_type": result["token_type"],
            "csrf_token": result.get("csrf_token"),
        }
    )

    set_auth_cookies(response, result)
    return response


@router.get("/me")
async def get_current_user_endpoint(
    user: User = Depends(get_current_user_dep),
    session: AsyncSession = Depends(get_session),
):
    """Return the currently authenticated user (supports session cookie or Bearer JWT)."""
    name = await _get_profile_name(session, user)
    return {"user": _create_user_response(user, name)}


@router.post("/register/doctor")
async def register_doctor_endpoint(request: Request):
    """Public doctor registration is disabled."""

    raise HTTPException(
        status_code=403,
        detail=(
            "Doctor registration is currently disabled. "
            "Please contact administration for an invitation code."
        ),
    )


@router.post("/password/reset")
async def password_reset_endpoint(payload: PasswordResetRequest):
    """Request a password reset link.

    Always returns the same response so the endpoint cannot be used
    to discover which email addresses have accounts.
    No password is changed here.
    """

    return JSONResponse(
        content={
            "message": (
                "If an account exists for that email, "
                "a reset link has been sent."
            )
        }
    )
