"""Phase 2B security-remediation regression tests.

Covers, without any database connection:

* finding 1 — unverified doctors are never bookable (listing, lookup, booking,
  slots, admin toggle, creation)
* finding 2 — normalized registration-number uniqueness and concurrency
* finding 3 — migration 007 documents its destructive downgrade
* finding 4 — emails are sent only after commit, retried, and never log tokens
* finding 5 — ``private_uploads/`` is ignored by Git
* finding 6 — status-token policy invariants
"""

import ast
import asyncio
import subprocess
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.user import DoctorApplication
from app.services import appointment_service, auth_service, outbox
from app.services.doctor_application_files import StoredDocument
from app.services.email_service import EmailDeliveryError

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent


# --------------------------------------------------------------------------- #
# Shared fakes
# --------------------------------------------------------------------------- #


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.value if isinstance(self.value, list) else [self.value]

    def unique(self):
        return self


class _Session:
    def __init__(self, results=()):
        self.results = iter(results)
        self.added = []
        self.commit_count = 0
        self.rollback_count = 0
        self.flushed = 0
        self.statements = []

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
        self.statements.append(statement)
        try:
            return _Result(next(self.results))
        except StopIteration:
            return _Result(None)

    def add(self, value):
        self.added.append(value)

    def add_all(self, values):
        self.added.extend(values)

    async def flush(self):
        self.flushed += 1

    async def commit(self):
        self.commit_count += 1

    async def close(self):
        return None


def _install_session(monkeypatch, session):
    monkeypatch.setattr(auth_service, "get_session_factory", lambda: lambda: session)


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


async def _submit(monkeypatch, session, *, email="doctor@example.com", reg="REG-123"):
    _install_session(monkeypatch, session)
    return await auth_service.create_doctor_application_full(
        email=email,
        full_name="Dr Example",
        phone="+1 555 123 4567",
        specialization="Cardiology",
        medical_degree="MD",
        medical_registration_number=reg,
        state_medical_council="Example Council",
        experience_years=5,
        current_clinic="Example Clinic",
        clinic_address="10 Main Street",
        languages_spoken=["English"],
        bio="",
        documents=_documents(),
    )


# --------------------------------------------------------------------------- #
# Finding 1 — unverified doctors must not be bookable
# --------------------------------------------------------------------------- #


class _QueryCapture:
    """Record the SQL compiled from a select() passed to the fake session."""

    def __init__(self):
        self.compiled = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def execute(self, statement):
        self.compiled.append(str(statement))
        return _Result([])


def _doctor(is_active: bool, credentials_verified: bool):
    return SimpleNamespace(
        id=uuid4(),
        is_active=is_active,
        credentials_verified=credentials_verified,
        availability="[]",
        unavailable_dates=[],
        slot_minutes=30,
        user=SimpleNamespace(email="doc@example.com"),
    )


@pytest.mark.asyncio
async def test_booking_rejects_verified_flag_false_even_when_active():
    doctor = _doctor(is_active=True, credentials_verified=False)
    session = _Session([doctor])

    with pytest.raises(
        appointment_service.AppointmentServiceError,
        match="not accepting bookings",
    ):
        await appointment_service.book_appointment(
            session,
            doctor_id=doctor.id,
            patient_id=uuid4(),
            date_val=datetime(2026, 1, 5).date(),
            time_val=time(9, 0),
            reason="checkup",
            slot_minutes=30,
        )


@pytest.mark.asyncio
async def test_booking_rejects_activated_account_without_verification():
    """Account activation alone (is_active=True) must not open booking."""
    doctor = _doctor(is_active=True, credentials_verified=False)
    session = _Session([doctor])

    assert appointment_service._is_bookable_doctor(doctor) is False

    with pytest.raises(appointment_service.AppointmentServiceError):
        await appointment_service.book_appointment(
            session,
            doctor_id=doctor.id,
            patient_id=uuid4(),
            date_val=datetime(2026, 1, 5).date(),
            time_val=time(9, 0),
            reason="checkup",
            slot_minutes=30,
        )


@pytest.mark.asyncio
async def test_slot_listing_hides_unverified_doctor():
    session = _Session([_doctor(is_active=True, credentials_verified=False)])

    slots = await appointment_service.get_available_slots(
        session,
        doctor_id=uuid4(),
        target_date="2026-01-05",
    )

    assert slots == []


