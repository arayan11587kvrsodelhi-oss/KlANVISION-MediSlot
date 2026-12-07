"""FastAPI dependencies for authentication and authorization."""

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.session import get_session
from app.models.user import User, UserRole, UserSession
from app.services.auth_service import _hash_token

# Bearer token scheme for optional header-based auth (API clients)
bearer_scheme = HTTPBearer(auto_error=False)


def _utc_datetime(value: datetime) -> datetime:
    """Normalize naive or aware database datetimes to UTC for safe comparison.

    Database stores naive timestamps (TIMESTAMP WITHOUT TIME ZONE).
    We treat them as UTC since the application layer uses UTC consistently.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _is_session_expired(session_record: UserSession) -> bool:
    """Return True if the session record has an expiry timestamp in the past."""
    expires_at = session_record.expires_at
    if expires_at is None:
        return False
    return _utc_datetime(expires_at) < datetime.now(UTC)


def _unauthorized(detail: str) -> HTTPException:
    """Construct a consistent HTTP 401 exception with Bearer challenge."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _enforce_role(current_user: User, required_role: UserRole) -> User:
    """Verify current_user holds required_role, raising 403 otherwise."""
    role_value = getattr(current_user.role, "value", str(current_user.role))
    if role_value != required_role.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{required_role.value}' required",
        )
    return current_user


async def _authenticate_cookie_session(
    session: AsyncSession,
    cookie_token: str,
) -> User:
    """Authenticate a user via the opaque HTTP-only session cookie."""
    try:
        hashed = _hash_token(cookie_token)
        result = await session.execute(select(UserSession).where(UserSession.token == hashed))
        session_record = result.scalar_one_or_none()
    except Exception:
        raise _unauthorized("Authentication required") from None

    if not session_record or not session_record.is_active:
        raise _unauthorized("Session expired or revoked")

    if _is_session_expired(session_record):
        raise _unauthorized("Session expired or revoked")

    try:
        result = await session.execute(select(User).where(User.id == session_record.user_id))
        user = result.scalar_one_or_none()
    except Exception:
        raise _unauthorized("Authentication required") from None

    if not user or not user.is_active:
        raise _unauthorized("User not found or deactivated")

    return user


async def _authenticate_bearer_token(
    session: AsyncSession,
    bearer_token: str,
) -> User:
    """Authenticate a user via a Bearer JWT access token and active session."""
    try:
        payload = decode_access_token(bearer_token)
    except Exception:
        raise _unauthorized("Invalid or expired token") from None

    if not payload:
        raise _unauthorized("Invalid or expired token")

    user_id = payload.get("sub")
    sid = payload.get("sid")
    if not user_id or not sid:
        raise _unauthorized("Invalid token payload")

    try:
        session_uuid = uuid.UUID(sid)
    except (ValueError, TypeError):
        raise _unauthorized("Invalid token payload") from None

    try:
        result = await session.execute(select(UserSession).where(UserSession.id == session_uuid))
        session_record = result.scalar_one_or_none()
    except Exception:
        raise _unauthorized("Authentication required") from None

    if not session_record:
        raise _unauthorized("Session expired or revoked")

    # user_id from JWT is a string, session_record.user_id is UUID - compare as strings
    if str(session_record.user_id) != user_id:
        raise _unauthorized("Session belongs to another user")

    if not session_record.is_active or _is_session_expired(session_record):
        raise _unauthorized("Session expired or revoked")

    result = await session.execute(select(User).where(User.id == session_record.user_id))
    user = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise _unauthorized("User not found or deactivated")

    return user


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    """Get the current authenticated user from cookie or Bearer token.

    Prefers the Authorization Bearer header when explicitly provided; falls back
    to the configured HTTP-only session cookie. Rejects revoked sessions,
    inactive users, and expired or invalid tokens with HTTP 401.

    Cookie path: extracts opaque session cookie, SHA-256 hashes it, looks up
    the exact UserSession record, then resolves the associated user.

    Bearer path: decodes JWT access_token, extracts sid, retrieves the exact
    UserSession identified by sid, verifies ownership (sub == user_id),
    checks is_active and expires_at, and rejects revoked/inactive sessions.
    """
    settings = get_settings()
    cookie_name = settings.SESSION_COOKIE_NAME
    cookie_token = request.cookies.get(cookie_name)
    bearer_token = credentials.credentials if credentials and credentials.credentials else None
    token = cookie_token or bearer_token

    if not token:
        raise _unauthorized("Authentication required")

    # Cookie path: opaque session token — SHA-256 hash then exact session lookup
    if cookie_token and not credentials:
        return await _authenticate_cookie_session(session, cookie_token)

    # Bearer path: JWT access_token — decode, extract sid, retrieve exact session
    return await _authenticate_bearer_token(session, bearer_token or token)


async def require_role(
    required_role: UserRole,
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Ensure the current user has the required role."""
    return _enforce_role(current_user, required_role)


def _require_patient(current_user: Annotated[User, Depends(get_current_user)]) -> User:
    """Enforce patient role."""
    return _enforce_role(current_user, UserRole.PATIENT)


def _require_doctor(current_user: Annotated[User, Depends(get_current_user)]) -> User:
    """Enforce doctor role."""
    return _enforce_role(current_user, UserRole.DOCTOR)


async def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Enforce admin role. Returns 403 for non-admin users."""
    return _enforce_role(current_user, UserRole.ADMIN)


PatientUser = Annotated[User, Depends(_require_patient)]
DoctorUser = Annotated[User, Depends(_require_doctor)]
AdminUser = Annotated[User, Depends(require_admin)]


async def get_optional_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User | None:
    """Optional authentication — returns user if valid session cookie present, else None."""
    settings = get_settings()
    token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if not token:
        return None

    try:
        hashed = _hash_token(token)
        result = await session.execute(select(UserSession).where(UserSession.token == hashed))
        session_record = result.scalar_one_or_none()
    except Exception:
        return None

    if not session_record or not session_record.is_active or _is_session_expired(session_record):
        return None

    try:
        result = await session.execute(select(User).where(User.id == session_record.user_id))
        user = result.scalar_one_or_none()
    except Exception:
        return None

    if not user or not user.is_active:
        return None

    return user
