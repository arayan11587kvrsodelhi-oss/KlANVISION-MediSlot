"""SMTP email delivery for application and account activation messages.

Delivery contract (see app/services/outbox.py)
----------------------------------------------
``send_email`` is a *transport*. It never decides whether an email should exist
and it is only ever called **after** the database transaction that produced the
state change has committed. Failure raises ``EmailDeliveryError`` so the caller
can record the attempt against the transactional outbox row instead of losing
the message or rolling the state change back.

Secrets: bodies may contain one-time activation tokens. Nothing in this module
logs the recipient, subject or body, and exceptions are re-raised without the
original message so SMTP diagnostics cannot leak message content into logs.
"""

import asyncio
import smtplib
import ssl
from collections.abc import Mapping
from email.message import EmailMessage
from email.utils import formataddr

from app.core.config import get_settings


class EmailDeliveryError(RuntimeError):
    """Raised when a required application email cannot be delivered."""


async def send_email(
    to_address: str,
    subject: str,
    body: str,
    headers: Mapping[str, str] | None = None,
) -> None:
    """Deliver a plain-text message using configured SMTP settings.

    ``headers`` are optional extra RFC 5322 headers (for example
    ``{"Idempotency-Key": ...}``) so a retried delivery can be de-duplicated by
    the receiving mail infrastructure.
    """
    settings = get_settings()
    if not settings.SMTP_HOST:
        raise EmailDeliveryError("Email delivery is not configured")
    if bool(settings.SMTP_USER) != bool(settings.SMTP_PASSWORD):
        raise EmailDeliveryError("SMTP credentials are incomplete")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((settings.EMAIL_FROM_NAME, settings.EMAIL_FROM))
    message["To"] = to_address
    for header, value in (headers or {}).items():
        # Reject header injection attempts rather than trusting caller input.
        if not header or "\n" in header or "\r" in value or "\n" in value:
            raise EmailDeliveryError("Invalid email header")
        message[header] = value
    message.set_content(body)

    def deliver() -> None:
        try:
            with smtplib.SMTP(
                settings.SMTP_HOST,
                settings.SMTP_PORT,
                timeout=15,
            ) as client:
                if settings.SMTP_TLS:
                    client.starttls(context=ssl.create_default_context())
                if settings.SMTP_USER:
                    client.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                refused = client.send_message(message)
                if refused:
                    raise smtplib.SMTPRecipientsRefused(refused)
        except (OSError, smtplib.SMTPException):
            # Deliberately drop the original exception text: it can contain the
            # message body for some SMTP servers' error replies.
            raise EmailDeliveryError("Email delivery failed") from None

    await asyncio.to_thread(deliver)