def _where_clause(statement_sql: str) -> str:
    """Return only the WHERE portion so SELECT column lists do not confuse checks."""
    return statement_sql.split("WHERE", 1)[-1]


@pytest.mark.asyncio
async def test_public_doctor_listing_filters_on_verified_credentials(monkeypatch):
    capture = _QueryCapture()
    monkeypatch.setattr(
        auth_service, "get_session_factory", lambda: lambda: capture
    )

    await auth_service.list_doctors()

    where = _where_clause(" ".join(capture.compiled))
    assert "doctor_profiles.credentials_verified" in where
    assert "doctor_profiles.is_active" in where


@pytest.mark.asyncio
async def test_public_doctor_lookup_filters_on_verified_credentials(monkeypatch):
    capture = _QueryCapture()
    monkeypatch.setattr(
        auth_service, "get_session_factory", lambda: lambda: capture
    )

    await auth_service.get_doctor(str(uuid4()))
    await auth_service.get_doctor(str(uuid4()), require_bookable=False)

    bookable_sql, internal_sql = capture.compiled
    assert "doctor_profiles.credentials_verified" in _where_clause(bookable_sql)
    assert "doctor_profiles.credentials_verified" not in _where_clause(
        internal_sql
    )


@pytest.mark.asyncio
async def test_admin_toggle_refuses_unverified_doctor(monkeypatch):
    doctor = _doctor(is_active=False, credentials_verified=False)
    session = _Session([doctor])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="not verified"):
        await auth_service.toggle_doctor_status(str(uuid4()), activate=True)

    assert doctor.is_active is False
    assert session.commit_count == 0


@pytest.mark.asyncio
async def test_admin_created_doctor_starts_unverified_and_inactive(monkeypatch):
    # create_doctor issues three SELECTs: email lookup, session revocation,
    # then profile-name resolution for the response payload.
    session = _Session([None, [], None])
    _install_session(monkeypatch, session)

    await auth_service.create_doctor(
        email="new@example.com",
        password="a-very-strong-password",
        full_name="Dr New",
        phone="+1 555 000 0000",
        specialization="Cardiology",
        experience_years=3,
        location="Clinic",
    )

    profile = next(
        item for item in session.added if item.__class__.__name__ == "DoctorProfile"
    )
    assert profile.is_active is False
    assert profile.credentials_verified is False


# --------------------------------------------------------------------------- #
# Finding 2 — registration-number uniqueness
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("REG-123", "REG123"),
        ("reg 123", "REG123"),
        ("  Reg/123  ", "REG123"),
        ("MC-2024-0001", "MC20240001"),
    ],
)
def test_registration_number_normalization(raw, expected):
    assert auth_service.normalize_registration_number(raw) == expected


def test_normalized_registration_matches_across_cosmetic_variants():
    canonical = auth_service.normalize_registration_number("REG-123")
    for variant in ("reg 123", "Reg/123", "REG123"):
        assert auth_service.normalize_registration_number(variant) == canonical


@pytest.mark.asyncio
async def test_duplicate_registration_across_different_emails_is_rejected(monkeypatch):
    """Second applicant, different email, same number with different spelling."""
    session = _Session([None, None, SimpleNamespace(id=uuid4())])

    with pytest.raises(ValueError, match="non-rejected application"):
        await _submit(
            monkeypatch,
            session,
            email="second-doctor@example.com",
            reg="reg 123",
        )

    assert session.added == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_submission_persists_normalized_registration(monkeypatch):
    session = _Session([None, None, None])
    await _submit(monkeypatch, session, reg=" reg-123 ")
    monkeypatch.setattr(
        outbox,
        "send_email",
        lambda *a, **k: asyncio.sleep(0),
    )

    application = next(
        item for item in session.added if isinstance(item, DoctorApplication)
    )
    assert application.medical_registration_number == "reg-123"
    assert application.medical_registration_number_normalized == "REG123"


def _integrity_error(constraint: str) -> IntegrityError:
    original = SimpleNamespace(
        diag=SimpleNamespace(constraint_name=constraint),
        __str__=lambda self: constraint,
    )
    return IntegrityError("INSERT", {}, original)


