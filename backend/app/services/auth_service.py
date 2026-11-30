
"""Authentication and account services for MediSlot."""

import hashlib
import json
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload
from sqlmodel import select

from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_csrf_token,
    hash_password,
    verify_password,
)
from app.db.session import get_session_factory
from app.models.user import (
    DoctorApplication,
    DoctorApplicationDocument,
    DoctorApplicationStatus,
    DoctorInvitation,
    DoctorProfile,
    PatientProfile,
    User,
    UserSession,
)
from app.services.doctor_application_files import StoredDocument
from app.services.outbox import (
    NotificationDeliveryError,
    NotificationResult,
    deliver_notification,
)

TOKEN_HASH_ALGORITHM = "sha256"
SESSION_LIFETIME = timedelta(days=1)


def normalize_registration_number(value: str) -> str:
    """Return the canonical form used for registration-number uniqueness.

    Medical councils print the same number with different spacing, case and
    separators (``reg 123/45``, ``REG-123-45``). Uniqueness must not depend on
    those cosmetic differences, so the canonical form keeps only alphanumerics
    and upper-cases them.
    """
    return "".join(
        character
        for character in str(value or "").upper()
        if character.isalnum()
    )


def _hash_token(token: str) -> str:
    """Return the SHA-256 hash of a token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _verify_token_hash(stored_hash: str, token: str) -> bool:
    """Compare a token against its stored hash."""
    return secrets.compare_digest(stored_hash, _hash_token(token))


def _normalized_role(user: User) -> str:
    """Return a frontend-compatible lowercase role."""
    role = getattr(user.role, "value", user.role)
    return str(role).lower()


def _new_session_record(user_id: Any, raw_token: str) -> UserSession:
    """Create a new database session record for an opaque credential.

    Only the SHA-256 digest of ``raw_token`` is persisted; the plaintext value
    exists solely in the HttpOnly cookie. The digest must be derived from the
    *same* value that is placed in the cookie, otherwise the cookie lookup in
    ``app.core.dependencies.get_current_user`` can never match.
    """
    return UserSession(
        user_id=user_id,
        token=_hash_token(raw_token),
        csrf_token=generate_csrf_token(),
        expires_at=datetime.now(UTC) + SESSION_LIFETIME,
        is_active=True,
    )


def _create_user_response(user: User, name: str) -> dict:
    """Build the user object expected by the frontend."""
    return {
        "id": str(user.id),
        "name": name or user.email,
        "email": user.email,
        "role": _normalized_role(user),
    }


async def _get_profile_name(session, user: User) -> str:
    """Retrieve the display name associated with a user's role."""
    role = _normalized_role(user)

    profile_models = {
        "patient": PatientProfile,
        "doctor": DoctorProfile,
    }

    # AdminProfile is optional in installations that do not use admin profiles.
    if role == "admin":
        from app.models.user import AdminProfile

        model = AdminProfile
    else:
        model = profile_models.get(role)

    if model is None:
        return user.email

    result = await session.execute(
        select(model).where(model.user_id == user.id)
    )
    profile = result.scalar_one_or_none()

    return (
        profile.name
        if profile and getattr(profile, "name", None)
        else user.email
    )


async def _create_access_session(session, user: User) -> dict:
    """Create a fresh session and access token for a user.

    Two credentials are issued for one session record:

    * ``session_token`` â€” an opaque 256-bit random value. This is the ONLY
      credential that authenticates the browser; it is delivered in an HttpOnly
      cookie and only its SHA-256 digest is stored.
    * ``access_token`` â€” a JWT for API clients that authenticate with
      ``Authorization: Bearer``. It carries the session id (``sid``), not the
      opaque credential, so leaking it does not yield the cookie credential.
    """
    # Revoke existing sessions so previously issued access tokens
    # cannot continue using the same session identifier.
    result = await session.execute(
        select(UserSession).where(
            UserSession.user_id == user.id,
            UserSession.is_active == True,
        )
    )

    for old_session in result.scalars().all():
        old_session.is_active = False
        old_session.expires_at = datetime.now(UTC)

    raw_session_token = secrets.token_urlsafe(32)
    session_record = _new_session_record(user.id, raw_session_token)
    session.add(session_record)
    await session.flush()

    role = _normalized_role(user)

    access_token = create_access_token(
        data={
            "sub": str(user.id),
            "role": role,
            "sid": str(session_record.id),
        }
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        # Consumed by set_auth_cookies(); never written to the response body.
        "session_token": raw_session_token,
        "csrf_token": session_record.csrf_token,
        "session_record": session_record,
    }


async def register_patient(
    email,
    password,
    full_name,
    phone,
    age,
    gender,
    date_of_birth,
):
    """Register a patient and create their initial session."""
    if date_of_birth is None:
        raise ValueError("Missing required field: date_of_birth")

    if not phone or not isinstance(phone, str) or len(phone.strip()) < 8:
        raise ValueError("Invalid phone number")

    if age is None or not isinstance(age, int) or isinstance(age, bool):
        raise ValueError("Invalid age")

    if age < 1 or age > 120:
        raise ValueError("Invalid age")

    if gender not in ("Male", "Female", "Other"):
        raise ValueError("Invalid gender")

    dob = (
        date_of_birth.date()
        if isinstance(date_of_birth, datetime)
        else date_of_birth
    )

    if not isinstance(dob, date):
        raise ValueError("Invalid date of birth")

    today = date.today()

    if dob > today:
        raise ValueError("Future date of birth is not allowed")

    try:
        birthday_this_year = date(today.year, dob.month, dob.day)
    except ValueError:
        # Handle February 29 in a non-leap year.
        birthday_this_year = date(today.year, 3, 1)

    derived_age = today.year - dob.year

    if today < birthday_this_year:
        derived_age -= 1

    if derived_age != age:
        raise ValueError(
            f"Provided age ({age}) is inconsistent with date of birth "
            f"{dob.isoformat()}; derived age is {derived_age}"
        )

    async with get_session_factory()() as session:
        result = await session.execute(
            select(User).where(User.email == email)
        )

        if result.scalar_one_or_none():
            raise ValueError("Email already registered")

        user = User(
            email=email,
            password_hash=hash_password(password),
            role="patient",
            is_active=True,
        )
        session.add(user)
        await session.flush()

        patient = PatientProfile(
            user_id=user.id,
            name=full_name,
            phone=phone.strip(),
            date_of_birth=datetime.combine(
                dob,
                datetime.min.time(),
                tzinfo=UTC,
            ),
        )
        session.add(patient)
        await session.flush()

        auth = await _create_access_session(session, user)

        await session.commit()

        return {
            "access_token": auth["access_token"],
            "token_type": "bearer",
            "user": _create_user_response(user, full_name),
            "session_token": auth["session_token"],
            "csrf_token": auth["csrf_token"],
        }


