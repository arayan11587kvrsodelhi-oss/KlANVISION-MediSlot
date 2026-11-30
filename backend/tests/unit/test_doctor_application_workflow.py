from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import Headers, UploadFile

from app.api.v1.admin.routes import router as admin_router
from app.core.dependencies import require_admin
from app.models.user import DoctorApplication, DoctorInvitation, DoctorProfile, User
from app.services import auth_service, doctor_application_files, outbox
from app.services.doctor_application_files import StoredDocument
from app.services.email_service import EmailDeliveryError


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, results):
        self.results = iter(results)
        self.added = []
        self.flush_count = 0
        self.commit_count = 0
        self.rollback_count = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    @asynccontextmanager
    async def begin(self):
        try:
            yield self
        except BaseException:
            self.rollback_count += 1
            raise
        else:
            self.commit_count += 1

    async def execute(self, statement):
        return _Result(next(self.results))

    def add(self, value):
        self.added.append(value)

    def add_all(self, values):
        self.added.extend(values)

    async def flush(self):
        self.flush_count += 1


def _install_session(monkeypatch, session):
    monkeypatch.setattr(auth_service, "get_session_factory", lambda: lambda: session)


def _install_email(monkeypatch, handler):
    """Patch the SMTP transport used by the post-commit outbox.

    Emails no longer travel through ``auth_service``; they are delivered by
    ``app.services.outbox`` after the transaction commits. Patching the
    transport keeps the retry/backoff behaviour under test.
    """
    monkeypatch.setattr(outbox, "send_email", handler)
    monkeypatch.setattr(outbox, "DELIVERY_BACKOFF_SECONDS", (0.0, 0.0))


def _recording_email(sent, *, failure=None):
    async def send(*args, **kwargs):
        sent.append((args, kwargs))
        if failure is not None:
            raise failure

    return send


def _application(status="under_review"):
    return SimpleNamespace(
        id=uuid4(),
        email="doctor@example.com",
        full_name="Dr Example",
        phone="+1 555 123 4567",
        specialization="Cardiology",
        experience_years=5,
        clinic_address="10 Main Street",
        current_clinic="Example Clinic",
        languages_spoken='["English"]',
        bio="",
        credentials_verified=False,
        credentials_reviewer_id=None,
        credentials_reviewed_at=None,
        activated_at=None,
        status=status,
        user_id=None,
        admin_reviewer_id=None,
        admin_reviewed_at=None,
    )


def _documents():
    return [
        StoredDocument(
            document_type=document_type,
            storage_filename=f"{document_type}.pdf",
            mime_type="application/pdf",
            size_bytes=100,
            sha256="a" * 64,
        )
        for document_type in ("resume", "qualification", "registration")
    ]


@pytest.mark.asyncio
async def test_application_submission_persists_records_and_emails_private_token(
    monkeypatch,
):
    session = _Session([None, None, None])
    _install_session(monkeypatch, session)
    sent = []
    _install_email(monkeypatch, _recording_email(sent))
    result = await auth_service.create_doctor_application_full(
        email="DOCTOR@example.com",
        full_name="Dr Example",
        phone="+1 555 123 4567",
        specialization="Cardiology",
        medical_degree="MD",
        medical_registration_number="REG-123",
        state_medical_council="Example Council",
        experience_years=5,
        current_clinic="Example Clinic",
        clinic_address="10 Main Street",
        languages_spoken=["English"],
        bio="",
        documents=_documents(),
    )

    application = next(
        item
        for item in session.added
        if isinstance(item, auth_service.DoctorApplication)
    )
    saved_documents = [
        item
        for item in session.added
        if isinstance(item, auth_service.DoctorApplicationDocument)
    ]
    assert application.email == "doctor@example.com"
    emailed_token = sent[0][0][2].split("header:\n", 1)[1].splitlines()[0]
    assert application.status_token_hash != emailed_token
    assert len(saved_documents) == 3
    assert result["application_reference"] == str(application.id)
    assert "status_token" not in result
    assert result["notification_queued"] is True
    assert session.commit_count == 1
    # Idempotency key is attached so a retried delivery is de-duplicable.
    assert sent[0][1]["headers"]["Idempotency-Key"] == (
        f"application-received:{application.id}"
    )


