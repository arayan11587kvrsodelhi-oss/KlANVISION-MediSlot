# MediSlot — Public Status-Token Policy

**Status:** accepted for Phase 2B. **Owner:** backend. **Last reviewed:** 2026-11-27.

## Decision

Applicant status access tokens remain **reusable** (not single-use) for now.
A reusable token is simpler for applicants who check their status more than once
and there is no session to manage. Re-usability is only acceptable because the
token satisfies every condition below. A future migration to single-use or
session-backed status access requires re-reading this document.

## Invariants

| # | Requirement | How it is met | Where |
|---|-------------|---------------|-------|
| 1 | Cryptographically random | `secrets.token_urlsafe(32)` — 256 bits from the OS CSPRNG; never `random`, never a counter, never derived from the application id | `app/services/auth_service.py::create_doctor_application_full` |
| 2 | Stored securely | Only the **SHA-256 digest** is persisted (`doctor_applications.status_token_hash`, unique index `uq_doctor_applications_status_token_hash`). The plaintext token exists only in the email body and in the request header. Comparison uses `secrets.compare_digest` (constant time) | `app/services/auth_service.py::get_doctor_application_status`, `update_doctor_application` |
| 3 | They expire | `status_token_expires_at = now + 30 days` (`APPLICATION_TOKEN_LIFETIME`); every lookup compares against `datetime.now(UTC)` and treats an expired token as "not found" | same |
| 4 | Reveal only the applicant's own status | The response is a fixed allow-list: `application_reference`, `status`, `submitted_at`, `admin_notes`, `rejection_reason`, `credentials_verified`. No email, phone, documents, reviewer identity, storage filenames or token hash | `get_doctor_application_status` |
| 5 | Cannot access private documents or admin functions | Documents are served only by `GET /admin/doctor-applications/{id}/documents/{document_id}`, which depends on `require_admin`. No status-token endpoint accepts a document id. `PATCH …/{id}` only accepts an allow-list of applicant-editable fields and only while status is `more_information_required` | `app/api/v1/admin/routes.py`, `app/api/v1/doctor_applications.py` |

## Explicitly out of scope / not granted by the token

* **No authentication.** A status token cannot create sessions, cannot call
  `/auth/*`, and is not accepted by `get_current_user`.
* **No enumeration.** Lookup requires both the application UUID *and* the matching
  token; a valid token for application A cannot read application B.
* **No write access except corrections.** Field writes are limited to
  `DoctorApplicationUpdate` and blocked outside `more_information_required`.

## Logging

Tokens must never be logged. Notification delivery (`app/services/outbox.py`)
logs only the notification kind, application reference and attempt number, and
rejects secret-shaped metadata before a log record is emitted.

## Migration bookkeeping

Alembic creates `alembic_version.version_num` as `VARCHAR(32)` and exposes no
setting for that width. Revision `008_doctor_credentials_verification` is 37
characters, so a fresh `alembic upgrade head` failed at 007 with "value too long
for type character varying(32)" and left the database half-migrated.
`alembic/env.py` (`_prepare_version_table`) now creates and widens the column to
`VARCHAR(255)` before the first revision runs, and
`tests/unit/test_phase2b_security_remediation.py::test_revision_ids_fit_alembic_version_column`
keeps future revision ids within that limit.

## Residual risk and review trigger

A leaked token gives read access to one applicant's own status for up to 30 days.
Revisit this policy if any of the following happen:

* status endpoints start returning document content or personal data,
* tokens stop being 256-bit CSPRNG values,
* delivery moves to a channel where mail bodies are archived verbatim by third
  parties,
* or an applicant proves token leakage through a support channel (rotate by
  re-issuing the application's status token).
