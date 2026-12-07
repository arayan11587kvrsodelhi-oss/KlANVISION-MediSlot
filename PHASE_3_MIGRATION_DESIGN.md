# MediSlot Phase 3 Migration Architecture & Design Audit

**Date:** 6 December 2026
**Scope:** Read-only repository, ORM metadata, Alembic chain, service, and safety audit (`PHASE_3_MIGRATION_DESIGN.md`)
**Sources Inspected:**
- Alembic environment & revisions: `backend/alembic/env.py`, `001_initial.py`, `add_exclusion_constraint.py`, `006_add_doctor_timezone.py`, `007_doctor_applications.py`, `008_doctor_credentials_verification.py`
- ORM models & schemas: `backend/app/models/{__init__,base,user,doctor_profile,appointment}.py`, `backend/app/schemas/{appointment,user,doctor_application}.py`
- Database, safety & services: `backend/app/db/{session,migration_precheck}.py`, `backend/app/core/{config,safety,dependencies}.py`, `backend/app/services/{auth_service,appointment_service}.py`, `backend/app/api/v1/{appointments,doctors,patients,admin,doctor_applications}.py`
- Migration & integration tests: `backend/scripts/detect_migration_state.py`, `backend/tests/integration/{conftest,test_live_migration,test_overlap_constraint,test_concurrent_booking_stress,test_auth_integration,test_session_cookie_auth}.py`, `backend/tests/unit/{test_alembic_env,test_db_safety,test_migration_detector,test_migration_precheck_and_stress_cleanup,test_timezone_conversions,test_appointment_endpoints,test_appointment_service}.py`
- Recorded catalog & reproduction evidence: `audit_findings.md`

> [!IMPORTANT]
> **Human Confirmation Required:** Proposals in this document are **not** assumed approved. Items marked **[DECISION REQUIRED]** in Section 13 must be explicitly confirmed by the project owner before any ORM or migration changes are implemented on Day 4+.
>
> **Validation Corrections (6 December 2026):**
> 1. Added complete raw SQL lowercase role insert inventory in §2.2 (`conftest.py`, `test_session_cookie_auth.py`, `test_overlap_constraint.py`, `test_concurrent_booking_stress.py`, `seed_e2e_booking_fixture.py`) and flagged `auth_service.py:1426,1534,1820`.
> 2. Added `admin/routes.py:335-360, 377`, `patients/routes.py:107`, and integration test fixtures to the `Appointment.date` `datetime`-vs-`date` inventory in §5.1.
> 3. Clarified `activate_doctor_account` (`auth_service.py:1444`) copies `credentials_reviewed_at` when `credentials_reviewer_id` is non-null without checking `credentials_reviewed_at IS NOT NULL`.
> 4. Clarified `slot_minutes` runtime enforcement in §9.1: API routes read raw `request.json()` without `AvailabilityInput` and `SQLModel(table=True)` ignores `Field(ge=..., le=...)`, so neither `120` nor `240` is currently enforced at the API/ORM layer.

---

## 1. Canonical PostgreSQL Schema Contract

### 1.1 Critical Offline Metadata Discovery (`Field(sa_column=...)` vs `Column(...)`)

Offline inspection of `SQLModel.metadata.tables` revealed a systematic discrepancy inside `backend/app/models/user.py` and `backend/app/models/appointment.py`:

In SQLModel, passing a raw SQLAlchemy type directly to `Field(sa_column=String(255))` or `Field(sa_column=DateTime(timezone=False))` **without wrapping it in `sqlalchemy.Column(...)`** causes SQLModel to ignore `sa_column` and fall back to its default column mapper (`AutoString()` → unbounded `VARCHAR`, `UTCDateTime()` → `TIMESTAMP WITH TIME ZONE` for `datetime`).

Affected model fields observed in `SQLModel.metadata`:
- `User.email`: declared `Field(sa_column=String(255, collation="C"))` → resolves to `AutoString()` (unbounded `VARCHAR`, no `"C"` collation).
- `User.password_hash`: declared `Field(sa_column=String(255))` → resolves to `AutoString()`.
- `PatientProfile.name`, `phone`: declared `Field(sa_column=String(255/50))` → resolve to `AutoString()`.
- `PatientProfile.date_of_birth`: declared `Field(sa_column=DateTime(timezone=False))` → resolves to `UTCDateTime()` (`TIMESTAMPTZ`), which explains why `audit_findings.md` observed runtime `date_of_birth` behaving as timezone-aware.
- `DoctorProfile.name`, `phone`, `specialization`, `location`, `tone`, `timezone_name`: declared `Field(sa_column=String(...))` → resolve to `AutoString()` (unbounded `VARCHAR`; `timezone_name` has no `server_default` and no `VARCHAR(50)` limit in metadata).
- `AdminProfile.name`, `UserSession.{token,csrf_token,ip_address,user_agent}`, `DoctorInvitation.code`: all resolve to `AutoString()`.
- `Appointment.status`, `Appointment.reason`: declared `Field(sa_column=String(20/1000))` → resolve to `AutoString()`.
- By contrast, `Appointment.date` and `Appointment.previous_slot_date` use `Field(sa_column=Column(DateTime(timezone=False), ...))` (wrapped in `Column(...)`), so they actually resolve to `DateTime(timezone=False)` (`TIMESTAMP WITHOUT TIME ZONE`).
- `DoctorApplication` and `DoctorApplicationDocument` use `Column(...)` consistently and resolve with exact lengths, nullability, and `server_default`s.

### 1.2 Table-by-Table Canonical Contract (Proposed)

All 10 application tables + `alembic_version` must converge to one canonical PostgreSQL 18 schema shared by fresh installs, adopted legacy databases, and `SQLModel.metadata`:

| Table | Column | Current `001`–`008` Chain | Observed Legacy `neondb` (`audit_findings.md`) | Current `SQLModel.metadata` | Proposed Canonical PostgreSQL Type & Constraints |
|---|---|---|---|---|---|
| `alembic_version` | `version_num` | `VARCHAR(32)` default (widened to `VARCHAR(255)` by `alembic/env.py`) | `VARCHAR(32)` or `VARCHAR(255)` | N/A | `VARCHAR(255) NOT NULL PRIMARY KEY` |
| `users` | `id` | `UUID PK` | `UUID PK` | `Uuid() NOT NULL PK` | `UUID NOT NULL PRIMARY KEY` |
| `users` | `created_at`, `updated_at` | `TIMESTAMP WITHOUT TZ NOT NULL` (no default) | `TIMESTAMPTZ NOT NULL DEFAULT now()` | `UTCDateTime() NOT NULL DEFAULT now()` | `TIMESTAMPTZ NOT NULL DEFAULT now()` |
| `users` | `email` | `VARCHAR(255) NOT NULL` | `VARCHAR NOT NULL` (or `255`) | `AutoString() NOT NULL` | `VARCHAR(255) NOT NULL` (collation decision in §9) |
| `users` | `password_hash` | `VARCHAR(255) NOT NULL` | `VARCHAR NOT NULL` | `AutoString() NOT NULL` | `VARCHAR(255) NOT NULL` |
| `users` | `role` | `VARCHAR(20) NOT NULL` + `ck_users_role` lowercase | `public.userrole NOT NULL` (`PATIENT`, `DOCTOR`, `ADMIN`) | `Enum('PATIENT','DOCTOR','ADMIN', name='userrole') NOT NULL` | **`public.userrole NOT NULL`** (`PATIENT`, `DOCTOR`, `ADMIN`) **[DECISION #1]** |
| `users` | `is_active` | `BOOLEAN NOT NULL` | `BOOLEAN NOT NULL` | `Boolean() NOT NULL` | `BOOLEAN NOT NULL DEFAULT true` (or app-supplied) |
| `users` | `last_login_at` | `TIMESTAMP WITHOUT TZ NULL` | `TIMESTAMPTZ NULL` | `UTCDateTime() NULL` | `TIMESTAMPTZ NULL` |
| `admin_profiles` | `id`, `created_at`, `updated_at`, `user_id`, `name` | `001`: naive timestamps, `name VARCHAR(255)` | `TIMESTAMPTZ DEFAULT now()`, `VARCHAR` | `UTCDateTime DEFAULT now()`, `AutoString` | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `user_id UUID NOT NULL UNIQUE FK(users.id) ON DELETE CASCADE`, `name VARCHAR(255) NOT NULL` |
| `patient_profiles` | `id`, `created_at`, `updated_at`, `user_id`, `name`, `phone` | `001`: naive timestamps, `name VARCHAR(255)`, `phone VARCHAR(50)` | `TIMESTAMPTZ DEFAULT now()`, `VARCHAR` | `UTCDateTime DEFAULT now()`, `AutoString` | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `name VARCHAR(255) NOT NULL`, `phone VARCHAR(50) NOT NULL` |
| `patient_profiles` | `date_of_birth`, `registered_on` | `TIMESTAMP WITHOUT TZ NOT NULL` | `TIMESTAMPTZ NOT NULL` | `UTCDateTime() NOT NULL` | `TIMESTAMPTZ NOT NULL` (confirm `date_of_birth` semantics in §5 / **[DECISION #5]**) |
| `doctor_profiles` | `id`, `created_at`, `updated_at`, `user_id` | `001`: naive timestamps | `TIMESTAMPTZ DEFAULT now()` | `UTCDateTime DEFAULT now()` | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `user_id UUID NOT NULL UNIQUE FK(users.id) ON DELETE CASCADE` |
| `doctor_profiles` | profile text/numeric fields | `001`: `VARCHAR(255/50/100/500/20)`, `TEXT`, `INTEGER`, `FLOAT`, `BOOLEAN` | `VARCHAR`, `TEXT`, `INTEGER`, `DOUBLE PRECISION`, `BOOLEAN` | `AutoString`, `Integer`, `Float`, `Boolean` | Bounded lengths matching `001` (`name 255`, `phone 50`, `specialization 100`, `location 500`, `tone 20`) + `TEXT` (`languages`, `bio`, `availability`, `unavailable_dates`) |
| `doctor_profiles` | `slot_minutes` | `INTEGER NOT NULL` (`chk_doctor_slot_minutes`: `5..240`) | `INTEGER NOT NULL` (no check) | `Integer() NOT NULL` (Pydantic `5..120`) | `INTEGER NOT NULL` (align bound `120` vs `240` **[DECISION #6]**) |
| `doctor_profiles` | `timezone_name` | `006`: `VARCHAR(50) NOT NULL DEFAULT 'UTC'` | `VARCHAR NOT NULL` (no default) | `AutoString() NOT NULL` (Python `'UTC'`, no server default) | `VARCHAR(50) NOT NULL DEFAULT 'UTC'` **[DECISION #3]** |
| `doctor_profiles` | `credentials_verified`, `credentials_verified_at`, `credentials_verified_by` | `008`: `BOOLEAN NOT NULL DEFAULT false`, `TIMESTAMPTZ NULL`, `UUID NULL FK(users.id)` | **ABSENT** | Matches `008` | `BOOLEAN NOT NULL DEFAULT false`, `TIMESTAMPTZ NULL`, `UUID NULL FK(users.id)` |
| `saved_doctors` | `id`, `created_at`, `updated_at`, `patient_id`, `doctor_id` | `001`: naive timestamps, `CASCADE` FKs, `UQ(patient_id, doctor_id)` | `TIMESTAMPTZ DEFAULT now()`, `CASCADE` FKs | `UTCDateTime DEFAULT now()`, `CASCADE` FKs | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `UQ(patient_id, doctor_id)` |
| `user_sessions` | `id`, `created_at`, `updated_at`, `user_id`, `token`, `csrf_token`, `expires_at`, `is_active`, `ip_address`, `user_agent` | `001`: naive timestamps, `token 512`, `csrf_token 128`, `ip_address 45`, `user_agent 500` | `TIMESTAMPTZ` | `UTCDateTime`, `AutoString` | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `expires_at TIMESTAMPTZ NOT NULL`, bounded `VARCHAR` lengths matching `001` |
| `doctor_invitations` | `id`, `created_at`, `updated_at`, `doctor_id`, `code`, `used`, `used_at`, `expires_at` | `001`: naive timestamps, `code VARCHAR(64)` | `TIMESTAMPTZ` | `UTCDateTime`, `AutoString` | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `used_at TIMESTAMPTZ NULL`, `expires_at TIMESTAMPTZ NOT NULL`, `code VARCHAR(64) NOT NULL` |
| `appointments` | `id`, `created_at`, `updated_at`, `doctor_id`, `patient_id` | `001`: naive timestamps, `CASCADE` FKs | `TIMESTAMPTZ DEFAULT now()`, `CASCADE` FKs | `UTCDateTime DEFAULT now()`, `CASCADE` FKs | `TIMESTAMPTZ NOT NULL DEFAULT now()`, `CASCADE` FKs |
| `appointments` | `date`, `previous_slot_date` | `001`: `TIMESTAMP WITHOUT TZ` | `TIMESTAMPTZ` | `DateTime(timezone=False)` | **`DATE`** (`date NOT NULL`, `previous_slot_date NULL`) **[DECISION #2]** |
| `appointments` | `appointment_time`, `previous_slot_time` | `TIME WITHOUT TZ` | `TIME WITHOUT TZ` | `Time()` | `TIME WITHOUT TIME ZONE` (`appointment_time NOT NULL`, `previous_slot_time NULL`) |
| `appointments` | `starts_at`, `ends_at` | `TIMESTAMPTZ NOT NULL` | `TIMESTAMPTZ NOT NULL` | `DateTime(timezone=True) NOT NULL` | `TIMESTAMPTZ NOT NULL` + `CHECK (ends_at > starts_at)` + GiST exclusion |
| `appointments` | `slot_minutes`, `status`, `reason`, `history` | `INT`, `VARCHAR(20)`, `VARCHAR(1000)`, `TEXT` | `INT`, `VARCHAR`, `TEXT` | `Integer`, `AutoString` | `INTEGER NOT NULL`, `VARCHAR(20) NOT NULL`, `VARCHAR(1000) NOT NULL`, `TEXT NOT NULL` |
| `doctor_applications` | All 25 columns | `007` + `008` | **ABSENT** | Matches `007` + `008` | Exact `007` + `008` contract (`TIMESTAMPTZ`, `UUID`, `VARCHAR(N)`, `TEXT`, `BOOLEAN DEFAULT false`) |
| `doctor_application_documents` | All 9 columns | `007` | **ABSENT** | Matches `007` | Exact `007` contract (`TIMESTAMPTZ`, `CASCADE` FK, size/type/mime checks) |

---

## 2. Canonical `userrole` Enum Mapping

### 2.1 Proposed Contract **[DECISION #1]**

Retain PostgreSQL native enum `public.userrole` with uppercase labels in exact sort order:
1. `'PATIENT'`
2. `'DOCTOR'`
3. `'ADMIN'`

Keep Python `UserRole(str, PyEnum)` members and API contract lowercase:
- `UserRole.PATIENT = "patient"`
- `UserRole.DOCTOR = "doctor"`
- `UserRole.ADMIN = "admin"`

SQLAlchemy column mapping (already present in uncommitted `backend/app/models/user.py:51-61`):
```python
role: UserRole = Field(
    sa_column=Column(
        SAEnum(
            UserRole,
            name="userrole",
            native_enum=True,
            values_callable=lambda enum_cls: [member.name for member in enum_cls],
        ),
        nullable=False,
    )
)
```

### 2.2 Verification Against Application & Raw SQL Paths

- **ORM & API serialization:**
  - `auth_service._normalized_role(user)` reads `getattr(user.role, "value", user.role)` and returns lowercase `'patient'`, `'doctor'`, `'admin'`.
  - `dependencies._enforce_role(current_user, required_role)` compares `getattr(current_user.role, "value", str(current_user.role)) != required_role.value`.
  - `patients/routes.py`, `doctors/routes.py`, `appointments/routes.py` compare `UserRole.<ROLE>` or `UserRole.<ROLE>.value`.
  - `auth_service.register_patient`, `register_doctor`, `approve_doctor_application`, `create_doctor`, `activate_doctor_account`, `list_patients` pass lowercase strings `"patient"` / `"doctor"` or `UserRole` members. Wait: when raw string `"patient"` is assigned to `User(role="patient")`, SQLAlchemy's `Enum(UserRole, values_callable=...)` must resolve `"patient"` -> `UserRole.PATIENT` -> `.name` `'PATIENT'`. **Important edge case to verify in Day 2/5 tests:** verify both `User(role=UserRole.PATIENT)` AND `User(role="patient")` as well as `User.role == "patient"` in `list_patients` (`backend/app/services/auth_service.py:1820`) work with `SAEnum(UserRole, values_callable=...)`, and prefer `UserRole.PATIENT` consistently in ORM queries/models.
- **Raw SQL statements in existing tests & scripts (must be audited/updated if native `userrole` is approved):**
  The following raw SQL inserts hardcode lowercase `'doctor'`, `'patient'`, or `'admin'`, which fail with `InvalidTextRepresentationError` (`invalid input value for enum userrole: ...`) against native uppercase `public.userrole`:
  1. `backend/tests/integration/conftest.py:214` (`'admin'`)
  2. `backend/tests/integration/test_overlap_constraint.py:42, 70, 187, 214, 253` (`'doctor'`, `'patient'`)
  3. `backend/tests/integration/test_concurrent_booking_stress.py:95, 137` (`'doctor'`, `'patient'`)
  4. `backend/tests/integration/test_session_cookie_auth.py:239` (`'doctor'`)
  5. `backend/tests/integration/test_live_migration.py:219` (via `_create_doctor_and_patient_in_committed_tx`)
  6. `backend/scripts/seed_e2e_booking_fixture.py:92, 106` (`'admin'`, `'doctor'`)
  - Additionally, `auth_service.py:1820` (`User.role == "patient"`) and `auth_service.py:1426, 1534` (`user.role != "doctor"`) compare lowercase strings against `User.role` and must be verified with native `SAEnum(UserRole, values_callable=...)`.

### 2.3 Fresh vs Legacy Transition Rules

- **Fresh install (from `001_initial` `VARCHAR(20)` + `ck_users_role`):**
  1. Preflight check: verify no row in `users.role` falls outside `('patient', 'doctor', 'admin', 'PATIENT', 'DOCTOR', 'ADMIN')`. Abort if any unknown value exists.
  2. Create `TYPE public.userrole AS ENUM ('PATIENT', 'DOCTOR', 'ADMIN')` if absent (or validate exact label order if present).
  3. Drop `ck_users_role` and `ix_users_role` if dependent on old expression, alter `users.role TYPE public.userrole USING upper(role)::public.userrole`, recreate `ix_users_role`.
- **Legacy adoption (already `public.userrole`):**
  1. Inspect `pg_enum` for `public.userrole`: require exact labels in exact order `['PATIENT', 'DOCTOR', 'ADMIN']`. Fail closed on missing/extra/reordered labels.
  2. Verify `users.role` column type is `public.userrole` and `NOT NULL`. Do **not** drop or recreate `userrole`.

---

## 3. Fresh-Install Migration Architecture

### 3.1 Why the Current Chain Is Broken for Fresh Installs

Running `alembic upgrade head` on an empty database currently finishes at `008_doctor_credentials_verification`, but the resulting schema fails ORM operations (`SQLSTATE 42704: type "userrole" does not exist`) and exhibits ~60 metadata differences against `SQLModel.metadata`:
- `users.role` is `VARCHAR(20)` with lowercase check instead of `public.userrole`.
- Base timestamps (`created_at`, `updated_at`) and domain timestamps (`last_login_at`, `date_of_birth`, `registered_on`, `expires_at`, `used_at`) are `TIMESTAMP WITHOUT TIME ZONE` without `now()` server defaults, whereas `TimestampMixin` and `neondb` use `TIMESTAMPTZ` with `server_default=now()`.
- `appointments.date` / `previous_slot_date` are `TIMESTAMP WITHOUT TIME ZONE` (or proposed `DATE`).
- `doctor_profiles.timezone_name` has `VARCHAR(50) DEFAULT 'UTC'` in `006`, while `SQLModel.metadata` has unbounded `AutoString()` without `server_default`.
- Check constraints and indexes differ between `001_initial` and `SQLModel.metadata`.

### 3.2 Recommended Fresh-Install Design

- **Preserve historical revisions `001_initial` .. `008_doctor_credentials_verification` unmodified** (unless human inventory proves `006`–`008` have never been applied anywhere and explicitly approves rewriting history — **[DECISION #7]**).
- Add a **forward convergence migration `009_reconcile_canonical_schema`** (revising `008_doctor_credentials_verification`) that executes idempotently and catalog-aware on top of a `008` fresh schema:
  1. Converts `users.role` from lowercase `VARCHAR(20)` + `ck_users_role` to `public.userrole` (`PATIENT`, `DOCTOR`, `ADMIN`) using explicit preflight validation.
  2. Aligns `created_at`/`updated_at` (`TIMESTAMPTZ NOT NULL DEFAULT now()`) and other instant timestamps (`last_login_at`, `registered_on`, `expires_at`, `used_at`, `admin_reviewed_at`, `date_of_birth`) to `TIMESTAMPTZ`, interpreting naive UTC timestamps via `AT TIME ZONE 'UTC'`.
  3. Converts `appointments.date` and `appointments.previous_slot_date` to the approved canonical type (`DATE` if Proposal #2 is approved, preserving `uq_appointment_doctor_date_time_slot` and `ix_appointments_active_slots`).
  4. Reconciles `doctor_profiles.timezone_name`, `slot_minutes` check/ORM alignment, duplicate indexes, and missing check constraints so `alembic check` / `MigrationContext.compare_metadata` produces zero unexpected drift.
- **Note on `alembic_version` column width:** `alembic/env.py:_prepare_version_table` already creates/widens `alembic_version.version_num` to `VARCHAR(255)` before running migrations, preventing `VARCHAR(32)` truncation errors on revision names like `008_doctor_credentials_verification` (35 chars) or `009_reconcile_canonical_schema`.

---

## 4. Existing Legacy Database Adoption Architecture

### 4.1 Observed Legacy Starting States

From `audit_findings.md`:
1. **State L1 (`production`-shaped `neondb`):** `alembic_version` contains 1 row (`001_initial`), while the actual schema has:
   - All 9 baseline tables (`users`, `patient_profiles`, `doctor_profiles`, `admin_profiles`, `user_sessions`, `saved_doctors`, `doctor_invitations`, `appointments`, `alembic_version`).
   - Native `public.userrole` (`PATIENT`, `DOCTOR`, `ADMIN`).
   - Existing `doctor_profiles.timezone_name` (`VARCHAR NOT NULL`, no default, populated with existing values).
   - 26 `TIMESTAMPTZ` columns (`created_at`/`updated_at` with `now()` defaults; `appointments.date` & `previous_slot_date` are `TIMESTAMPTZ`).
   - **Missing:** `btree_gist`, `no_overlapping_appointments`, `doctor_applications`, `doctor_application_documents`, `doctor_profiles.credentials_verified*`, `ix_users_email_lower`, `ix_appointments_active_slots`, and all check constraints.
   - **Duplicate indexes:** redundant ordinary/unique indexes alongside unique constraints on profile `user_id`s.
2. **State L2 (`schema-repair-test`-shaped `neondb`):** Identical 9-table catalog to L1, except `alembic_version` exists with **0 rows**.
3. **State F1 (Fresh `008`):** Created by running `001`..`008` on an empty DB (`users.role` is `VARCHAR`, naive timestamps, has `007`/`008` tables/columns).
4. **State F0 (Empty DB):** No application tables, no `alembic_version`.

### 4.2 Why Blind `upgrade` and Blind `stamp` Are Unsafe

- Blind `alembic upgrade head` from L1 fails at `006_add_doctor_timezone` with `SQLSTATE 42701` (`column "timezone_name" of relation "doctor_profiles" already exists`), rolling back `add_exclusion_constraint`.
- Blind `alembic upgrade head` from L2 starts at base (`001_initial`) and fails immediately on existing `users` table (`DuplicateTable`).
- Blind `alembic stamp` to `008` or `009` would falsely claim `doctor_applications`, `doctor_application_documents`, `credentials_verified`, `btree_gist`, and `no_overlapping_appointments` exist, causing runtime `UndefinedTable` / `UndefinedColumn` errors and leaving overlap protection disabled.

### 4.3 Catalog-Verified Adoption & Reconciliation Architecture

Rather than modifying historical `006` to silently ignore `DuplicateColumn` (which still fails on L2 with 0 version rows and leaves L1's `001` vs `TIMESTAMPTZ` / `userrole` drift unresolved), legacy adoption must operate as an **explicit, transactional, catalog-verified reconciler** (implemented as a guarded reconciliation module + CLI / explicit adoption command, **not** blind `IF NOT EXISTS`):

1. **Pre-adoption Classification & Refusal (Fail-Closed):**
   - Inspect `alembic_version`, `pg_extension`, `pg_type`/`pg_enum`, `information_schema.columns`, `pg_constraint`, `pg_index`, and `pg_class`.
   - Accept **only** positively identified starting states (`L1`, `L2`, or explicitly matched intermediate sub-states). Refuse any `UNKNOWN_STATE`, `MULTIPLE_VERSION_ROWS`, wrong column type/nullability, unexpected `userrole` labels, or `NULL` values in `NOT NULL` targets.
2. **Pre-flight Data Invariant Checks (Before Any DDL):**
   - Verify active appointment overlaps == 0 (`build_overlap_precheck_queries`).
   - Verify no `appointments` violate `ends_at > starts_at` or invalid `status`.
   - Verify `doctor_profiles.timezone_name` has no `NULL`/empty values and every existing value is a valid IANA zone (or document/quarantine invalid strings before proceeding).
   - Verify `doctor_profiles` without linked applications will default to `credentials_verified = false`.
3. **Catalog-Verified Object Adoption & Missing Object Creation (Inside Single Transaction where PostgreSQL permits):**
   - Adopt `public.userrole` only after verifying exact labels `('PATIENT', 'DOCTOR', 'ADMIN')`.
   - Adopt `doctor_profiles.timezone_name` without altering existing values; normalize type/default (`VARCHAR(50) DEFAULT 'UTC'`) only after validating max string length `<= 50` and zero NULLs.
   - Reconcile `appointments.date` / `previous_slot_date` using the approved timezone/calendar policy (§5).
   - Install `btree_gist` (if missing) and create `no_overlapping_appointments` + `appointments_ends_after_starts` + `ck_appointments_status` (if missing and validated).
   - Create `doctor_applications` and `doctor_application_documents` (matching `007` + `008` full column/constraint/index contract) if absent, or verify exact parity if present.
   - Add `doctor_profiles.credentials_verified` (`DEFAULT false NOT NULL`), `credentials_verified_at`, `credentials_verified_by`, and FK to `users.id`; run safe backfill requiring both reviewer ID and review timestamp (§7).
   - Reconcile missing partial/expression indexes (`ix_users_email_lower`, `ix_appointments_active_slots`) and redundant index cleanup per §9.
4. **Post-condition Verification & Version Recording:**
   - Re-query catalog and compare against the canonical contract + verify pre/post table row counts and user/profile/appointment digests are unchanged.
   - **Only after all postconditions pass**, write the single canonical head revision (`009_reconcile_canonical_schema`) into `alembic_version` inside the same transaction (or roll back the entire transaction on any failure).
5. **Re-run Idempotence:**
   - Running the reconciler again on a database already at canonical head verifies parity and exits as a no-op with zero DDL mutations.

> **Note on `scripts/detect_migration_state.py`:** Currently `detect_migration_state.py` only recognizes `001_initial`, `add_exclusion_constraint`, `006_add_doctor_timezone` (marking `007`, `008`, `009`, and 0-row `alembic_version` as `UNKNOWN_REVISION` / `UNKNOWN_STATE`) and uses `tests.db_safety` restricted to `medislot_integration_test`. It must be updated alongside the reconciler in later days to classify `007`/`008`/`009` and `L1`/`L2` states accurately while keeping all remote/production safeguards intact.

---

## 5. Timezone and Appointment Date Semantics

### 5.1 Current Code & Data Behavior

- **Interval columns (`starts_at`, `ends_at`):** Always `TIMESTAMPTZ NOT NULL`, computed in UTC by `app/services/appointment_service.py:_utc_starts_ends(local_date, local_time, slot_minutes, tz_name)` using Python `zoneinfo.ZoneInfo(tz_name)` with explicit rejection of DST spring-forward nonexistent times and fall-back ambiguous times.
- **Calendar-day columns (`appointments.date`, `appointments.previous_slot_date`):**
  - `001_initial` and ORM `Appointment` declare `DateTime(timezone=False)` (`TIMESTAMP WITHOUT TIME ZONE`).
  - `appointment_service.py:478`, `appointments/routes.py:373`, and `doctors/routes.py:394` write `datetime.combine(target_date, time.min)` (naive midnight `00:00:00` representing the **clinic-local calendar date**), and `appointments/routes.py:371` / `doctors/routes.py:392` assign `apt.previous_slot_date = apt.date`.
  - `appointment_service.py:332-337` (`get_available_slots`) queries `Appointment.date == datetime.combine(target, time.min)`.
  - `admin/routes.py:335-360` already parses `start_date`/`end_date` to `datetime.date` (`Appointment.date >= start_dt`, `<= end_dt`), and `admin/routes.py:377` / `patients/routes.py:107` call `appointment.date.isoformat()` directly (emitting `YYYY-MM-DDTHH:MM:SS` on `DateTime`, unlike `appointments/routes.py:50` and `doctors/routes.py:280` which strip `.date().isoformat()`).
  - Integration tests (`test_overlap_constraint.py:161, 466, 563`, `test_concurrent_booking_stress.py:288`, `test_live_migration.py:252`) bind `:date` using `starts_at.replace(tzinfo=None)`.
  - **The mismatch in `neondb`:** `neondb` defines `date` and `previous_slot_date` as `TIMESTAMPTZ`. As proven in Phase 2 (`audit_findings.md:487-492`), writing `2026-03-08 00:00:00+05:30` returns `2026-03-07 18:30:00+00:00` — shifting the calendar day from `2026-03-08` to `2026-03-07`, AND mixing aware DB values with naive ORM columns risks `asyncpg` naive/aware `DataError` or silent day shifts!

### 5.2 Proposed Contract **[DECISION #2]**

- **Retain `TIMESTAMPTZ` for true instants:** `appointments.starts_at`, `appointments.ends_at`, and all audit/expiry timestamps (`created_at`, `updated_at`, `last_login_at`, `expires_at`, `used_at`, `admin_reviewed_at`, `credentials_reviewed_at`, `credentials_verified_at`, `activated_at`, `status_token_expires_at`, `registered_on`).
- **Convert `appointments.date` and `appointments.previous_slot_date` to PostgreSQL `DATE`** (`datetime.date` in Python/SQLAlchemy `sa.Date()`):
  - `appointments.date DATE NOT NULL`
  - `appointments.previous_slot_date DATE NULL`
- **Why `DATE` is superior to `TIMESTAMP` or `TIMESTAMPTZ` for calendar-day fields:**
  1. Matches API contract (`AppointmentCreate.date: date`, `YYYY-MM-DD` strings in responses and `get_available_slots` queries).
  2. Eliminates DST/UTC-offset calendar-day shifting (`2026-03-08` never turns into `2026-03-07 18:30:00+00:00`).
  3. Eliminates aware-vs-naive `asyncpg` mismatch when copying `apt.previous_slot_date = apt.date` during rescheduling.
  4. Preserves `uq_appointment_doctor_date_time_slot (doctor_id, date, appointment_time, slot_minutes)` and `ix_appointments_active_slots` cleanly.
- **Required code & migration adjustments if `DATE` is approved:**
  - Update `Appointment.date: date_type` (`sa.Date()`, `nullable=False`) and `Appointment.previous_slot_date: date_type | None` (`sa.Date()`, `nullable=True`).
  - Replace `datetime.combine(target_date, time.min)` in `appointment_service.py`, `appointments/routes.py`, `doctors/routes.py`, and `test_live_migration.py` / `test_overlap_constraint.py` with `target_date` (`date`).
  - Migration conversion for non-empty databases: requires explicit conversion expression only after verifying existing rows (currently `neondb` `appointments` count is `0`; for fresh `001`–`008` `TIMESTAMP WITHOUT TZ` at midnight, `date::date` is lossless).
- **Special note on `PatientProfile.date_of_birth` [DECISION #5]:**
  - `neondb` currently has **15 populated `patient_profiles` rows** with `date_of_birth` stored as `TIMESTAMPTZ`.
  - `auth_service.register_patient` writes `datetime.combine(dob, datetime.min.time(), tzinfo=UTC)`.
  - Do **not** alter `PatientProfile.date_of_birth` column type in PostgreSQL without first auditing those 15 rows' stored offsets/times (on a later approved maintenance inspection) to ensure no off-UTC midnight shifts a birth date. Keep `TIMESTAMPTZ` (`UTCDateTime`) in ORM metadata and `Column(DateTime(timezone=True), nullable=False)` unless a separate `DATE` migration is explicitly approved after inspecting the 15 rows' timezone convention.

---

## 6. Doctor Timezone Column Contract

### 6.1 Current Discrepancy

| Source | Type | Nullability | Server Default | Python Default |
|---|---|---|---|---|
| `006_add_doctor_timezone.py` | `VARCHAR(50)` | `NOT NULL` | `'UTC'` | N/A |
| `neondb` (`production` & `schema-repair-test`) | `character varying` (unbounded) | `NOT NULL` | None | N/A |
| ORM (`DoctorProfile.timezone_name`) | `AutoString()` (unbounded) | `NOT NULL` | None | `"UTC"` |

### 6.2 Proposed Contract **[DECISION #3]**

- **Canonical type & default:** `VARCHAR(50) NOT NULL DEFAULT 'UTC'` (wrapped in `sa_column=Column(String(50), nullable=False, server_default="UTC")` on `DoctorProfile.timezone_name` with `default="UTC"`).
- **Why `VARCHAR(50)` + `server_default='UTC'`:**
  - All standard IANA timezone names (longest is ~32 chars, e.g., `America/Argentina/ComodRivadavia`) fit within 50 chars.
  - Matches migration `006_add_doctor_timezone.py` and guarantees raw SQL inserts (like existing integration tests in `test_overlap_constraint.py` and `test_concurrent_booking_stress.py`, which omit `timezone_name`!) continue to succeed without `NotNullViolationError`!
- **Data preservation rule:**
  - On legacy databases where `timezone_name` already exists:
    1. Check `SELECT count(*) FROM doctor_profiles WHERE timezone_name IS NULL OR btrim(timezone_name) = '' OR char_length(timezone_name) > 50` (must be `0`).
    2. Validate existing non-null values (e.g., `America/Los_Angeles`) against IANA zones; **never** overwrite existing values with `'UTC'`.
    3. Issue `ALTER TABLE doctor_profiles ALTER COLUMN timezone_name TYPE VARCHAR(50), ALTER COLUMN timezone_name SET DEFAULT 'UTC'` (setting `NOT NULL` only if not already set).

---

## 7. Credential Verification Backfill Rules

### 7.1 Confirmed Defect in Revision 008

`backend/alembic/versions/008_doctor_credentials_verification.py:98-106` executes:
```sql
UPDATE doctor_profiles AS dp
SET credentials_verified = true,
    credentials_verified_at = da.credentials_reviewed_at,
    credentials_verified_by = da.credentials_reviewer_id
FROM doctor_applications AS da
WHERE da.user_id = dp.user_id
  AND da.credentials_verified = true
  AND da.credentials_reviewer_id IS NOT NULL
```
Phase 2 testing (`audit_findings.md:530-534`) confirmed this allows a doctor profile to be marked `credentials_verified = true` while `credentials_verified_at` is `NULL`. Meanwhile, `auth_service.approve_doctor_application` (`lines 1290-1295`) explicitly enforces that both `credentials_reviewer_id` AND `credentials_reviewed_at` are non-null (note `activate_doctor_account` at `auth_service.py:1444` checks only `credentials_reviewer_id is not None` when copying `credentials_reviewed_at`, which should also be hardened if `credentials_verified` requires both).

### 7.2 Proposed Canonical Backfill Rule **[DECISION #4]**

1. `doctor_profiles.credentials_verified` is always created with `NOT NULL DEFAULT false` (fail-closed).
2. Backfill sets `credentials_verified = true` **if and only if** a linked `doctor_applications` row satisfies ALL of:
   - `da.user_id = dp.user_id`
   - `da.credentials_verified = true`
   - `da.credentials_reviewer_id IS NOT NULL`
   - `da.credentials_reviewed_at IS NOT NULL`
   - *(Optional check for confirmation: `da.status = 'approved'` — note `verify_doctor_application_credentials` can verify before approval, though `dp` only exists after approval/creation.)*
3. **Never** infer `credentials_verified = true` from `doctor_profiles.is_active = true`, `users.role = 'DOCTOR'`, or `users.is_active = true`.
4. **Operational impact requiring explicit confirmation:** Production `neondb` has **8 `doctor_profiles`** and **0 `doctor_applications`** rows. Under this fail-closed rule, all 8 legacy doctors will have `credentials_verified = false` immediately after reconciliation and will **not appear in public listings or accept bookings** until an administrator reviews/verifies them (or an approved operator verification workflow runs post-migration).

---

## 8. Exclusion Constraint and Extension Requirements

1. **Extension:** `btree_gist` must exist before creating the GiST exclusion constraint:
   - `CREATE EXTENSION IF NOT EXISTS btree_gist` (transactional in PostgreSQL; already confirmed available on Neon `medislot_integration_test`).
2. **Constraint definition (`no_overlapping_appointments` on `public.appointments`):**
   ```sql
   ALTER TABLE public.appointments
   ADD CONSTRAINT no_overlapping_appointments
   EXCLUDE USING gist (
       doctor_id WITH =,
       tstzrange(starts_at, ends_at, '[)') WITH &&
   )
   WHERE (status IN ('Scheduled', 'Rescheduled'))
   ```
3. **Supporting invariants:**
   - `appointments.doctor_id` is `UUID NOT NULL`.
   - `appointments.starts_at`, `ends_at` are `TIMESTAMPTZ NOT NULL`.
   - `CHECK (ends_at > starts_at)` (`appointments_ends_after_starts`) prevents inverted/empty ranges before range construction.
   - `CHECK (status IN ('Scheduled', 'Completed', 'Cancelled', 'Rescheduled'))` (`ck_appointments_status`).
4. **Preflight requirement:** Immediately prior to adding `no_overlapping_appointments`, execute the `build_overlap_precheck_queries("public.appointments")` count + diagnostic sample. If `total_count > 0`, abort cleanly without modifying or deleting any appointment rows.
5. **Locking:** Adding an `EXCLUDE` constraint takes an `ACCESS EXCLUSIVE` lock on `appointments` while scanning existing rows. In production, coordinate a maintenance window / pause booking writes.

---

## 9. Index, FK, Unique Constraint, and Check Constraint Reconciliation

### 9.1 Inventory of Confirmed Drift Across Sources

| Object / Area | `001`–`008` Chain | Legacy `neondb` (`audit_findings.md`) | `SQLModel.metadata` | Canonical Reconciliation Action |
|---|---|---|---|---|
| `users` email uniqueness & case-insensitivity | `uq_users_email` (`UniqueConstraint`), `ix_users_email_lower` (`lower(email)`, non-unique) | `uq_users_email` (no `ix_users_email_lower`) | `ix_users_email_unique` (unique index on `email`, no `uq_users_email`, no `ix_users_email_lower`) | Keep `uq_users_email` (or unique index) + add/keep `ix_users_email_lower` (`lower(email)`). Align ORM `__table_args__` so no duplicate index is generated. |
| `users.role` check & index | `ck_users_role`, `ix_users_role` | `ix_users_role` (no check; native enum) | `ix_users_role` (no check; native enum) | Drop `ck_users_role` when converting to native `public.userrole`; retain `ix_users_role`. |
| Profile `user_id` indexes (`admin_profiles`, `patient_profiles`, `doctor_profiles`) | `UniqueConstraint("user_id")` **AND** non-unique `ix_*_user_id` | Both `UniqueConstraint` + separate index (duplicate index work) | `UniqueConstraint("user_id")` **AND** `Index("ix_*_user_id", unique=True)` | Reconcile to **one** unique enforcement (`UniqueConstraint` or unique index, or match `SQLModel.metadata` consistently without redundant duplicate non-unique + unique pair). |
| `user_sessions.token` / `doctor_invitations.code` | `UniqueConstraint` + separate non-unique `ix_*` | Both constraint + index | `Index(..., unique=True)` only | Consolidate to single unique index/constraint and align ORM metadata. |
| `appointments` active-slot & interval checks | `ix_appointments_active_slots` (partial `WHERE status IN ('Scheduled','Rescheduled')`), `appointments_ends_after_starts`, `ck_appointments_status`, `uq_appointment_doctor_date_time_slot` | Has `uq_appointment_doctor_date_time_slot`; **missing** `ix_appointments_active_slots` and both check constraints | Has `uq_appointment_doctor_date_time_slot`; **missing** `ix_appointments_active_slots` and both check constraints | Declare `ix_appointments_active_slots`, `appointments_ends_after_starts`, `ck_appointments_status` in canonical schema AND in `Appointment.__table_args__` so metadata matches DB. |
| `doctor_profiles` checks & `slot_minutes` bound | `chk_doctor_exp_years` (`0..60`), `chk_doctor_slot_minutes` (`5..240`), `chk_doctor_rating` (`0..5`) | **Missing** all 3 checks | Pydantic `slot_minutes` `le=120` (ignored by `SQLModel(table=True)`); routes parse raw `request.json()` without `AvailabilityInput` (`le=240`); **no** `CheckConstraint`s in `__table_args__` | Add all 3 `CheckConstraint`s to canonical DB and `DoctorProfile.__table_args__`, wire schema validation in routes, and reconcile `slot_minutes` upper bound (`120` vs `240` **[DECISION #6]**). |
| `appointments` `id` / `pk` / `ix_*_id` | `001` creates PK on `id` (no separate `ix_<table>_id`); `007` creates `ix_doctor_applications_id` and `ix_doctor_application_documents_id` | No redundant `ix_<table>_id` on `001` tables | `UUIDModel` sets `sa_column_kwargs={"index": True}` creating redundant `ix_<table>_id` on all 10 tables! | Remove redundant `sa_column_kwargs={"index": True}` from `UUIDModel.id` (PK already creates a unique B-tree index!) and align `007` tables consistently, eliminating 8–10 useless duplicate PK indexes. |
| `doctor_applications` & `doctor_application_documents` | Exact `007` + `008` FKs (`user_id`, `admin_reviewer_id`, `credentials_reviewer_id`, `application_id ON DELETE CASCADE`), checks, and 3 partial unique indexes | Absent | Matches `007` + `008` | Create identically on legacy adoption; keep `007`/`008` contract canonical. |
| `doctor_profiles.credentials_verified_by` FK | `fk_doctor_profiles_credentials_verified_by_users` (`ON DELETE NO ACTION` / `None`) | Absent | `foreign_key="users.id"` (`ondelete=None`) | Keep `NO ACTION` / `SET NULL` audit trail (do not `CASCADE` delete doctor profiles if an admin user is touched; explicit `ON DELETE SET NULL` or `NO ACTION` — matches `008`). |

---

## 10. Data Preservation and Failure Recovery Strategy

1. **Zero destructive data operations:**
   - Never drop/recreate `users`, `patient_profiles`, `doctor_profiles`, `user_sessions`, or `appointments`.
   - Never overwrite existing `doctor_profiles.timezone_name` values.
   - Never merge or delete conflicting `doctor_applications` rows (`008` normalized registration preflight already aborts on collision).
   - Never delete overlapping `appointments` (`add_exclusion_constraint` preflight aborts on overlap).
2. **Pre-migration invariants & snapshots (local test & production checklist):**
   - Capture per-table row counts (`users`, `patient_profiles`, `doctor_profiles`, `user_sessions`, `appointments`, etc.) and non-secret structural digests (`md5(string_agg(id::text || ':' || role::text, ',' ORDER BY id))`, `doctor_profiles` timezone digests, `appointments` instant digests) before and after migration.
   - Require a verified Neon PITR recovery point / `pg_dump` backup taken immediately before any future approved production run, and rehearse restore into an isolated scratch target.
3. **Failure atomicity:**
   - PostgreSQL executes `CREATE EXTENSION`, `CREATE TYPE`, `ALTER TABLE`, `CREATE INDEX` (non-concurrent), `UPDATE`, and `alembic_version` updates transactionally inside `alembic/env.py`'s transaction (`with context.begin_transaction():`).
   - Any preflight error, constraint validation failure, or unexpected DDL error rolls back the entire transaction atomically, leaving `alembic_version`, row counts, and existing catalog objects untouched (as verified in Phase 2C Test B).

---

## 11. Rollback and Forward-Recovery Strategy

### 11.1 Known Downgrade Hazards in Historical Revisions

- **`008_doctor_credentials_verification.downgrade()`:** Drops `doctor_applications.activated_at` (irrecoverable — no source column) and drops `doctor_profiles.credentials_verified*` (regresses bookability gating and destroys per-profile verification evidence).
- **`007_doctor_applications.downgrade()`:** Blocks with `RuntimeError` if rows exist; if emptied and dropped, loses all application/document metadata while leaving orphaned private PDFs in `backend/private_uploads/doctor_applications/`.
- **`006_add_doctor_timezone.downgrade()`:** Unconditionally runs `DROP COLUMN timezone_name`, which would **destroy** pre-existing doctor timezone values on a legacy-adopted database!
- **`001_initial.downgrade()`:** Drops all 8 core tables.

### 11.2 Operational Policy

- **Production / populated environments:** **Do not use `alembic downgrade` for recovery.** Recover via:
  1. Automatic PostgreSQL transaction rollback (if failure occurs mid-migration), OR
  2. Forward corrective migration (`010_...`) after diagnosis, OR
  3. Restore from the pre-migration Neon PITR / `pg_dump` snapshot.
- **Disposable test environments only:** Test downgrades only on empty/synthetic disposable local databases where data loss is intentional and expected.

---

## 12. Test Matrix for Every Supported Starting Schema

*(Expanded into full executable test cases in Day 2's `MIGRATION_TEST_MATRIX.md`.)*

| ID | Starting Schema State | Key Conditions / Synthetic Fixture | Expected Outcome |
|---|---|---|---|
| **M1** | Empty database (no tables, no `alembic_version`) | Fresh local `medislot_migration_test` | Upgrades cleanly to canonical head; matches `SQLModel.metadata` with 0 drift; ORM CRUD for all 3 roles + booking/overlap works. |
| **M2** | Fresh `001`..`008` chain DB (pre-`009`) | Synthetic users (`VARCHAR` lowercase roles), naive timestamps, `doctor_applications` | `009` upgrades cleanly to canonical head; roles mapped to uppercase `userrole`; counts/IDs/timestamps preserved. |
| **M3** | Legacy `neondb` shape (`alembic_version = '001_initial'`) | Native `userrole`, existing `timezone_name='America/Los_Angeles'`, `TIMESTAMPTZ` cols, 0 `doctor_applications`, synthetic users/doctors/sessions/appointments | Legacy adoption/reconciler succeeds; preserves all row counts, IDs, roles, and `timezone_name`; installs `btree_gist`, exclusion constraint, `007` tables, `008` cols (doctors default unverified); advances `alembic_version` to canonical head. |
| **M4** | Legacy `neondb` shape (`alembic_version` exists, 0 rows — `schema-repair-test` shape) | Same catalog as M3 with empty `alembic_version` | Reconciler positively recognizes L2 shape, applies missing objects safely, preserves all rows, advances `alembic_version` to canonical head. |
| **M5** | Re-run / Idempotence (M1 or M3 already at canonical head) | Second execution of `alembic upgrade head` and/or reconciler | Complete no-op; zero duplicate objects, zero row changes. |
| **M6** | Credential backfill policy cases | (a) App verified + reviewer + timestamp; (b) App verified + reviewer + `NULL` timestamp; (c) Doctor with no app (`is_active=true`) | (a) `credentials_verified=true`; (b) and (c) remain `credentials_verified=false` (fail-closed, unbookable). |
| **M7** | Appointment date & DST boundary cases | Clinic in `America/New_York` / `Asia/Kolkata`, booking/rescheduling around `00:00` and DST transitions, adjacent `[10:00,10:30)` + `[10:30,11:00)`, overlapping, cancelled | Calendar `date`/`previous_slot_date` never shift across UTC midnight; exclusion rejects overlaps, allows adjacent & cancelled; DST gap/ambiguity rejected. |
| **M8** | Failure & refusal cases (fail-closed) | (a) Unknown `userrole` labels; (b) `timezone_name` wrong type or `NULL`/empty/`>50` chars; (c) Existing overlapping active appointments; (d) Duplicate normalized registration numbers; (e) Unknown partial schema; (f) Simulated mid-migration error | Every case aborts cleanly before version advancement; atomic rollback leaves row counts, digests, schema, and `alembic_version` unchanged. |

---

## 13. Risks and Unresolved Decisions

### 13.1 Product & Architecture Decisions Requiring Human Confirmation

1. **[DECISION #1] Canonical role contract:** Confirm retaining PostgreSQL native enum `public.userrole` (`PATIENT`, `DOCTOR`, `ADMIN`) with lowercase Python/API role values (`patient`, `doctor`, `admin`), AND confirm updating the raw SQL inserts in integration tests (`conftest.py`, `test_overlap_constraint.py`, `test_concurrent_booking_stress.py`, `test_session_cookie_auth.py`) and `scripts/seed_e2e_booking_fixture.py` from lowercase `'patient'`/`'doctor'`/`'admin'` to uppercase `'PATIENT'`/`'DOCTOR'`/`'ADMIN'`.
2. **[DECISION #2] Appointment calendar-day column type:** Confirm converting `appointments.date` and `appointments.previous_slot_date` to PostgreSQL `DATE` (clinic-local calendar date) while keeping `starts_at` and `ends_at` as `TIMESTAMPTZ` (UTC instants), and updating `appointment_service.py`, route handlers, and ORM `Appointment` accordingly.
3. **[DECISION #3] Doctor `timezone_name` contract:** Confirm canonical `VARCHAR(50) NOT NULL DEFAULT 'UTC'` (both database `server_default='UTC'` and ORM `Column(String(50), nullable=False, server_default="UTC")`), while preserving all existing non-null values in legacy databases.
4. **[DECISION #4] Credential verification backfill & legacy doctor impact:** Confirm requiring **both** `credentials_reviewer_id IS NOT NULL` **and** `credentials_reviewed_at IS NOT NULL` (in addition to `credentials_verified = true`), AND confirm acceptance of the operational consequence that the **8 existing `doctor_profiles` in production** (which have no `doctor_applications` records) will become `credentials_verified = false` (unbookable) until explicitly verified by an administrator.
5. **[DECISION #5] `PatientProfile.date_of_birth` & base timestamp contract:** Confirm `TIMESTAMPTZ NOT NULL DEFAULT now()` for all audit/instant timestamps (`created_at`, `updated_at`, etc.), and confirm keeping `PatientProfile.date_of_birth` as `TIMESTAMPTZ` (fixing ORM `Column(DateTime(timezone=True))`) unless you explicitly request auditing the 15 existing production rows' values before considering a `DATE` conversion.
6. **[DECISION #6] `slot_minutes` upper bound:** Reconcile `DoctorProfile.slot_minutes` (`le=120` in `user.py` & `auth_service.py` docstring) vs `Appointment.slot_minutes` (`le=240`), `chk_doctor_slot_minutes` (`5..240`), and `AvailabilityInput` (`le=240`). Confirm whether the canonical limit is `120` or `240` everywhere.
7. **[DECISION #7] Historical migration immutability vs amendment:** Confirm keeping historical `001_initial`..`008` files immutable and performing canonical convergence in a new revision `009` + catalog-verified legacy adoption reconciler (and confirm no undocumented deployed environments exist beyond `production` and `schema-repair-test`).
8. **[DECISION #8] Document storage persistence (`doctor_application_documents`):** Confirm deployment storage strategy for `backend/private_uploads/doctor_applications/` (local disk is ephemeral on Render unless a persistent disk or object storage is attached).

### 13.2 Key Technical Risks

- **SQLModel `Field(sa_column=...)` silent fallback:** Any model field without `Column(...)` silently ignores length/type/default arguments (`auto_string`, `UTCDateTime`), which caused the hidden divergence between source code and `SQLModel.metadata`. Every bounded/typed column in `user.py` and `appointment.py` must be audited and wrapped in `Column(...)` on Day 4.
- **Unverified legacy doctor lock-out on go-live:** If the 8 existing doctors in production should remain bookable immediately after production migration, an explicit admin verification step (or approved seeding/review runbook) must be prepared before production cutover.
- **Locking on `appointments` / `users`:** `ALTER TABLE` for role conversion or `EXCLUDE USING gist` takes `ACCESS EXCLUSIVE` lock; acceptable during a scheduled maintenance window on low-row tables, but must be rehearsed.

---

## 14. Exact Implementation Sequence (Gated on Human Approval)

1. **Day 2 (Validation & Test Matrix):** Cross-check every table, constraint, and edge case in this design against the repository and produce `MIGRATION_TEST_MATRIX.md` (read-only).
2. **Day 3 (Safety Infrastructure Audit):** Verify `app/core/safety.py`, `alembic/env.py`, `app/db/migration_precheck.py`, `scripts/detect_migration_state.py`, and test fixtures enforce loopback-only, explicit disposable confirmation, and non-production isolation.
3. **Day 4 (Canonical ORM & Schema Alignment — after Decisions #1–#8 approved):**
   - Fix `Field(sa_column=Column(...))` across `user.py` and `appointment.py` so `SQLModel.metadata` matches the canonical contract.
   - Align `Appointment.date` / `previous_slot_date`, `DoctorProfile.timezone_name`, `slot_minutes` bounds, `UUIDModel` index flags, and table constraints/indexes.
   - Update affected appointment service/route date handling and raw SQL enum literals in tests/seed scripts.
4. **Day 5 (Fresh-Install Convergence Migration):**
   - Author `009_reconcile_canonical_schema` (and verify `001`..`009` on an empty local disposable `medislot_migration_test` DB).
   - Assert zero metadata drift against `SQLModel.metadata` and full ORM/API/exclusion constraint verification.
5. **Day 6 (Legacy Adoption Path):**
   - Implement catalog-verified legacy reconciler (and update `detect_migration_state.py` to classify `L1`, `L2`, `007`, `008`, `009`).
   - Test against isolated local `L1` and `L2` synthetic fixtures with row-count and digest assertions.
6. **Day 7 (Failure, Idempotence & Recovery Suite):**
   - Execute full `MIGRATION_TEST_MATRIX.md` (`M1`–`M8`) on disposable local PostgreSQL containers and publish `MIGRATION_VALIDATION_REPORT.md`.

DESIGN READY FOR HUMAN REVIEW