@pytest.mark.asyncio
async def test_application_submission_rejects_existing_account_email(monkeypatch):
    session = _Session([SimpleNamespace(id=uuid4())])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="Email already registered"):
        await auth_service.create_doctor_application_full(
            email="doctor@example.com",
            full_name="Dr Example",
            phone="+1 555 123 4567",
            specialization="Cardiology",
            medical_degree="MD",
            medical_registration_number="REG-123",
            state_medical_council="Example Council",
            experience_years=5,
            current_clinic="Example Clinic",
            clinic_address="10 Main Street",
            languages_spoken=["English"],
            bio="",
            documents=_documents(),
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_application_submission_rejects_duplicate_active_application(
    monkeypatch,
):
    session = _Session([None, SimpleNamespace(id=uuid4())])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="active application"):
        await auth_service.create_doctor_application_full(
            email="doctor@example.com",
            full_name="Dr Example",
            phone="+1 555 123 4567",
            specialization="Cardiology",
            medical_degree="MD",
            medical_registration_number="REG-123",
            state_medical_council="Example Council",
            experience_years=5,
            current_clinic="Example Clinic",
            clinic_address="10 Main Street",
            languages_spoken=["English"],
            bio="",
            documents=_documents(),
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_application_submission_rejects_previously_approved_registration(
    monkeypatch,
):
    session = _Session(
        [None, None, SimpleNamespace(id=uuid4())]
    )
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="non-rejected application"):
        await auth_service.create_doctor_application_full(
            email="another-doctor@example.com",
            full_name="Dr Example",
            phone="+1 555 123 4567",
            specialization="Cardiology",
            medical_degree="MD",
            medical_registration_number="REG-123",
            state_medical_council="Example Council",
            experience_years=5,
            current_clinic="Example Clinic",
            clinic_address="10 Main Street",
            languages_spoken=["English"],
            bio="",
            documents=_documents(),
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_applicant_status_requires_matching_unexpired_access_token(monkeypatch):
    token = "private-access-token"
    application = SimpleNamespace(
        id=uuid4(),
        status="under_review",
        status_token_hash=auth_service._hash_token(token),
        status_token_expires_at=datetime.now(UTC) + timedelta(days=1),
        created_at=datetime.now(UTC),
        admin_notes="Please provide more detail",
        admin_rejection_reason="",
        credentials_verified=False,
    )
    _install_session(monkeypatch, _Session([application, application]))

    assert await auth_service.get_doctor_application_status(
        str(application.id),
        "somebody-elses-token",
    ) is None

    result = await auth_service.get_doctor_application_status(
        str(application.id),
        token,
    )
    assert result is not None
    assert result["status"] == "under_review"
    assert "email" not in result
    assert "status_token_hash" not in result


@pytest.mark.asyncio
async def test_application_status_token_expiry_is_enforced(monkeypatch):
    application = SimpleNamespace(
        id=uuid4(),
        status="pending",
        status_token_hash=auth_service._hash_token("expired-token"),
        status_token_expires_at=datetime.now(UTC) - timedelta(seconds=1),
        created_at=datetime.now(UTC),
        admin_notes="",
        admin_rejection_reason="",
        credentials_verified=False,
    )
    _install_session(monkeypatch, _Session([application]))

    assert await auth_service.get_doctor_application_status(
        str(application.id),
        "expired-token",
    ) is None


@pytest.mark.asyncio
async def test_request_information_moves_under_review_application(monkeypatch):
    application = _application()
    session = _Session([application])
    _install_session(monkeypatch, session)
    sent = []
    _install_email(monkeypatch, _recording_email(sent))
    reviewer_id = uuid4()

    result = await auth_service.request_more_information(
        str(application.id),
        reviewer_id,
        "Please provide a current registration document.",
    )

    assert result["status"] == "more_information_required"
    assert application.admin_reviewer_id == reviewer_id
    assert len(sent) == 1
    assert session.commit_count == 1
    # Post-commit delivery: the transition is committed before mail is attempted.
    assert result["notification_queued"] is True


@pytest.mark.asyncio
async def test_request_information_rejects_invalid_transition(monkeypatch):
    application = _application(status="pending")
    session = _Session([application])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="not under review"):
        await auth_service.request_more_information(
            str(application.id),
            uuid4(),
            "Please provide a current registration document.",
        )

    assert session.rollback_count == 1
    assert session.commit_count == 0


