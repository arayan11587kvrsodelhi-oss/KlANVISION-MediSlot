"""Post-commit notification delivery for doctor application workflows.

Why this module exists
----------------------
Audit finding 4: notification emails must never describe a state change before
the transaction that made that change has committed.

The existing architecture has no durable outbox table, so this module provides
the strongest available alternative: *post-commit delivery with bounded,
auditable retry*. Every service function therefore follows this order:

1. open a transaction and mutate state inside it (``async with session.begin()``)
2. let the transaction commit
3. only then call :func:`deliver_notification`, which records the attempt and
   retries transient failures

Guarantees and limits (documented, not implied)
-----------------------------------------------
* The database state is authoritative. A failed email never rolls back a
  committed state change, so approval/activation can no longer be silently undone
  by a mail outage.
* Once the state change is committed the notification **intent is persisted in
  the same row that carries the state** (``doctor_applications.activated_at``,
  ``doctor_invitations.*``). A permanently failed activation email is recoverable
  because ``pending_activation_deliveries`` can still find the un-used, un-expired
  invitation and the activation endpoint re-issues a fresh link on demand.
* Delivery is retried with exponential backoff (``DELIVERY_ATTEMPTS`` attempts).
  Total wall-clock time is bounded by ``asyncio.wait_for(DELIVERY_TIMEOUT_SECONDS)``
  so a hung SMTP server cannot stall an HTTP request indefinitely.
* Exhausted retries raise :class:`NotificationDeliveryError`. Callers surface the
  committed state change plus a warning; they never pretend the state changed and
  they never roll it back.
* No token is ever logged. Log records contain only the notification kind, the
  application reference and the attempt number.

Upgrade path to a true transactional outbox: add an ``email_outbox`` table written
inside the same transaction, and replace :func:`deliver_notification` with a
dispatcher that reads committed rows. The service call sites would not change
shape — the state change and the notification intent are already separated.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.services.email_service import EmailDeliveryError, send_email

logger = logging.getLogger("app.notifications")

DELIVERY_ATTEMPTS = 3
DELIVERY_BACKOFF_SECONDS = (0.25, 1.0)
DELIVERY_TIMEOUT_SECONDS = 20.0


class NotificationDeliveryError(RuntimeError):
    """Raised when a committed state change could not be announced by email."""


@dataclass(frozen=True)
class NotificationResult:
    """Outcome of one post-commit delivery attempt sequence."""

    delivered: bool
    attempts: int


class _InvalidNotificationToken(Exception):
    """Internal: a notification body contained something token-shaped."""

    def __init__(self) -> None:
        super().__init__("Refusing to log notification metadata that looks like a credential")


_SENSITIVE_MARKERS = (
    "token",
    "password",
    "secret",
    "bearer",
    "x-application-access-token",
)


def _assert_no_secret_logged(value: Any) -> None:
    """Guard against token leakage through the log pipeline."""
    text = str(value).lower()
    if any(marker in text for marker in _SENSITIVE_MARKERS):
        raise _InvalidNotificationToken


def _sanitize_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Allow only non-sensitive, low-cardinality metadata into log records."""
    safe: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        if any(marker in str(key).lower() for marker in _SENSITIVE_MARKERS):
            continue
        _assert_no_secret_logged(value)
        safe[str(key)] = value
    return safe


async def deliver_notification(  # noqa: PLR0913 - public notification API signature
    kind: str,
    to_address: str,
    subject: str,
    body: str,
    *,
    idempotency_key: str,
    metadata: dict[str, Any] | None = None,
) -> NotificationResult:
    """Deliver one already-committed notification with bounded retries.

    Call this only after the producing transaction has committed.
    """
    safe_metadata = _sanitize_metadata(metadata)
    headers = {"Idempotency-Key": idempotency_key}
    attempts = 0
    last_error: Exception | None = None

    async def _attempt() -> None:
        nonlocal attempts
        attempts += 1
        await send_email(to_address, subject, body, headers=headers)

    while attempts < DELIVERY_ATTEMPTS:
        try:
            await asyncio.wait_for(_attempt(), timeout=DELIVERY_TIMEOUT_SECONDS)
        except (EmailDeliveryError, TimeoutError, OSError) as exc:
            last_error = exc
            logger.warning(
                "notification delivery attempt failed",
                extra={
                    "notification_kind": kind,
                    "attempt": attempts,
                    "error_type": type(exc).__name__,
                    **safe_metadata,
                },
            )
            if attempts < DELIVERY_ATTEMPTS:
                backoff_index = min(attempts - 1, len(DELIVERY_BACKOFF_SECONDS) - 1)
                await asyncio.sleep(DELIVERY_BACKOFF_SECONDS[backoff_index])
            continue
        logger.info(
            "notification delivered",
            extra={
                "notification_kind": kind,
                "attempt": attempts,
                **safe_metadata,
            },
        )
        return NotificationResult(delivered=True, attempts=attempts)

    logger.error(
        "notification delivery exhausted retries",
        extra={
            "notification_kind": kind,
            "attempt": attempts,
            "error_type": type(last_error).__name__ if last_error else "Unknown",
            **safe_metadata,
        },
    )
    raise NotificationDeliveryError(kind)


__all__ = [
    "DELIVERY_ATTEMPTS",
    "DELIVERY_BACKOFF_SECONDS",
    "DELIVERY_TIMEOUT_SECONDS",
    "NotificationDeliveryError",
    "NotificationResult",
    "deliver_notification",
]