async def register_doctor(
    email,
    password,
    full_name,
    phone,
    specialization,
    experience_years,
    location,
    tone="blue",
    slot_minutes=30,
):
    """Register a doctor and create their initial session."""
    async with get_session_factory()() as session:
        result = await session.execute(
            select(User).where(User.email == email)
        )

        if result.scalar_one_or_none():
            raise ValueError("Email already registered")

        user = User(
            email=email,
            password_hash=hash_password(password),
            role="doctor",
            is_active=True,
        )
        session.add(user)
        await session.flush()

        doctor = DoctorProfile(
            user_id=user.id,
            name=full_name,
            phone=phone,
            specialization=specialization,
            experience_years=experience_years,
            location=location,
            tone=tone,
            slot_minutes=slot_minutes,
        )
        session.add(doctor)
        await session.flush()

        auth = await _create_access_session(session, user)

        await session.commit()

        return {
            "access_token": auth["access_token"],
            "token_type": "bearer",
            "user": _create_user_response(user, full_name),
            "session_token": auth["session_token"],
            "csrf_token": auth["csrf_token"],
        }


async def login(email, password):
    """Authenticate a user and issue a fresh session."""
    async with get_session_factory()() as session:
        result = await session.execute(
            select(User).where(User.email == email)
        )
        user = result.scalar_one_or_none()

        if not user or not verify_password(password, user.password_hash):
            raise ValueError("Invalid credentials")

        if not user.is_active:
            raise ValueError("Account disabled")

        name = await _get_profile_name(session, user)
        auth = await _create_access_session(session, user)

        await session.commit()

        return {
            "access_token": auth["access_token"],
            "token_type": "bearer",
            "user": _create_user_response(user, name),
            "session_token": auth["session_token"],
            "csrf_token": auth["csrf_token"],
        }


async def logout(credential):
    """Revoke the session identified by a JWT or an opaque cookie credential.

    Two credential shapes are accepted so both client types can sign out:

    * ``Authorization: Bearer`` clients present the JWT, whose ``sid`` names the
      session row directly.
    * Browser clients present the opaque ``session_token`` cookie; only its
      SHA-256 digest is stored, so the row is located by that digest.

    The lookup is scoped to active sessions and the revocation is committed, so
    the credential is unusable immediately afterwards.
    """
    async with get_session_factory()() as session:
        payload = decode_access_token(credential)

        if payload:
            user_id = payload.get("sub")
            sid = payload.get("sid")

            if not user_id or not sid:
                raise ValueError("Invalid token payload")

            result = await session.execute(
                select(UserSession).where(
                    UserSession.id == sid,
                    UserSession.user_id == user_id,
                    UserSession.is_active == True,
                )
            )
        else:
            # Not a JWT: treat it as the opaque session credential.
            result = await session.execute(
                select(UserSession).where(
                    UserSession.token == _hash_token(credential),
                    UserSession.is_active == True,
                )
            )
        session_record = result.scalar_one_or_none()

        if session_record:
            session_record.is_active = False
            session_record.expires_at = datetime.now(UTC)
            await session.commit()

        return {"message": "Successfully logged out"}


async def refresh_token(credential):
    """Rotate the current session and issue replacement credentials.

    Accepts either a Bearer JWT or the opaque ``session_token`` cookie value, so
    browser and API clients refresh the same way.

    Rotation happens inside ONE transaction that takes ``FOR UPDATE`` on the
    session row, so two concurrent refreshes cannot both succeed: the loser sees
    a digest that no longer matches and is rejected. A successful refresh:

    * replaces the stored digest with one derived from a brand-new 256-bit
      credential (the old cookie stops working immediately),
    * issues a fresh CSRF token, and
    * extends ``expires_at`` to a full ``SESSION_LIFETIME`` from now.

    The row id (``sid``) is preserved, so previously issued Bearer JWTs remain
    valid until their own short expiry â€” Bearer compatibility is unchanged.
    """
    now = datetime.now(UTC)

    async with get_session_factory()() as session:
        async with session.begin():
            payload = decode_access_token(credential)

            if payload:
                user_id = payload.get("sub")
                sid = payload.get("sid")

                if not user_id or not sid:
                    raise ValueError("Refresh token missing session identifier")

                result = await session.execute(
                    select(UserSession)
                    .where(
                        UserSession.id == sid,
                        UserSession.user_id == user_id,
                    )
                    .with_for_update()
                )
            else:
                # Not a JWT: treat it as the opaque session credential.
                result = await session.execute(
                    select(UserSession)
                    .where(UserSession.token == _hash_token(credential))
                    .with_for_update()
                )

            session_record = result.scalar_one_or_none()

            if (
                not session_record
                or not session_record.is_active
                or not session_record.expires_at
                or _utc_datetime(session_record.expires_at) < now
            ):
                raise ValueError("Session expired or revoked")

            result = await session.execute(
                select(User).where(User.id == session_record.user_id)
            )
            user = result.scalar_one_or_none()

            if not user or not user.is_active:
                raise ValueError("User not found or deactivated")

            role = _normalized_role(user)

            new_session_token = secrets.token_urlsafe(32)
            new_csrf_token = generate_csrf_token()

            session_record.token = _hash_token(new_session_token)
            session_record.csrf_token = new_csrf_token
            session_record.expires_at = now + SESSION_LIFETIME
            await session.flush()

            new_access_token = create_access_token(
                data={
                    "sub": str(user.id),
                    "role": role,
                    "sid": str(session_record.id),
                }
            )

    return {
        "access_token": new_access_token,
        "token_type": "bearer",
        # Consumed by set_auth_cookies(); never written to the response body.
        "session_token": new_session_token,
        "csrf_token": new_csrf_token,
    }


async def get_current_user(authorization):
    """Return the authenticated user's frontend-compatible details."""
    async with get_session_factory()() as session:
        if not authorization or not authorization.startswith("Bearer "):
            raise ValueError("Authorization header missing or malformed")

        token = authorization.split(" ", 1)[1].strip()

        if not token:
            raise ValueError("Invalid or expired token")

        payload = decode_access_token(token)

        if not payload:
            raise ValueError("Invalid or expired token")

        user_id = payload.get("sub")
        sid = payload.get("sid")

        if not user_id or not sid:
            raise ValueError("Invalid token payload")

        result = await session.execute(
            select(User).where(User.id == user_id)
        )
        user = result.scalar_one_or_none()

        if not user or not user.is_active:
            raise ValueError("User not found or deactivated")

        result = await session.execute(
            select(UserSession).where(
                UserSession.id == sid,
                UserSession.user_id == user_id,
                UserSession.is_active == True,
            )
        )
        session_record = result.scalar_one_or_none()

        if (
            not session_record
            or not session_record.expires_at
            or _utc_datetime(session_record.expires_at) < datetime.now(UTC)
        ):
            raise ValueError("Session expired or revoked")

        name = await _get_profile_name(session, user)

        return _create_user_response(user, name)