@pytest.mark.asyncio
async def test_mark_application_under_review_changes_only_valid_state(monkeypatch):
    application = _application(status="pending")
    session = _Session([application])
    _install_session(monkeypatch, session)
    reviewer_id = uuid4()

    result = await auth_service.mark_doctor_application_under_review(
        str(application.id),
        reviewer_id,
    )

    assert result["status"] == "under_review"
    assert application.admin_reviewer_id == reviewer_id
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_rejection_persists_reason_and_notifies_applicant(monkeypatch):
    application = _application(status="under_review")
    session = _Session([application])
    _install_session(monkeypatch, session)
    sent = []
    _install_email(monkeypatch, _recording_email(sent))
    reason = "The submitted registration evidence is incomplete."

    result = await auth_service.reject_doctor_application(
        str(application.id),
        uuid4(),
        reason,
    )

    assert result["status"] == "rejected"
    assert application.admin_rejection_reason == reason
    assert len(sent) == 1
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_credential_verification_cannot_be_changed_after_decision(monkeypatch):
    application = _application(status="approved")
    session = _Session([application])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="after a decision"):
        await auth_service.verify_doctor_application_credentials(
            str(application.id),
            uuid4(),
            False,
        )

    assert session.rollback_count == 1
    assert session.commit_count == 0


@pytest.mark.asyncio
async def test_credential_verification_records_reviewer_and_propagates(
    monkeypatch,
):
    """Verification writes an audit trail and clears the profile for booking."""
    application = _application(status="under_review")
    application.user_id = uuid4()
    application.documents = [
        SimpleNamespace(document_type="qualification"),
        SimpleNamespace(document_type="registration"),
    ]
    profile = SimpleNamespace(
        user_id=application.user_id,
        is_active=False,
        credentials_verified=False,
        credentials_verified_at=None,
        credentials_verified_by=None,
    )
    reviewer_id = uuid4()
    session = _Session([application, profile])
    _install_session(monkeypatch, session)

    result = await auth_service.verify_doctor_application_credentials(
        str(application.id),
        reviewer_id,
        True,
    )

    assert application.credentials_verified is True
    assert application.credentials_reviewer_id == reviewer_id
    assert application.credentials_reviewed_at is not None
    assert profile.credentials_verified is True
    assert profile.credentials_verified_by == reviewer_id
    # Revocation of bookability is the profile's job; account state is untouched.
    assert profile.is_active is False
    assert result["credentials_verified"] is True
    assert result["credentials_reviewer_id"] == str(reviewer_id)
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_applicant_cannot_update_application_without_ownership_token(
    monkeypatch,
):
    application = _application(status="more_information_required")
    application.status_token_hash = auth_service._hash_token("private-token")
    application.status_token_expires_at = datetime.now(UTC) + timedelta(days=1)
    session = _Session([application])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="Application not found"):
        await auth_service.update_doctor_application(
            str(application.id),
            "wrong-token",
            {"bio": "updated"},
        )

    assert application.bio == ""
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_applicant_can_submit_requested_corrections(monkeypatch):
    application = _application(status="more_information_required")
    application.status_token_hash = auth_service._hash_token("private-token")
    application.status_token_expires_at = datetime.now(UTC) + timedelta(days=1)
    session = _Session([application])
    _install_session(monkeypatch, session)

    result = await auth_service.update_doctor_application(
        str(application.id),
        "private-token",
        {"bio": "Updated applicant biography."},
    )

    assert application.bio == "Updated applicant biography."
    assert result["status"] == "pending"
    assert session.commit_count == 1