@pytest.mark.parametrize(
    "constraint",
    [
        "uq_doctor_applications_nonrejected_registration",
        "uq_doctor_applications_normalized_registration",
    ],
)
@pytest.mark.asyncio
async def test_concurrent_duplicate_submissions_hit_db_constraint(
    monkeypatch, constraint
):
    """Two concurrent submissions both pass the pre-check; the index decides.

    Simulated by making the INSERT flush raise the IntegrityError PostgreSQL
    would raise for the losing transaction.
    """

    class _RacingSession(_Session):
        async def flush(self):
            self.flushed += 1
            if self.flushed == 1:
                raise _integrity_error(constraint)

    session = _RacingSession([None, None])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="already exists"):
        await _submit(monkeypatch, session, email="racer@example.com")

    assert session.rollback_count == 1
    assert session.commit_count == 0


@pytest.mark.asyncio
async def test_concurrent_submission_email_conflict_is_mapped(monkeypatch):
    class _RacingSession(_Session):
        async def flush(self):
            raise _integrity_error("uq_doctor_applications_active_email")

    session = _RacingSession([None, None])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="already exists"):
        await _submit(monkeypatch, session, email="racer@example.com")


def test_registration_uniqueness_index_is_declared_on_models():
    index_names = {
        index.name for index in DoctorApplication.__table__.indexes
    }
    assert "uq_doctor_applications_normalized_registration" in index_names


def test_migration_008_declares_normalized_unique_index():
    migration = (
        BACKEND_ROOT
        / "alembic"
        / "versions"
        / "008_doctor_credentials_verification.py"
    )
    source = migration.read_text(encoding="utf-8")
    tree = ast.parse(source)

    revision = None
    down_revision = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
                if target.id == "revision":
                    revision = node.value.value
                elif target.id == "down_revision":
                    down_revision = node.value.value

    assert revision == "008_doctor_credentials_verification"
    assert down_revision == "007_doctor_applications"
    assert "uq_doctor_applications_normalized_registration" in source
    assert "backfill" in source.lower() or "UPDATE" in source


def test_revision_ids_fit_alembic_version_column():
    """Every revision id must fit Alembic's alembic_version.version_num.

    Alembic creates that column as VARCHAR(32) and there is no ini option to widen
    it, so a longer revision id makes ``alembic upgrade head`` fail part-way through
    and strand the database on the previous revision. alembic/env.py widens the
    column to VARCHAR(255); this guards the other half of the contract.
    """
    limit = 255
    versions_dir = BACKEND_ROOT / "alembic" / "versions"

    offenders = []
    for migration in versions_dir.glob("*.py"):
        source = migration.read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
                continue
            target = node.targets[0]
            if (
                isinstance(target, ast.Name)
                and target.id == "revision"
                and isinstance(node.value, ast.Constant)
                and len(node.value.value) > limit
            ):
                offenders.append((migration.name, node.value.value))

    assert not offenders, f"revision ids longer than {limit}: {offenders}"


# --------------------------------------------------------------------------- #
# Finding 3 — migration 007 downgrade is explicitly destructive
# --------------------------------------------------------------------------- #


def test_migration_007_downgrade_documents_data_loss():
    migration = (
        BACKEND_ROOT / "alembic" / "versions" / "007_doctor_applications.py"
    )
    source = migration.read_text(encoding="utf-8")
    lowered = source.lower()

    # The docstring must state that the downgrade is destructive.
    assert "destructive" in lowered
    assert "does **not** preserve" in lowered or "does not preserve" in lowered
    assert "export" in lowered and "backup" in lowered
    # Private files are a manual step, never touched from the migration.
    assert "private_uploads" in source
    assert "manual" in lowered
    # No filesystem deletion from within a migration.
    assert "unlink" not in lowered
    assert "shutil" not in lowered
    assert "os.remove" not in lowered


def test_migration_007_downgrade_refuses_non_empty_tables():
    migration = (
        BACKEND_ROOT / "alembic" / "versions" / "007_doctor_applications.py"
    )
    source = migration.read_text(encoding="utf-8")
    tree = ast.parse(source)

    downgrade = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "downgrade"
    )
    downgrade_source = ast.get_source_segment(source, downgrade)
    assert "RuntimeError" in downgrade_source
    assert "drop_table" in downgrade_source


# --------------------------------------------------------------------------- #
# Finding 4 — email/transaction ordering
# --------------------------------------------------------------------------- #


def _recording_transport(calls, *, failure=None):
    async def send(to_address, subject, body, headers=None):
        calls.append(
            {
                "to": to_address,
                "subject": subject,
                "body": body,
                "headers": headers or {},
            }
        )
        if failure is not None:
            raise failure

    return send