async def check_csrf(csrf_token, session_csrf):
    """Compare CSRF tokens safely."""
    if not csrf_token or not session_csrf:
        return False

    return secrets.compare_digest(
        str(csrf_token),
        str(session_csrf),
    )


def _doctor_to_dict(d) -> dict:
    """Convert a DoctorProfile with its user into a frontend-friendly dict."""
    email = d.user.email if d.user else None

    availability = []
    unavailable_dates: list[str] = []
    languages: list[str] = []

    try:
        import json

        if d.availability:
            raw = (
                json.loads(d.availability)
                if isinstance(d.availability, str)
                else d.availability
            )
            availability = (
                [{**slot, "enabled": True} for slot in raw]
                if isinstance(raw, list)
                else []
            )
    except (TypeError, ValueError):
        availability = []

    try:
        import json

        if d.unavailable_dates:
            unavailable_dates = (
                json.loads(d.unavailable_dates)
                if isinstance(d.unavailable_dates, str)
                else d.unavailable_dates
            )
    except (TypeError, ValueError):
        unavailable_dates = []

    try:
        import json

        if d.languages:
            languages = (
                json.loads(d.languages)
                if isinstance(d.languages, str)
                else d.languages
            )
    except (TypeError, ValueError):
        languages = []

    return {
        "id": str(d.id),
        "name": d.name,
        "email": email,
        "phone": d.phone or "",
        "specialization": d.specialization,
        "experienceYears": d.experience_years or 0,
        "location": d.location or "",
        "languages": languages,
        "bio": d.bio or "",
        "rating": float(d.rating or 0),
        "reviewCount": int(d.review_count or 0),
        "active": bool(d.is_active),
        "slotMinutes": int(d.slot_minutes or 30),
        "availability": availability,
        "unavailableDates": unavailable_dates,
        "tone": d.tone or "blue",
    }


async def create_doctor_application_full(
    email: str,
    full_name: str,
    phone: str,
    specialization: str,
    medical_degree: str,
    medical_registration_number: str,
    state_medical_council: str,
    experience_years: int,
    current_clinic: str,
    clinic_address: str,
    languages_spoken: list[str],
    bio: str,
    documents: list[StoredDocument],
) -> dict:
    """Persist an application and email its private status-access credential.

    The status email is sent only after the application transaction commits.
    If delivery fails permanently the application is still saved and the caller
    receives a ``notification_queued=False`` marker plus the catchable
    :class:`NotificationDeliveryError` from :func:`deliver_notification`.
    """
    email = email.strip().lower()
    registration_number = medical_registration_number.strip()
    normalized_registration = normalize_registration_number(registration_number)
    if not normalized_registration:
        raise ValueError("A valid medical registration number is required")
    if not documents or {doc.document_type for doc in documents} != {
        "resume",
        "qualification",
        "registration",
    }:
        raise ValueError("Resume, qualification, and registration PDFs are required")

    access_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    application = DoctorApplication(
        full_name=full_name.strip(),
        email=email,
        phone=phone.strip(),
        specialization=specialization.strip(),
        medical_degree=medical_degree.strip(),
        medical_registration_number=registration_number,
        medical_registration_number_normalized=normalized_registration,
        state_medical_council=state_medical_council.strip(),
        experience_years=experience_years,
        current_clinic=current_clinic.strip(),
        clinic_address=clinic_address.strip(),
        languages_spoken=json.dumps(languages_spoken),
        bio=bio.strip(),
        status=DoctorApplicationStatus.PENDING.value,
        status_token_hash=_hash_token(access_token),
        status_token_expires_at=now + timedelta(days=30),
        created_by="public",
    )

    try:
        async with get_session_factory()() as session:
            async with session.begin():
                user_result = await session.execute(
                    select(User).where(func.lower(User.email) == email)
                )
                if user_result.scalar_one_or_none():
                    raise ValueError("Email already registered")

                active_statuses = [
                    DoctorApplicationStatus.PENDING.value,
                    DoctorApplicationStatus.UNDER_REVIEW.value,
                    DoctorApplicationStatus.MORE_INFORMATION_REQUIRED.value,
                ]
                duplicate_result = await session.execute(
                    select(DoctorApplication.id).where(
                        func.lower(DoctorApplication.email) == email,
                        DoctorApplication.status.in_(active_statuses),
                    )
                )
                if duplicate_result.scalar_one_or_none():
                    raise ValueError("An active application already exists for this email")

                registration_result = await session.execute(
                    select(DoctorApplication.id).where(
                        DoctorApplication.medical_registration_number_normalized
                        == normalized_registration,
                        DoctorApplication.status
                        != DoctorApplicationStatus.REJECTED.value,
                    )
                )
                if registration_result.scalar_one_or_none():
                    raise ValueError(
                        "A non-rejected application already exists for this registration number"
                    )

                session.add(application)
                await session.flush()

                session.add_all(
                    [
                        DoctorApplicationDocument(
                            application_id=application.id,
                            document_type=document.document_type,
                            storage_filename=document.storage_filename,
                            mime_type=document.mime_type,
                            size_bytes=document.size_bytes,
                            sha256=document.sha256,
                        )
                        for document in documents
                    ]
                )
                await session.flush()

    except IntegrityError as exc:
        # Concurrency safety: the pre-checks above cannot stop two simultaneous
        # inserts. The partial unique indexes (migration 007/008) are the real
        # serialization point; any conflict here means another submission won.
        if _is_named_constraint(
            exc,
            {
                "uq_doctor_applications_active_email",
                "uq_doctor_applications_nonrejected_registration",
                "uq_doctor_applications_normalized_registration",
                "ix_doctor_applications_status_token_hash",
            },
        ):
            raise ValueError(
                "An active application already exists for this email or registration number"
            ) from None
        raise

    # Transaction committed: only now may the applicant be told about it.
    notification = await _try_notify(
        "application_received",
        email,
        "MediSlot doctor application received",
        (
            f"Your application reference is {application.id}.\n\n"
            "To view its status, use this private access token in the "
            "X-Application-Access-Token header:\n"
            f"{access_token}\n\n"
            "This token expires in 30 days. Do not share it."
        ),
        idempotency_key=f"application-received:{application.id}",
        metadata={"application_reference": str(application.id)},
    )

    return {
        "application_reference": str(application.id),
        "status": DoctorApplicationStatus.PENDING.value,
        "message": "Application submitted. Status access details were emailed.",
        "notification_queued": notification.delivered,
    }


APPLICATION_TOKEN_LIFETIME = timedelta(days=30)
ACTIVATION_TOKEN_LIFETIME = timedelta(hours=48)