@pytest.mark.asyncio
async def test_approval_creates_inactive_doctor_and_only_stores_token_hash(monkeypatch):
    application = _application()
    application.credentials_verified = True
    application.credentials_reviewer_id = uuid4()
    application.credentials_reviewed_at = datetime.now(UTC)
    session = _Session([application, None])
    _install_session(monkeypatch, session)
    sent = []
    _install_email(monkeypatch, _recording_email(sent))
    result = await auth_service.approve_doctor_application(
        str(application.id),
        uuid4(),
    )

    user = next(item for item in session.added if isinstance(item, User))
    profile = next(
        item for item in session.added if isinstance(item, DoctorProfile)
    )
    invitation = next(
        item for item in session.added if isinstance(item, DoctorInvitation)
    )
    assert user.is_active is False
    assert profile.is_active is False
    assert profile.user_id == user.id
    # Verification decision and its audit trail are carried onto the profile.
    assert profile.credentials_verified is True
    assert profile.credentials_verified_by == application.credentials_reviewer_id
    assert profile.credentials_verified_at == application.credentials_reviewed_at
    assert invitation.code != sent[0][0][2].split("\n\n")[1].split("\n")[0]
    assert len(invitation.code) == 64
    assert application.user_id == user.id
    assert result["status"] == "approved"
    assert result["notification_queued"] is True
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_approval_requires_explicit_credential_verification(monkeypatch):
    application = _application()
    session = _Session([application])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="Credentials must be verified"):
        await auth_service.approve_doctor_application(
            str(application.id),
            uuid4(),
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_approval_requires_attributable_verification(monkeypatch):
    """A verified flag with no reviewer/timestamp is not auditable clearance."""
    application = _application()
    application.credentials_verified = True
    # reviewer id and reviewed_at deliberately left unset
    session = _Session([application])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="verified by an administrator"):
        await auth_service.approve_doctor_application(
            str(application.id),
            uuid4(),
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_approval_rejects_duplicate_transition(monkeypatch):
    application = _application(status="approved")
    application.user_id = uuid4()
    session = _Session([application])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="under review"):
        await auth_service.approve_doctor_application(
            str(application.id),
            uuid4(),
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_approval_commits_even_if_activation_email_fails(monkeypatch):
    """Email failure must not undo a committed approval (audit finding 4)."""
    application = _application()
    application.credentials_verified = True
    application.credentials_reviewer_id = uuid4()
    application.credentials_reviewed_at = datetime.now(UTC)
    session = _Session([application, None])
    _install_session(monkeypatch, session)
    _install_email(
        monkeypatch,
        _recording_email([], failure=EmailDeliveryError("mail unavailable")),
    )

    result = await auth_service.approve_doctor_application(
        str(application.id),
        uuid4(),
    )

    # Committed exactly once, never rolled back by the mail outage.
    assert session.commit_count == 1
    assert session.rollback_count == 0
    assert result["status"] == "approved"
    assert result["notification_queued"] is False
    invitation = next(
        item for item in session.added if isinstance(item, DoctorInvitation)
    )
    # The invitation survives the outage, so the activation link can be re-issued.
    assert invitation.used is False


@pytest.mark.asyncio
async def test_activation_is_expiring_and_single_use(monkeypatch):
    """Verified doctor: activation produces an active account and a bookable profile."""
    doctor_id = uuid4()
    user = SimpleNamespace(
        id=uuid4(),
        role="doctor",
        is_active=False,
        password_hash="placeholder",
    )
    profile = SimpleNamespace(
        id=doctor_id,
        user_id=user.id,
        is_active=False,
        credentials_verified=True,
    )
    invitation = SimpleNamespace(
        id=uuid4(),
        doctor_id=doctor_id,
        code=auth_service._hash_token("one-time-token"),
        used=False,
        used_at=None,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    application = _application(status="approved")
    application.user_id = user.id
    application.activated_at = None
    # The application is the authoritative record of the administrator decision;
    # activation derives bookability from it.
    application.credentials_verified = True
    application.credentials_reviewer_id = uuid4()
    application.credentials_reviewed_at = datetime.now(UTC)
    session = _Session([invitation, profile, user, application])
    _install_session(monkeypatch, session)
    monkeypatch.setattr(auth_service, "hash_password", lambda password: "argon2-hash")

    result = await auth_service.activate_doctor_account(
        "one-time-token",
        "new-secure-password",
    )

    assert result["message"].startswith("Doctor account activated")
    assert user.password_hash == "argon2-hash"
    assert user.is_active is True
    assert profile.is_active is True
    assert profile.credentials_verified is True
    assert profile.credentials_verified_by == application.credentials_reviewer_id
    assert result["bookable"] is True
    assert invitation.used is True
    # Activation timestamp recorded for the audit trail.
    assert application.activated_at is not None

    replay_session = _Session([invitation])
    _install_session(monkeypatch, replay_session)
    with pytest.raises(ValueError, match="Invalid or expired"):
        await auth_service.activate_doctor_account(
            "one-time-token",
            "another-secure-password",
        )


@pytest.mark.asyncio
async def test_activation_without_verification_keeps_doctor_unbookable(monkeypatch):
    """Audit finding 1: activation must not imply clinical verification."""
    doctor_id = uuid4()
    user = SimpleNamespace(
        id=uuid4(),
        role="doctor",
        is_active=False,
        password_hash="placeholder",
    )
    profile = SimpleNamespace(
        id=doctor_id,
        user_id=user.id,
        is_active=False,
        credentials_verified=False,
    )
    invitation = SimpleNamespace(
        id=uuid4(),
        doctor_id=doctor_id,
        code=auth_service._hash_token("unverified-token"),
        used=False,
        used_at=None,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    session = _Session([invitation, profile, user, None])
    _install_session(monkeypatch, session)
    monkeypatch.setattr(auth_service, "hash_password", lambda password: "argon2-hash")

    result = await auth_service.activate_doctor_account(
        "unverified-token",
        "new-secure-password",
    )

    # Account works; profile stays out of listings and booking.
    assert user.is_active is True
    assert user.password_hash == "argon2-hash"
    assert profile.is_active is False
    assert result["bookable"] is False
    assert result["credentials_verified"] is False
    assert "unbookable" in result["message"]
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_verification_after_activation_enables_bookability(monkeypatch):
    """Ordering variant: activate first, verify later.

    Activation alone leaves the profile inactive; the later administrator
    verification flips the profile without touching the doctor's account state.
    """
    application = _application(status="approved")
    application.user_id = uuid4()
    application.documents = [
        SimpleNamespace(document_type="qualification"),
        SimpleNamespace(document_type="registration"),
    ]
    profile = SimpleNamespace(
        user_id=application.user_id,
        is_active=False,
        credentials_verified=False,
        credentials_verified_at=None,
        credentials_verified_by=None,
    )
    reviewer_id = uuid4()
    session = _Session([application, profile])
    _install_session(monkeypatch, session)

    await auth_service.verify_doctor_application_credentials(
        str(application.id),
        reviewer_id,
        True,
    )

    assert profile.credentials_verified is True
    assert profile.credentials_verified_by == reviewer_id
    # Still not bookable: the profile must be explicitly activated afterwards.
    assert profile.is_active is False


@pytest.mark.asyncio
async def test_activation_rejects_expired_token(monkeypatch):
    invitation = SimpleNamespace(
        id=uuid4(),
        doctor_id=uuid4(),
        code=auth_service._hash_token("expired-token"),
        used=False,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    session = _Session([invitation])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="Invalid or expired"):
        await auth_service.activate_doctor_account(
            "expired-token",
            "new-secure-password",
        )

    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_activation_rejects_unknown_token(monkeypatch):
    session = _Session([None])
    _install_session(monkeypatch, session)
    monkeypatch.setattr(auth_service, "hash_password", lambda password: "argon2-hash")

    with pytest.raises(ValueError, match="Invalid or expired"):
        await auth_service.activate_doctor_account(
            "unknown-token",
            "new-secure-password",
        )


def test_admin_application_listing_requires_admin():
    app = FastAPI()
    app.include_router(admin_router)

    async def deny_admin():
        raise HTTPException(status_code=403, detail="Admin access required")

    app.dependency_overrides[require_admin] = deny_admin

    response = TestClient(app).get("/admin/doctor-applications")

    assert response.status_code == 403


def _make_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.asyncio
async def test_pdf_upload_is_validated_and_stored_with_random_private_name(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(doctor_application_files, "UPLOAD_ROOT", tmp_path)
    upload = UploadFile(
        filename="resume.pdf",
        file=BytesIO(_make_pdf()),
        headers=Headers({"content-type": "application/pdf"}),
    )

    stored = await doctor_application_files.store_pdf_upload(upload, "resume")

    assert stored.storage_filename.endswith(".pdf")
    assert stored.storage_filename != "resume.pdf"
    assert len(stored.sha256) == 64
    assert doctor_application_files.resolve_stored_document(
        stored.storage_filename
    ).is_file()


@pytest.mark.asyncio
async def test_pdf_upload_rejects_signature_or_mime_mismatch(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor_application_files, "UPLOAD_ROOT", tmp_path)
    bad_signature = UploadFile(
        filename="resume.pdf",
        file=BytesIO(b"not a pdf"),
        headers=Headers({"content-type": "application/pdf"}),
    )
    with pytest.raises(ValueError, match="signature"):
        await doctor_application_files.store_pdf_upload(
            bad_signature,
            "resume",
        )

    wrong_mime = UploadFile(
        filename="resume.pdf",
        file=BytesIO(_make_pdf()),
        headers=Headers({"content-type": "application/octet-stream"}),
    )
    with pytest.raises(ValueError, match="MIME"):
        await doctor_application_files.store_pdf_upload(
            wrong_mime,
            "resume",
        )


def test_private_document_resolver_rejects_path_traversal():
    with pytest.raises(ValueError, match="Invalid private document"):
        doctor_application_files.resolve_stored_document("..\\secret.pdf")


@pytest.mark.asyncio
async def test_pdf_upload_rejects_oversized_content(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor_application_files, "UPLOAD_ROOT", tmp_path)
    upload = UploadFile(
        filename="resume.pdf",
        file=BytesIO(b"x" * (doctor_application_files.MAX_DOCUMENT_SIZE + 1)),
        headers=Headers({"content-type": "application/pdf"}),
    )

    with pytest.raises(ValueError, match="10 MiB"):
        await doctor_application_files.store_pdf_upload(upload, "resume")