@pytest.mark.asyncio
async def test_email_is_sent_only_after_commit(monkeypatch):
    events = []

    class _TrackingSession(_Session):
        async def __aexit__(self, exc_type, exc, traceback):
            events.append("session-closed")
            return False

    @asynccontextmanager
    async def tracking_begin(session):
        try:
            yield session
        except BaseException:
            events.append("rollback")
            raise
        else:
            events.append("commit")

    session = _TrackingSession([None, None, None])
    session.begin = lambda: tracking_begin(session)
    _install_session(monkeypatch, session)

    async def send(*args, **kwargs):
        events.append("email")

    monkeypatch.setattr(outbox, "send_email", send)

    await _submit(monkeypatch, session)

    assert "commit" in events
    assert events.index("commit") < events.index("email")


@pytest.mark.asyncio
async def test_commit_failure_sends_no_email(monkeypatch):
    class _FailingCommit(_Session):
        async def __aexit__(self, exc_type, exc, traceback):
            return False

    @asynccontextmanager
    async def failing_begin(session):
        try:
            raise RuntimeError("commit failed")
            yield session  # pragma: no cover
        except BaseException:
            session.rollback_count += 1
            raise

    session = _FailingCommit([None, None])
    session.begin = lambda: failing_begin(session)
    _install_session(monkeypatch, session)
    calls = []
    monkeypatch.setattr(outbox, "send_email", _recording_transport(calls))

    with pytest.raises(RuntimeError, match="commit failed"):
        await _submit(monkeypatch, session)

    assert calls == []
    assert session.rollback_count == 1


@pytest.mark.asyncio
async def test_transient_delivery_failure_is_retried(monkeypatch):
    calls = []
    attempts = {"n": 0}

    async def flaky(to_address, subject, body, headers=None):
        attempts["n"] += 1
        calls.append(to_address)
        if attempts["n"] < 2:
            raise EmailDeliveryError("temporary")

    monkeypatch.setattr(outbox, "send_email", flaky)
    monkeypatch.setattr(outbox, "DELIVERY_BACKOFF_SECONDS", (0.0, 0.0))

    result = await outbox.deliver_notification(
        "test",
        "doctor@example.com",
        "Subject",
        "Body",
        idempotency_key="key-1",
    )

    assert result.delivered is True
    assert result.attempts == 2
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_permanent_delivery_failure_raises_after_bounded_attempts(monkeypatch):
    attempts = {"n": 0}

    async def always_fail(*args, **kwargs):
        attempts["n"] += 1
        raise EmailDeliveryError("down")

    monkeypatch.setattr(outbox, "send_email", always_fail)
    monkeypatch.setattr(outbox, "DELIVERY_BACKOFF_SECONDS", (0.0, 0.0))

    with pytest.raises(outbox.NotificationDeliveryError):
        await outbox.deliver_notification(
            "test",
            "doctor@example.com",
            "Subject",
            "Body",
            idempotency_key="key-2",
        )

    assert attempts["n"] == outbox.DELIVERY_ATTEMPTS