def _is_named_constraint(exc: IntegrityError, names: set[str]) -> bool:
    """Identify known uniqueness conflicts without exposing driver details."""
    original = exc.orig
    diagnostic = getattr(original, "diag", None)
    constraint_name = getattr(diagnostic, "constraint_name", None)
    if constraint_name in names:
        return True
    message = str(original)
    return any(name in message for name in names)


async def _try_notify(
    kind: str,
    to_address: str,
    subject: str,
    body: str,
    *,
    idempotency_key: str,
    metadata: dict[str, Any] | None = None,
) -> "NotificationResult":
    """Deliver a post-commit notification without ever aborting the caller.

    The state change has already committed by the time this runs, so a mail
    failure must not be reported as a failed state change. Exhausted retries are
    logged by the outbox module (never with token content) and reported back to
    the caller as ``delivered=False``.
    """
    try:
        return await deliver_notification(
            kind,
            to_address,
            subject,
            body,
            idempotency_key=idempotency_key,
            metadata=metadata,
        )
    except NotificationDeliveryError:
        return NotificationResult(delivered=False, attempts=0)


def _utc_datetime(value: datetime) -> datetime:
    """Normalize database datetimes for expiry comparisons."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _application_admin_dict(application: DoctorApplication) -> dict[str, Any]:
    """Serialize review fields without secrets or private storage names."""
    return {
        "id": str(application.id),
        "full_name": application.full_name,
        "email": application.email,
        "phone": application.phone,
        "specialization": application.specialization,
        "medical_degree": application.medical_degree,
        "medical_registration_number": application.medical_registration_number,
        "state_medical_council": application.state_medical_council,
        "experience_years": application.experience_years,
        "current_clinic": application.current_clinic,
        "clinic_address": application.clinic_address,
        "languages_spoken": json.loads(application.languages_spoken or "[]"),
        "bio": application.bio or "",
        "status": application.status,
        "credentials_verified": application.credentials_verified,
        "created_at": (
            application.created_at.isoformat()
            if application.created_at
            else None
        ),
        "admin_notes": application.admin_notes or "",
        "admin_rejection_reason": application.admin_rejection_reason or "",
        "admin_reviewed_at": (
            application.admin_reviewed_at.isoformat()
            if application.admin_reviewed_at
            else None
        ),
        "documents": [
            {
                "id": str(document.id),
                "document_type": document.document_type,
                "mime_type": document.mime_type,
                "size_bytes": document.size_bytes,
            }
            for document in application.documents
        ],
    }


def _application_id(value: str) -> UUID | None:
    try:
        return UUID(value)
    except (ValueError, TypeError, AttributeError):
        return None


async def list_doctor_applications(
    status: str | None = None,
    specialization: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List review-safe application data with bounded pagination."""
    if not 1 <= limit <= 100 or offset < 0:
        raise ValueError("Pagination must use limit 1-100 and non-negative offset")

    status_value = None
    if status:
        try:
            status_value = DoctorApplicationStatus(status).value
        except ValueError:
            raise ValueError("Invalid application status") from None

    async with get_session_factory()() as session:
        filters = []
        if status_value:
            filters.append(DoctorApplication.status == status_value)
        if specialization.strip():
            filters.append(
                DoctorApplication.specialization.ilike(
                    f"%{specialization.strip()}%"
                )
            )

        count_result = await session.execute(
            select(func.count()).select_from(DoctorApplication).where(*filters)
        )
        total = count_result.scalar_one()

        result = await session.execute(
            select(DoctorApplication)
            .options(selectinload(DoctorApplication.documents))
            .where(*filters)
            .order_by(DoctorApplication.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        applications = result.scalars().unique().all()

    return {
        "applications": [
            _application_admin_dict(application)
            for application in applications
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


async def get_doctor_application(application_id: str) -> dict[str, Any] | None:
    """Return one administrator-safe application record."""
    parsed_id = _application_id(application_id)
    if parsed_id is None:
        return None

    async with get_session_factory()() as session:
        result = await session.execute(
            select(DoctorApplication)
            .options(selectinload(DoctorApplication.documents))
            .where(DoctorApplication.id == parsed_id)
        )
        application = result.scalar_one_or_none()

    return _application_admin_dict(application) if application else None


async def get_doctor_application_status(
    application_id: str,
    access_token: str,
) -> dict[str, Any] | None:
    """Return status only when the caller proves possession of its emailed token."""
    parsed_id = _application_id(application_id)
    if parsed_id is None or not access_token:
        return None

    async with get_session_factory()() as session:
        result = await session.execute(
            select(DoctorApplication).where(DoctorApplication.id == parsed_id)
        )
        application = result.scalar_one_or_none()

    if not application or not secrets.compare_digest(
        application.status_token_hash,
        _hash_token(access_token),
    ):
        return None
    if _utc_datetime(application.status_token_expires_at) <= datetime.now(UTC):
        return None

    return {
        "application_reference": str(application.id),
        "status": application.status,
        "submitted_at": (
            application.created_at.isoformat()
            if application.created_at
            else None
        ),
        "admin_notes": application.admin_notes or "",
        "rejection_reason": application.admin_rejection_reason or "",
        "credentials_verified": application.credentials_verified,
    }


async def update_doctor_application(
    application_id: str,
    access_token: str,
    updates: dict[str, Any],
) -> dict[str, str]:
    """Accept applicant corrections only after more information was requested."""
    allowed_fields = {
        "full_name",
        "phone",
        "specialization",
        "medical_degree",
        "medical_registration_number",
        "state_medical_council",
        "experience_years",
        "current_clinic",
        "clinic_address",
        "languages_spoken",
        "bio",
    }
    if not updates or updates.keys() - allowed_fields:
        raise ValueError("No valid application fields supplied")

    parsed_id = _application_id(application_id)
    if parsed_id is None:
        raise ValueError("Application not found")

    try:
        async with get_session_factory()() as session:
            async with session.begin():
                result = await session.execute(
                    select(DoctorApplication)
                    .where(DoctorApplication.id == parsed_id)
                    .with_for_update()
                )
                application = result.scalar_one_or_none()
                if (
                    not application
                    or not secrets.compare_digest(
                        application.status_token_hash,
                        _hash_token(access_token),
                    )
                    or _utc_datetime(application.status_token_expires_at)
                    <= datetime.now(UTC)
                ):
                    raise ValueError("Application not found")
                if (
                    application.status
                    != DoctorApplicationStatus.MORE_INFORMATION_REQUIRED.value
                ):
                    raise ValueError(
                        "Application is not awaiting applicant information"
                    )

                if "medical_registration_number" in updates:
                    registration_number = str(
                        updates["medical_registration_number"]
                    ).strip()
                    normalized_registration = normalize_registration_number(
                        registration_number
                    )
                    if not normalized_registration:
                        raise ValueError(
                            "A valid medical registration number is required"
                        )
                    # Advisory pre-check for a friendly message only; the partial
                    # unique index remains the authoritative guard.
                    duplicate = await session.execute(
                        select(DoctorApplication.id).where(
                            DoctorApplication.medical_registration_number_normalized
                            == normalized_registration,
                            DoctorApplication.id != parsed_id,
                            DoctorApplication.status
                            != DoctorApplicationStatus.REJECTED.value,
                        )
                    )
                    if duplicate.scalar_one_or_none():
                        raise ValueError(
                            "Medical registration number already in use"
                        )
                    updates["medical_registration_number"] = registration_number
                    updates[
                        "medical_registration_number_normalized"
                    ] = normalized_registration

                for field, value in updates.items():
                    if field == "languages_spoken":
                        value = json.dumps(value)
                    elif isinstance(value, str):
                        value = value.strip()
                    setattr(application, field, value)
                application.status = DoctorApplicationStatus.PENDING.value
                application.admin_notes = None

                await session.flush()
    except IntegrityError as exc:
        if _is_named_constraint(
            exc,
            {
                "uq_doctor_applications_nonrejected_registration",
                "uq_doctor_applications_normalized_registration",
            },
        ):
            raise ValueError(
                "Medical registration number already in use"
            ) from None
        raise

    return {
        "application_reference": str(application.id),
        "status": application.status,
    }


async def mark_doctor_application_under_review(
    application_id: str,
    reviewer_id: UUID,
) -> dict[str, str]:
    """Move a pending or resubmitted application into administrator review."""
    parsed_id = _application_id(application_id)
    if parsed_id is None:
        raise ValueError("Application not found")

    async with get_session_factory()() as session:
        async with session.begin():
            result = await session.execute(
                select(DoctorApplication)
                .where(DoctorApplication.id == parsed_id)
                .with_for_update()
            )
            application = result.scalar_one_or_none()
            if not application:
                raise ValueError("Application not found")
            if application.status not in {
                DoctorApplicationStatus.PENDING.value,
                DoctorApplicationStatus.MORE_INFORMATION_REQUIRED.value,
            }:
                raise ValueError("Application cannot be moved to review")

            application.status = DoctorApplicationStatus.UNDER_REVIEW.value
            application.admin_reviewer_id = reviewer_id
            application.admin_reviewed_at = datetime.now(UTC)
            await session.flush()

    return {"application_reference": str(application.id), "status": application.status}


async def request_more_information(
    application_id: str,
    reviewer_id: UUID,
    message: str,
) -> dict[str, str]:
    """Ask the applicant for corrections while retaining the existing account state."""
    note = message.strip()
    if not note:
        raise ValueError("A request message is required")
    parsed_id = _application_id(application_id)
    if parsed_id is None:
        raise ValueError("Application not found")

    async with get_session_factory()() as session:
        async with session.begin():
            result = await session.execute(
                select(DoctorApplication)
                .where(DoctorApplication.id == parsed_id)
                .with_for_update()
            )
            application = result.scalar_one_or_none()
            if not application:
                raise ValueError("Application not found")
            if application.status != DoctorApplicationStatus.UNDER_REVIEW.value:
                raise ValueError("Application is not under review")

            application.status = (
                DoctorApplicationStatus.MORE_INFORMATION_REQUIRED.value
            )
            application.admin_notes = note
            application.admin_reviewer_id = reviewer_id
            application.admin_reviewed_at = datetime.now(UTC)
            await session.flush()

    # Post-commit: only notify once the transition is durable.
    notification = await _try_notify(
        "application_more_information_required",
        application.email,
        "MediSlot needs more information",
        (
            f"Your application reference is {application.id}.\n\n"
            f"Administrator message:\n{note}"
        ),
        idempotency_key=f"application-more-info:{application.id}",
        metadata={"application_reference": str(application.id)},
    )

    return {
        "application_reference": str(application.id),
        "status": application.status,
        "notification_queued": notification.delivered,
    }


async def verify_doctor_application_credentials(
    application_id: str,
    reviewer_id: UUID,
    verified: bool,
) -> dict[str, Any]:
    """Record an explicit administrator review of uploaded credentials.

    This is the *only* path that makes a doctor bookable. Approving an
    application creates an account; activation lets the doctor sign in; neither
    of those grants clinical clearance. When verification is recorded before
    activation the DoctorProfile stays inactive, and
    :func:`activate_doctor_account` preserves that state.
    """
    parsed_id = _application_id(application_id)
    if parsed_id is None:
        raise ValueError("Application not found")

    async with get_session_factory()() as session:
        async with session.begin():
            result = await session.execute(
                select(DoctorApplication)
                .options(selectinload(DoctorApplication.documents))
                .where(DoctorApplication.id == parsed_id)
                .with_for_update()
            )
            application = result.scalar_one_or_none()
            if not application:
                raise ValueError("Application not found")
            if application.status not in {
                DoctorApplicationStatus.PENDING.value,
                DoctorApplicationStatus.UNDER_REVIEW.value,
                DoctorApplicationStatus.MORE_INFORMATION_REQUIRED.value,
                DoctorApplicationStatus.APPROVED.value,
            }:
                raise ValueError(
                    "Application credentials cannot be changed after a decision"
                )
            if application.status == DoctorApplicationStatus.APPROVED.value and (
                application.credentials_verified or not verified
            ):
                # Post-approval this endpoint may only *grant* clearance. Revoking
                # clearance from an approved doctor is an administrative action
                # that must stay out of the applicant-facing approval record.
                raise ValueError(
                    "Application credentials cannot be changed after a decision"
                )
            required_types = {"qualification", "registration"}
            available_types = {
                document.document_type for document in application.documents
            }
            if verified and not required_types.issubset(available_types):
                raise ValueError("Required qualification evidence is missing")

            reviewed_at = datetime.now(UTC)
            # Auditable record of who verified, and when.
            application.credentials_verified = verified
            application.credentials_reviewed_at = reviewed_at
            application.credentials_reviewer_id = reviewer_id

            # Propagate clearance to the bookable profile when one exists.
            if application.user_id is not None:
                profile_result = await session.execute(
                    select(DoctorProfile)
                    .where(DoctorProfile.user_id == application.user_id)
                    .with_for_update()
                )
                doctor_profile = profile_result.scalar_one_or_none()
                if doctor_profile is not None:
                    _apply_credential_verification(
                        doctor_profile,
                        verified=verified,
                        reviewer_id=reviewer_id,
                        reviewed_at=reviewed_at,
                    )
            await session.flush()

    return {
        "application_reference": str(application.id),
        "credentials_verified": application.credentials_verified,
        "credentials_reviewer_id": str(reviewer_id),
        "credentials_reviewed_at": (
            application.credentials_reviewed_at.isoformat()
            if application.credentials_reviewed_at
            else None
        ),
    }


def _apply_credential_verification(
    doctor_profile: DoctorProfile,
    *,
    verified: bool,
    reviewer_id: UUID,
    reviewed_at: datetime,
) -> None:
    """Copy an administrator verification decision onto the bookable profile.

    Activation status (``is_active``) is intentionally untouched: revoked
    credentials must block booking without locking the doctor out of their own
    account.
    """
    doctor_profile.credentials_verified = verified
    doctor_profile.credentials_verified_at = reviewed_at
    doctor_profile.credentials_verified_by = reviewer_id


async def reject_doctor_application(
    application_id: str,
    reviewer_id: UUID,
    reason: str,
) -> dict[str, str]:
    """Reject an application with an auditable reason."""
    rejection_reason = reason.strip()
    if not rejection_reason:
        raise ValueError("A rejection reason is required")
    parsed_id = _application_id(application_id)
    if parsed_id is None:
        raise ValueError("Application not found")

    async with get_session_factory()() as session:
        async with session.begin():
            result = await session.execute(
                select(DoctorApplication)
                .where(DoctorApplication.id == parsed_id)
                .with_for_update()
            )
            application = result.scalar_one_or_none()
            if not application:
                raise ValueError("Application not found")
            if application.status not in {
                DoctorApplicationStatus.PENDING.value,
                DoctorApplicationStatus.UNDER_REVIEW.value,
                DoctorApplicationStatus.MORE_INFORMATION_REQUIRED.value,
            }:
                raise ValueError("Application cannot be rejected in its current state")

            application.status = DoctorApplicationStatus.REJECTED.value
            application.admin_rejection_reason = rejection_reason
            application.admin_reviewer_id = reviewer_id
            application.admin_reviewed_at = datetime.now(UTC)
            await session.flush()

    notification = await _try_notify(
        "application_rejected",
        application.email,
        "MediSlot doctor application update",
        (
            f"Your application reference is {application.id}.\n\n"
            f"Decision:\n{rejection_reason}"
        ),
        idempotency_key=f"application-rejected:{application.id}",
        metadata={"application_reference": str(application.id)},
    )

    return {
        "application_reference": str(application.id),
        "status": application.status,
        "notification_queued": notification.delivered,
    }


async def approve_doctor_application(
    application_id: str,
    reviewer_id: UUID,
) -> dict[str, Any]:
    """Approve an application and create an inactive doctor account.

    Approval records the hiring decision. It does **not** grant clinical
    clearance: ``credentials_verified`` must already have been recorded by an
    administrator, and the resulting profile is bookable only when that flag is
    true. Activation (setting a password) still leaves the profile inactive
    until verification exists.
    """
    parsed_id = _application_id(application_id)
    if parsed_id is None:
        raise ValueError("Application not found")

    activation_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)

    try:
        async with get_session_factory()() as session:
            async with session.begin():
                result = await session.execute(
                    select(DoctorApplication)
                    .where(DoctorApplication.id == parsed_id)
                    .with_for_update()
                )
                application = result.scalar_one_or_none()
                if not application:
                    raise ValueError("Application not found")
                if application.status != DoctorApplicationStatus.UNDER_REVIEW.value:
                    raise ValueError("Only applications under review can be approved")
                if not application.credentials_verified:
                    raise ValueError(
                        "Credentials must be verified before approval"
                    )
                if application.credentials_reviewer_id is None or (
                    application.credentials_reviewed_at is None
                ):
                    # Verification without an auditor record is not verifiable;
                    # refuse rather than create unattributable clearance.
                    raise ValueError(
                        "Credentials must be verified by an administrator "
                        "before approval"
                    )
                if application.user_id is not None:
                    raise ValueError("Application has already created a doctor account")

                existing_user = await session.execute(
                    select(User)
                    .where(func.lower(User.email) == application.email.lower())
                    .with_for_update()
                )
                if existing_user.scalar_one_or_none():
                    raise ValueError("Email already registered")

                doctor_user = User(
                    email=application.email.lower(),
                    password_hash=hash_password(secrets.token_urlsafe(48)),
                    role="doctor",
                    is_active=False,
                )
                session.add(doctor_user)
                await session.flush()

                doctor_profile = DoctorProfile(
                    user_id=doctor_user.id,
                    name=application.full_name,
                    phone=application.phone,
                    specialization=application.specialization,
                    experience_years=application.experience_years,
                    location=application.clinic_address or application.current_clinic,
                    languages=application.languages_spoken,
                    bio=application.bio or "",
                    is_active=False,
                    # Carry the administrator's decision and its audit trail so
                    # the profile can be enabled for booking at activation.
                    credentials_verified=application.credentials_verified,
                    credentials_verified_at=application.credentials_reviewed_at,
                    credentials_verified_by=application.credentials_reviewer_id,
                )
                session.add(doctor_profile)
                await session.flush()

                session.add(
                    DoctorInvitation(
                        doctor_id=doctor_profile.id,
                        code=_hash_token(activation_token),
                        used=False,
                        expires_at=now + ACTIVATION_TOKEN_LIFETIME,
                    )
                )
                application.user_id = doctor_user.id
                application.status = DoctorApplicationStatus.APPROVED.value
                application.admin_reviewer_id = reviewer_id
                application.admin_reviewed_at = now
                await session.flush()
    except IntegrityError as exc:
        if _is_named_constraint(
            exc,
            {
                "ix_users_email_unique",
                "uq_users_email",
                "ix_doctor_profiles_user_id",
                "uq_doctor_profiles_user_id",
            },
        ):
            raise ValueError("A doctor account already exists for this email") from None
        raise

    # Post-commit delivery. If it fails the account and invitation are still
    # valid; recovery is handled by pending_activation_deliveries().
    notification = await _try_notify(
        "doctor_activation_invitation",
        application.email,
        "Activate your MediSlot doctor account",
        (
            "Your doctor application was approved. Set your password "
            "using this single-use activation token:\n\n"
            f"{activation_token}\n\n"
            "The token expires in 48 hours. Do not share it."
        ),
        idempotency_key=f"doctor-activation:{application.id}",
        metadata={
            "application_reference": str(application.id),
            "doctor_id": str(doctor_profile.id),
        },
    )

    return {
        "application_reference": str(application.id),
        "doctor_id": str(doctor_profile.id),
        "status": application.status,
        "credentials_verified": application.credentials_verified,
        "notification_queued": notification.delivered,
    }


async def activate_doctor_account(
    activation_token: str,
    password: str,
) -> dict[str, Any]:
    """Consume one valid invitation and set the doctor's own password.

    Activation is independent of clinical verification: a doctor can activate
    their account (and sign in) while ``doctor_profiles.is_active`` stays false,
    which keeps them out of listings and out of booking.
    """
    if not activation_token or len(activation_token) > 128:
        raise ValueError("Invalid or expired activation token")
    if len(password) < 8 or len(password) > 128:
        raise ValueError("Password must contain 8-128 characters")

    now = datetime.now(UTC)
    async with get_session_factory()() as session:
        async with session.begin():
            result = await session.execute(
                select(DoctorInvitation)
                .where(DoctorInvitation.code == _hash_token(activation_token))
                .with_for_update()
            )
            invitation = result.scalar_one_or_none()
            if (
                not invitation
                or invitation.used
                or _utc_datetime(invitation.expires_at) <= now
            ):
                raise ValueError("Invalid or expired activation token")

            profile_result = await session.execute(
                select(DoctorProfile)
                .where(DoctorProfile.id == invitation.doctor_id)
                .with_for_update()
            )
            doctor_profile = profile_result.scalar_one_or_none()
            if not doctor_profile:
                raise ValueError("Invalid or expired activation token")

            user_result = await session.execute(
                select(User)
                .where(User.id == doctor_profile.user_id)
                .with_for_update()
            )
            user = user_result.scalar_one_or_none()
            if not user or user.role != "doctor" or user.is_active:
                raise ValueError("Invalid or expired activation token")

            # The originating application holds the administrator verification
            # decision; the profile copy is kept in sync with it.
            application_result = await session.execute(
                select(DoctorApplication)
                .where(DoctorApplication.user_id == user.id)
                .with_for_update()
            )
            application = application_result.scalar_one_or_none()
            verified = bool(
                application is not None and application.credentials_verified
            )

            password_hash = hash_password(password)
            user.password_hash = password_hash
            user.is_active = True
            # Activation grants *account* access only. Bookability requires
            # administrator-verified clinical credentials; an unverified doctor
            # activates successfully but stays out of listings and booking.
            doctor_profile.credentials_verified = verified
            if verified and application.credentials_reviewer_id is not None:
                doctor_profile.credentials_verified_at = (
                    application.credentials_reviewed_at
                )
                doctor_profile.credentials_verified_by = (
                    application.credentials_reviewer_id
                )
            doctor_profile.is_active = verified
            invitation.used = True
            invitation.used_at = now
            await session.flush()

            if application is not None:
                application.activated_at = now
                await session.flush()

    return {
        "message": (
            "Doctor account activated. You may now sign in."
            if doctor_profile.is_active
            else (
                "Doctor account activated. You may sign in, but your profile stays "
                "unbookable until an administrator verifies your medical "
                "registration evidence."
            )
        ),
        "bookable": doctor_profile.is_active,
        "credentials_verified": bool(doctor_profile.credentials_verified),
    }


async def pending_activation_deliveries(limit: int = 50) -> list[dict[str, str]]:
    """List invitations whose activation email may never have reached the doctor.

    This is the recovery path for audit finding 4: a failed post-commit email
    does not invalidate the invitation, so an operator (or a scheduled job) can
    find accounts that are approved but not yet activated and re-notify them by
    issuing a fresh single-use token via :func:`reissue_activation_invitation`.
    """
    if not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")

    now = datetime.now(UTC)
    async with get_session_factory()() as session:
        result = await session.execute(
            select(DoctorInvitation, DoctorProfile, User)
            .join(DoctorProfile, DoctorInvitation.doctor_id == DoctorProfile.id)
            .join(User, DoctorProfile.user_id == User.id)
            .where(
                DoctorInvitation.used.is_(False),
                DoctorInvitation.expires_at > now,
                User.is_active.is_(False),
            )
            .order_by(DoctorInvitation.created_at.asc())
            .limit(limit)
        )
        rows = result.all()

    return [
        {
            "doctor_id": str(profile.id),
            "email": user.email,
            "invitation_id": str(invitation.id),
            "expires_at": _utc_datetime(invitation.expires_at).isoformat(),
        }
        for invitation, profile, user in rows
    ]


async def reissue_activation_invitation(doctor_id: str) -> dict[str, str]:
    """Replace unusable outstanding invitations with one fresh token and email it.

    Safe to call repeatedly: all previous unused invitations for the doctor are
    invalidated in the same transaction, so only the newest token can be used.
    """
    parsed_id = _application_id(doctor_id)
    if parsed_id is None:
        raise ValueError("Doctor not found")

    activation_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)

    async with get_session_factory()() as session:
        async with session.begin():
            profile_result = await session.execute(
                select(DoctorProfile)
                .where(DoctorProfile.id == parsed_id)
                .with_for_update()
            )
            doctor_profile = profile_result.scalar_one_or_none()
            if doctor_profile is None:
                raise ValueError("Doctor not found")

            user_result = await session.execute(
                select(User)
                .where(User.id == doctor_profile.user_id)
                .with_for_update()
            )
            user = user_result.scalar_one_or_none()
            if user is None or user.role != "doctor":
                raise ValueError("Doctor not found")
            if user.is_active:
                raise ValueError("Doctor account is already activated")

            outstanding = await session.execute(
                select(DoctorInvitation).where(
                    DoctorInvitation.doctor_id == doctor_profile.id,
                    DoctorInvitation.used.is_(False),
                )
            )
            for old_invitation in outstanding.scalars().all():
                old_invitation.used = True
                old_invitation.used_at = now

            session.add(
                DoctorInvitation(
                    doctor_id=doctor_profile.id,
                    code=_hash_token(activation_token),
                    used=False,
                    expires_at=now + ACTIVATION_TOKEN_LIFETIME,
                )
            )
            await session.flush()
            email = user.email

    notification = await _try_notify(
        "doctor_activation_reissued",
        email,
        "Activate your MediSlot doctor account",
        (
            "A new single-use activation token has been issued for your MediSlot "
            "doctor account. Set your password using:\n\n"
            f"{activation_token}\n\n"
            "The token expires in 48 hours. Do not share it."
        ),
        idempotency_key=f"doctor-activation-reissue:{doctor_profile.id}:{now.isoformat()}",
        metadata={"doctor_id": str(doctor_profile.id)},
    )

    return {
        "doctor_id": str(doctor_profile.id),
        "notification_queued": notification.delivered,
    }


async def list_doctors(
    search_query: str = "",
    specialization_filter: str = "",
    *,
    bookable_only: bool = True,
):
    """List doctors as seen by a caller.

    A doctor is public only when the account is active *and* an administrator has
    verified the medical registration evidence. Unverified doctors are excluded
    here, not in the frontend.

    ``bookable_only=False`` is for administrator screens: those must also see
    inactive and unverified doctors in order to act on them.
    """
    async with get_session_factory()() as session:
        query = (
            select(DoctorProfile)
            .options(joinedload(DoctorProfile.user))
        )
        if bookable_only:
            query = query.where(
                DoctorProfile.is_active == True,  # noqa: E712 (SQL expression)
                DoctorProfile.credentials_verified == True,  # noqa: E712
            )

        if search_query:
            like_query = f"%{search_query.strip()}%"
            query = query.where(
                DoctorProfile.name.ilike(like_query)
                | DoctorProfile.specialization.ilike(like_query)
            )

        if specialization_filter:
            query = query.where(
                DoctorProfile.specialization.ilike(
                    f"%{specialization_filter.strip()}%"
                )
            )

        result = await session.execute(query)
        doctors = result.scalars().unique().all()

        return [_doctor_to_dict(doctor) for doctor in doctors]


async def get_doctor(doctor_id: str, *, require_bookable: bool = True):
    """Retrieve one doctor profile by ID.

    ``require_bookable`` (the default) hides unverified or inactive profiles so a
    caller cannot bypass the listing filter by guessing a profile ID.
    """
    parsed_id = _application_id(doctor_id) if isinstance(doctor_id, str) else doctor_id
    if parsed_id is None:
        return None

    async with get_session_factory()() as session:
        query = (
            select(DoctorProfile)
            .options(joinedload(DoctorProfile.user))
            .where(DoctorProfile.id == parsed_id)
        )
        if require_bookable:
            query = query.where(
                DoctorProfile.is_active == True,  # noqa: E712 (SQL expression)
                DoctorProfile.credentials_verified == True,  # noqa: E712
            )

        result = await session.execute(query)
        doctor = result.scalar_one_or_none()

        if not doctor:
            return None

        return _doctor_to_dict(doctor)


async def create_doctor(
    email,
    password,
    full_name,
    phone,
    specialization,
    experience_years,
    location,
    tone="blue",
    slot_minutes=30,
):
    """Create a doctor account from an admin operation."""
    async with get_session_factory()() as session:
        result = await session.execute(
            select(User).where(User.email == email)
        )

        if result.scalar_one_or_none():
            raise ValueError("Email already registered")

        user = User(
            email=email,
            password_hash=hash_password(password),
            role="doctor",
            is_active=True,
        )
        session.add(user)
        await session.flush()

        doctor = DoctorProfile(
            user_id=user.id,
            name=full_name,
            phone=phone,
            specialization=specialization,
            experience_years=experience_years,
            location=location,
            tone=tone,
            slot_minutes=slot_minutes,
            # Created out-of-band by an administrator, but clinical clearance is
            # still a separate verification step; an unverified doctor is not
            # bookable and does not appear in public listings.
            is_active=False,
            credentials_verified=False,
        )
        session.add(doctor)
        await session.flush()

        auth = await _create_access_session(session, user)

        await session.commit()

        return {
            "access_token": auth["access_token"],
            "token_type": "bearer",
            "user": _create_user_response(user, full_name),
            "session_token": auth["session_token"],
            "csrf_token": auth["csrf_token"],
        }


async def toggle_doctor_status(doctor_id: str, activate: bool | None = None):
    """Activate or deactivate a doctor's bookability.

    ``activate=None`` flips the current state. Activation is refused unless
    credentials were explicitly verified, so an administrator cannot make an
    unverified doctor bookable through this toggle.
    """
    parsed_id = _application_id(doctor_id) if isinstance(doctor_id, str) else doctor_id
    if parsed_id is None:
        raise ValueError("Doctor not found")

    async with get_session_factory()() as session:
        result = await session.execute(
            select(DoctorProfile).where(
                DoctorProfile.id == parsed_id
            )
        )
        doctor = result.scalar_one_or_none()

        if not doctor:
            raise ValueError("Doctor not found")

        if activate is None:
            activate = not doctor.is_active

        if activate and not doctor.credentials_verified:
            raise ValueError(
                "Doctor credentials are not verified; verify them before "
                "enabling booking"
            )

        doctor.is_active = activate

        await session.commit()

        return {
            "id": str(doctor.id),
            "isActive": bool(activate),
            "active": bool(activate),
        }


# Administrator-editable profile fields and their accepted types. Anything
# outside this allow-list is ignored so an admin cannot rewrite, e.g., rating,
# review_count or credentials_verified through the generic update endpoint.
_DOCTOR_UPDATE_FIELDS: dict[str, type] = {
    "name": str,
    "phone": str,
    "specialization": str,
    "location": str,
    "tone": str,
    "bio": str,
    "languages": str,
    "experience_years": int,
    "slot_minutes": int,
}


async def update_doctor(doctor_id: str, updates: dict[str, object]) -> dict:
    """Persist an administrator's edits to a doctor profile.

    Only fields in the allow-list are written. Raises ``ValueError`` for an
    unknown doctor, for no recognised fields, or for values the model rejects
    (e.g. ``slot_minutes`` outside 5-120), so the route can answer 404/400/409
    instead of claiming a save that never happened.
    """
    changes = {
        key: value
        for key, value in updates.items()
        if key in _DOCTOR_UPDATE_FIELDS and value is not None
    }

    if not changes:
        raise ValueError("No valid fields to update")

    for key, value in changes.items():
        expected = _DOCTOR_UPDATE_FIELDS[key]
        if not isinstance(value, expected) or isinstance(value, bool):
            raise ValueError(f"Field '{key}' must be of type {expected.__name__}")

    parsed_id = _application_id(doctor_id) if isinstance(doctor_id, str) else doctor_id
    if parsed_id is None:
        raise ValueError("Doctor not found")

    async with get_session_factory()() as session:
        result = await session.execute(
            select(DoctorProfile).where(DoctorProfile.id == parsed_id)
        )
        doctor = result.scalar_one_or_none()

        if not doctor:
            raise ValueError("Doctor not found")

        for key, value in changes.items():
            setattr(doctor, key, value)

        try:
            await session.commit()
        except ValueError:
            # SQLModel's validators raise ValueError for out-of-range values.
            await session.rollback()
            raise

        return {
            "id": str(doctor.id),
            "updated_fields": sorted(changes),
            "updatedFields": sorted(changes),
        }


async def list_patients():
    """List patient profiles for administrative use."""
    async with get_session_factory()() as session:
        result = await session.execute(
            select(PatientProfile)
            .options(joinedload(PatientProfile.user))
            .join(User, PatientProfile.user_id == User.id)
            .where(User.role == "patient")
        )

        patients = result.scalars().unique().all()

        return [
            {
                "id": str(
                    getattr(patient, "patient_id", patient.user_id)
                ),
                "name": patient.name,
                "email": (
                    patient.user.email
                    if patient.user
                    else None
                ),
                "phone": patient.phone,
                "is_active": (
                    patient.user.is_active
                    if patient.user
                    else None
                ),
            }
            for patient in patients
        ]