@pytest.mark.asyncio
async def test_delivery_timeout_is_bounded(monkeypatch):
    async def hang(*args, **kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(outbox, "send_email", hang)
    monkeypatch.setattr(outbox, "DELIVERY_BACKOFF_SECONDS", (0.0, 0.0))
    monkeypatch.setattr(outbox, "DELIVERY_TIMEOUT_SECONDS", 0.01)

    with pytest.raises(outbox.NotificationDeliveryError):
        await outbox.deliver_notification(
            "test",
            "doctor@example.com",
            "Subject",
            "Body",
            idempotency_key="key-3",
        )


@pytest.mark.asyncio
async def test_notification_logs_never_contain_tokens(monkeypatch, caplog):
    caplog.set_level("DEBUG")

    async def fail(*args, **kwargs):
        raise EmailDeliveryError("down")

    monkeypatch.setattr(outbox, "send_email", fail)
    monkeypatch.setattr(outbox, "DELIVERY_BACKOFF_SECONDS", (0.0, 0.0))

    secret = "super-secret-activation-token"
    with pytest.raises(outbox.NotificationDeliveryError):
        await outbox.deliver_notification(
            "doctor_activation_invitation",
            "doctor@example.com",
            "Activate",
            f"token: {secret}",
            idempotency_key="key-4",
            metadata={
                "application_reference": str(uuid4()),
                "activation_token": secret,
            },
        )

    assert secret not in caplog.text
    assert "doctor@example.com" not in caplog.text


@pytest.mark.asyncio
async def test_outbox_refuses_to_log_secret_shaped_metadata(monkeypatch):
    async def send(*args, **kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("should not deliver")

    monkeypatch.setattr(outbox, "send_email", send)

    with pytest.raises(outbox._InvalidNotificationToken):
        await outbox.deliver_notification(
            "test",
            "doctor@example.com",
            "Subject",
            "Body",
            idempotency_key="key-5",
            metadata={"note": "activation token abc123"},
        )


@pytest.mark.asyncio
async def test_activation_email_failure_is_recoverable(monkeypatch):
    """A lost activation email must not strand the account."""
    application = SimpleNamespace(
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
        credentials_verified=True,
        credentials_reviewer_id=uuid4(),
        credentials_reviewed_at=datetime.now(UTC),
        status="under_review",
        user_id=None,
        admin_reviewer_id=None,
        admin_reviewed_at=None,
        activated_at=None,
    )
    session = _Session([application, None])
    _install_session(monkeypatch, session)
    monkeypatch.setattr(
        outbox,
        "send_email",
        _recording_transport([], failure=EmailDeliveryError("down")),
    )
    monkeypatch.setattr(outbox, "DELIVERY_BACKOFF_SECONDS", (0.0, 0.0))

    result = await auth_service.approve_doctor_application(
        str(application.id), uuid4()
    )

    assert result["status"] == "approved"
    assert result["notification_queued"] is False
    assert session.commit_count == 1
    # Recovery listing is available for operators.
    pending_session = _Session(
        [
            (
                SimpleNamespace(
                    id=uuid4(),
                    expires_at=datetime.now(UTC) + timedelta(hours=1),
                ),
                SimpleNamespace(id=uuid4()),
                SimpleNamespace(email="doctor@example.com"),
            )
        ]
    )
    _install_session(monkeypatch, pending_session)
    pending = await auth_service.pending_activation_deliveries()
    assert pending[0]["email"] == "doctor@example.com"


def test_services_no_longer_import_send_email_directly():
    source = (BACKEND_ROOT / "app" / "services" / "auth_service.py").read_text(
        encoding="utf-8"
    )
    assert "from app.services.email_service import send_email" not in source
    # Only the outbox may talk to the SMTP transport.
    assert "deliver_notification" in source


# --------------------------------------------------------------------------- #
# Finding 5 — private uploads excluded from Git
# --------------------------------------------------------------------------- #


def test_private_uploads_path_is_git_ignored():
    representative = "backend/private_uploads/doctor_applications/" + "a" * 32 + ".pdf"
    result = subprocess.run(
        ["git", "check-ignore", "-v", "--", representative],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"git does not ignore {representative}: {result.stdout}{result.stderr}"
    )
    assert "private_uploads" in result.stdout


def test_no_private_documents_are_tracked_by_git():
    result = subprocess.run(
        ["git", "ls-files", "--", "backend/private_uploads"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip() == ""


# --------------------------------------------------------------------------- #
# Finding 6 — status-token policy
# --------------------------------------------------------------------------- #


def test_status_token_policy_invariants(monkeypatch):
    session = _Session([None, None, None])
    captured = {}

    async def send(to_address, subject, body, headers=None):
        captured["token"] = body.split("header:\n", 1)[1].splitlines()[0]

    monkeypatch.setattr(outbox, "send_email", send)
    _install_session(monkeypatch, session)

    asyncio.run(_submit(monkeypatch, session))

    application = next(
        item for item in session.added if isinstance(item, DoctorApplication)
    )
    token = captured["token"]

    # Cryptographically random, high-entropy, URL-safe token.
    assert len(token) >= 32
    assert token.isalnum() or set(token) <= set(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    )
    # Stored only as a hash, never in plaintext.
    assert application.status_token_hash == auth_service._hash_token(token)
    assert application.status_token_hash != token
    assert len(application.status_token_hash) == 64
    # It expires.
    assert application.status_token_expires_at > datetime.now(UTC)


@pytest.mark.asyncio
async def test_status_token_reveals_only_own_status(monkeypatch):
    application = SimpleNamespace(
        id=uuid4(),
        status="pending",
        status_token_hash=auth_service._hash_token("own-token"),
        status_token_expires_at=datetime.now(UTC) + timedelta(days=1),
        created_at=datetime.now(UTC),
        admin_notes="",
        admin_rejection_reason="",
        credentials_verified=False,
        user_id=uuid4(),
        documents=[SimpleNamespace(storage_filename="abc.pdf")],
    )
    _install_session(monkeypatch, _Session([application, application]))

    result = await auth_service.get_doctor_application_status(
        str(application.id), "own-token"
    )

    assert result is not None
    for forbidden in (
        "email",
        "phone",
        "documents",
        "storage_filename",
        "status_token_hash",
        "user_id",
    ):
        assert forbidden not in result
    assert set(result) == {
        "application_reference",
        "status",
        "submitted_at",
        "admin_notes",
        "rejection_reason",
        "credentials_verified",
    }


# --------------------------------------------------------------------------- #
# Admin doctor management: toggle direction and profile updates
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_admin_toggle_can_deactivate_a_verified_doctor(monkeypatch):
    """Deactivating must be possible: the route used to hard-code activate=True."""
    doctor = _doctor(is_active=True, credentials_verified=True)
    session = _Session([doctor])
    _install_session(monkeypatch, session)

    result = await auth_service.toggle_doctor_status(str(doctor.id), activate=False)

    assert doctor.is_active is False
    assert session.commit_count == 1
    assert result["isActive"] is False
    assert result["active"] is False


@pytest.mark.asyncio
async def test_admin_toggle_flips_state_when_activate_is_omitted(monkeypatch):
    doctor = _doctor(is_active=True, credentials_verified=True)
    session = _Session([doctor])
    _install_session(monkeypatch, session)

    result = await auth_service.toggle_doctor_status(str(doctor.id))

    assert doctor.is_active is False
    assert result["active"] is False


@pytest.mark.asyncio
async def test_admin_toggle_unknown_doctor_raises(monkeypatch):
    session = _Session([None])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="Doctor not found"):
        await auth_service.toggle_doctor_status(str(uuid4()), activate=True)


@pytest.mark.asyncio
async def test_admin_update_doctor_persists_allow_listed_fields(monkeypatch):
    doctor = _doctor(is_active=True, credentials_verified=True)
    doctor.name = "Dr Old"
    doctor.phone = "+1 555 000 0000"
    session = _Session([doctor])
    _install_session(monkeypatch, session)

    result = await auth_service.update_doctor(
        str(doctor.id),
        {"name": "Dr New", "slot_minutes": 45},
    )

    assert doctor.name == "Dr New"
    assert doctor.slot_minutes == 45
    assert session.commit_count == 1
    assert result["updated_fields"] == ["name", "slot_minutes"]


@pytest.mark.asyncio
async def test_admin_update_doctor_ignores_fields_outside_the_allow_list(monkeypatch):
    doctor = _doctor(is_active=True, credentials_verified=True)
    session = _Session([doctor])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="No valid fields"):
        await auth_service.update_doctor(
            str(doctor.id),
            {"credentials_verified": False, "rating": 5.0},
        )

    assert doctor.credentials_verified is True
    assert session.commit_count == 0


@pytest.mark.asyncio
async def test_admin_update_doctor_rejects_wrong_value_types(monkeypatch):
    doctor = _doctor(is_active=True, credentials_verified=True)
    session = _Session([doctor])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="slot_minutes"):
        await auth_service.update_doctor(str(doctor.id), {"slot_minutes": "45"})

    assert session.commit_count == 0


@pytest.mark.asyncio
async def test_admin_update_doctor_unknown_doctor_raises(monkeypatch):
    session = _Session([None])
    _install_session(monkeypatch, session)

    with pytest.raises(ValueError, match="Doctor not found"):
        await auth_service.update_doctor(str(uuid4()), {"name": "Dr New"})


@pytest.mark.asyncio
async def test_admin_doctor_listing_includes_inactive_doctors(monkeypatch):
    """An admin roster that hides deactivated doctors can never reactivate them."""
    capture = _QueryCapture()
    monkeypatch.setattr(
        auth_service, "get_session_factory", lambda: lambda: capture
    )

    await auth_service.list_doctors(bookable_only=False)

    sql = " ".join(capture.compiled)
    predicates = sql.split("WHERE", 1)[-1]
    assert "doctor_profiles.credentials_verified " not in predicates
    assert "doctor_profiles.is_active " not in predicates
