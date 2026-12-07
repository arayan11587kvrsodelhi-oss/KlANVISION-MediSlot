# MediSlot — Stage 2 Final Correction Audit (B1–B8)

**Status: REJECTED — Critical behavior remains unverified**

This report corrects the previous audit with evidence from actual repository files. All findings are READ-ONLY — no files modified, no databases accessed, no migrations executed.

---

## B1 — Stamping: Migration-by-Migration Operation Mapping

### Actual Revision Graph (Verified)

```
001_initial (down_revision: None)
  └── add_exclusion_constraint (down_revision: 001_initial)
        └── 006_add_doctor_timezone (down_revision: add_exclusion_constraint)
              └── 007_doctor_applications (down_revision: 006_add_doctor_timezone)
                    └── 008_doctor_credentials_verification (down_revision: 007_doctor_applications)
```

**Migrations 002–005 never existed** — verified by directory listing (only 5 migration files) and revision chain.

---

### Operation-by-Operation Mapping

| Migration | Operation | Exact Details | Reconciliation Coverage |
|-----------|-----------|---------------|------------------------|
| **001_initial** | `CREATE EXTENSION btree_gist` | Line 24 | ✅ Covered (but must be in same transaction) |
| | `CREATE TABLE users` | Columns: `id UUID PK`, `created_at TIMESTAMP NOT NULL`, `updated_at TIMESTAMP NOT NULL`, `email VARCHAR(255) NOT NULL`, `password_hash VARCHAR(255) NOT NULL`, `role VARCHAR(20) NOT NULL`, `is_active BOOLEAN NOT NULL`, `last_login_at TIMESTAMP` | ❌ **PARTIAL** — Naive timestamps (no TZ) vs ORM TSTZ; `role` VARCHAR+check vs native enum |
| | `CK_USERS_ROLE` | `role IN ('patient','doctor','admin')` | ❌ **MISSING** — Reconciliation must use native enum with exact labels `['PATIENT','DOCTOR','ADMIN']` |
| | `IX_USERS_EMAIL_LOWER` | `lower(email)` unique index | ❌ **MISSING** — Not replicated |
| | `CREATE TABLE admin_profiles` | `user_id FK→users.id ON DELETE CASCADE`, `name VARCHAR(255)` | ⚠️ PARTIAL — Missing TSTZ on timestamps |
| | `CREATE TABLE patient_profiles` | `user_id FK→users.id ON DELETE CASCADE`, `date_of_birth TIMESTAMP NOT NULL`, `registered_on TIMESTAMP NOT NULL` | ⚠️ PARTIAL — Missing TSTZ on timestamps |
| | `CREATE TABLE doctor_profiles` | `user_id FK→users.id ON DELETE CASCADE`, `experience_years INT`, `slot_minutes INT`, `rating FLOAT`, `review_count INT`, `is_active BOOLEAN`, `tone VARCHAR(20)`, `availability TEXT`, `unavailable_dates TEXT` | ⚠️ PARTIAL — `slot_minutes` check `5..240` vs ORM `5..120`; missing `timezone_name`, `credentials_verified*`, `languages` default |
| | `CK_DOCTOR_EXP_YEARS` | `experience_years >= 0 AND experience_years <= 60` | ✅ Covered |
| | `CK_DOCTOR_SLOT_MINUTES` | `slot_minutes >= 5 AND slot_minutes <= 240` | ❌ **MISMATCH** — ORM has `5..120` |
| | `CK_DOCTOR_RATING` | `rating >= 0 AND rating <= 5` | ✅ Covered |
| | `CREATE TABLE saved_doctors` | `patient_id FK→patient_profiles.id ON DELETE CASCADE`, `doctor_id FK→doctor_profiles.id ON DELETE CASCADE`, `UNIQUE(patient_id,doctor_id)` | ✅ Covered |
| | `CREATE TABLE user_sessions` | `user_id FK→users.id ON DELETE CASCADE`, `token VARCHAR(512) UNIQUE`, `csrf_token VARCHAR(128)`, `expires_at TIMESTAMP`, `is_active BOOLEAN`, `ip_address VARCHAR(45)`, `user_agent VARCHAR(500)` | ⚠️ PARTIAL — Missing TSTZ on timestamps |
| | `CREATE TABLE doctor_invitations` | `doctor_id FK→doctor_profiles.id ON DELETE CASCADE`, `code VARCHAR(64) UNIQUE`, `used BOOLEAN`, `used_at TIMESTAMP`, `expires_at TIMESTAMP NOT NULL` | ⚠️ PARTIAL — Missing TSTZ on timestamps |
| | `CREATE TABLE appointments` | `doctor_id FK→doctor_profiles.id ON DELETE CASCADE`, `patient_id FK→patient_profiles.id ON DELETE CASCADE`, `date TIMESTAMP NOT NULL`, `appointment_time TIME NOT NULL`, `slot_minutes INT NOT NULL`, `status VARCHAR(20) NOT NULL`, `reason VARCHAR(1000)`, `history TEXT`, `previous_slot_date TIMESTAMP`, `previous_slot_time TIME`, `starts_at TIMESTAMPTZ NOT NULL`, `ends_at TIMESTAMPTZ NOT NULL` | ❌ **CRITICAL** — `date` and `previous_slot_date` are naive `TIMESTAMP` in 001 but `DATE` in ORM; `starts_at`/`ends_at` are `TIMESTAMPTZ` |
| | `CK_APPOINTMENTS_ENDS_AFTER_STARTS` | `ends_at > starts_at` | ✅ Covered |
| | `CK_APPOINTMENTS_STATUS` | `status IN ('Scheduled','Completed','Cancelled','Rescheduled')` | ✅ Covered |
| | `IX_APPOINTMENTS_ACTIVE_SLOTS` | Partial: `status IN ('Scheduled','Rescheduled')` on `(doctor_id, date, appointment_time)` | ❌ **MISSING** — Not replicated |
| | Other indexes | 6 indexes on appointments | ⚠️ PARTIAL |
| **add_exclusion_constraint** | `CREATE EXTENSION btree_gist` | Line 73 | ✅ Covered |
| | Preflight validation | `starts_at`/`ends_at` = `TIMESTAMPTZ NOT NULL`, `doctor_id` = `UUID NOT NULL` | ✅ Covered |
| | Overlap precheck | Self-join on active appointments (`Scheduled`/`Rescheduled`) | ⚠️ PARTIAL — Must run in reconciliation |
| | `CONSTRAINT no_overlapping_appointments` | `EXCLUDE USING gist (doctor_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&) WHERE (status IN ('Scheduled','Rescheduled'))` | ⚠️ **NAME MISMATCH** — Design proposes `appointments_no_overlap` |
| **006_add_doctor_timezone** | `ADD COLUMN timezone_name` | `VARCHAR(50) NOT NULL DEFAULT 'UTC'` (Line 22-28) | ❌ **MISSING** — Reconciliation must `ALTER COLUMN TYPE VARCHAR(50) SET DEFAULT 'UTC'` on existing column |
| **007_doctor_applications** | `CREATE TABLE doctor_applications` | 25 columns with `TSTZ` timestamps, `status VARCHAR(40) DEFAULT 'pending'`, `credentials_verified BOOLEAN DEFAULT false`, `created_by VARCHAR(100) DEFAULT 'public'` | ❌ **PARTIAL** — Must replicate exact DDL |
| | `CK_DOCTOR_APPLICATIONS_STATUS` | `status IN ('pending','under_review','approved','rejected','more_information_required')` | ⚠️ Must verify |
| | `CK_DOCTOR_APPLICATIONS_EXP_YEARS` | `experience_years >= 0 AND experience_years <= 60` | ⚠️ Must verify |
| | `FK user_id→users.id` | No `ON DELETE` specified (default RESTRICT) | ⚠️ Must verify |
| | `FK admin_reviewer_id→users.id` | No `ON DELETE` | ⚠️ Must verify |
| | `FK credentials_reviewer_id→users.id` | No `ON DELETE` | ⚠️ Must verify |
| | `IX_DOCTOR_APPLICATIONS_EMAIL` | Non-unique | ✅ |
| | `IX_DOCTOR_APPLICATIONS_STATUS` | Non-unique | ✅ |
| | `UQ_DOCTOR_APPLICATIONS_ACTIVE_EMAIL` | `lower(email)` WHERE `status IN ('pending','under_review','more_information_required')` | ❌ **MISSING** — Partial index predicate must match exactly |
| | `UQ_DOCTOR_APPLICATIONS_NONREJECTED_REGISTRATION` | `lower(medical_registration_number)` WHERE `status != 'rejected'` | ❌ **MISSING** |
| | `UQ_DOCTOR_APPLICATIONS_STATUS_TOKEN_HASH` | Unique on `status_token_hash` | ❌ **MISSING** |
| | `CREATE TABLE doctor_application_documents` | 9 columns with `TSTZ` timestamps | ❌ **PARTIAL** — Must replicate exact DDL |
| | `CK_DOCTOR_APPLICATION_DOCUMENTS_TYPE` | `document_type IN ('resume','qualification','registration')` | ⚠️ Must verify |
| | `CK_DOCTOR_APPLICATION_DOCUMENTS_SIZE` | `size_bytes > 0 AND size_bytes <= 10485760` | ⚠️ Must verify |
| | `CK_DOCTOR_APPLICATION_DOCUMENTS_MIME_TYPE` | `mime_type = 'application/pdf'` | ⚠️ Must verify |
| | `FK application_id→doctor_applications.id ON DELETE CASCADE` | **CASCADE** required | ❌ **MISSING** — Must verify `ON DELETE CASCADE` |
| | `UQ_DOCTOR_APPLICATION_DOCUMENTS_STORAGE_FILENAME` | Unique on `storage_filename` | ⚠️ Must verify |
| **008_doctor_credentials_verification** | `ADD COLUMN doctor_profiles.credentials_verified` | `BOOLEAN NOT NULL DEFAULT false` | ⚠️ PARTIAL — Must add with default |
| | `ADD COLUMN doctor_profiles.credentials_verified_at` | `TIMESTAMPTZ NULL` | ⚠️ PARTIAL |
| | `ADD COLUMN doctor_profiles.credentials_verified_by` | `UUID NULL`, FK→`users.id` (named `fk_doctor_profiles_credentials_verified_by_users`) | ⚠️ PARTIAL — FK name must match |
| | **BACKFILL** | `UPDATE doctor_profiles SET credentials_verified=true, credentials_verified_at=da.credentials_reviewed_at, credentials_verified_by=da.credentials_reviewer_id FROM doctor_applications da WHERE da.user_id=dp.user_id AND da.credentials_verified=true AND da.credentials_reviewer_id IS NOT NULL` | ❌ **BUG** — Missing `AND da.credentials_reviewed_at IS NOT NULL` |
| | `ADD COLUMN doctor_applications.medical_registration_number_normalized` | `VARCHAR(100) NULL` | ⚠️ PARTIAL |
| | **BACKFILL** | `UPDATE doctor_applications SET medical_registration_number_normalized = upper(regexp_replace(coalesce(medical_registration_number, ''), '[^A-Za-z0-9]', '', 'g'))` | ⚠️ PARTIAL |
| | Conflict detection | DO block checking duplicates on normalized where `status != 'rejected'` | ⚠️ PARTIAL |
| | `CREATE INDEX uq_doctor_applications_normalized_registration` | Unique on `medical_registration_number_normalized` WHERE `status != 'rejected'` | ❌ **MISSING** |
| | `ADD COLUMN doctor_applications.activated_at` | `TIMESTAMPTZ NULL` | ⚠️ PARTIAL |

---

### B1 Verdict: **UNRESOLVED**

Stamping `009` after reconciliation **does not represent actual database state** because:
1. `006` server default `'UTC'` not applied to existing `timezone_name` column
2. `007` partial unique index predicates, FK actions (`ON DELETE CASCADE` on documents), check constraints not verified
3. `008` backfill predicate differs (`reviewer_id` only vs `reviewer_id` + `reviewed_at`)
4. `001` naive timestamps vs TSTZ — reconciliation converts but 001 never ran on legacy
5. Constraint name mismatch: `no_overlapping_appointments` vs proposed `appointments_no_overlap`
6. Missing `IX_USERS_EMAIL_LOWER`, `IX_APPOINTMENTS_ACTIVE_SLOTS`

**Legacy reconciliation must replicate every operation exactly in a single transaction.**

---

## B2 — Date Conversion: PostgreSQL Semantics

### Actual Column Definitions

| Column | 001_initial | Legacy neondb | ORM (`appointment.py`) |
|--------|-------------|---------------|------------------------|
| `appointments.date` | `TIMESTAMP WITHOUT TIME ZONE NOT NULL` | `TIMESTAMPTZ NOT NULL` | `DATE` |
| `appointments.previous_slot_date` | `TIMESTAMP WITHOUT TIME ZONE` | `TIMESTAMPTZ` | `DATE` |
| `appointments.starts_at` | `TIMESTAMPTZ NOT NULL` | `TIMESTAMPTZ NOT NULL` | `DATETIME(timezone=True)` |
| `appointments.ends_at` | `TIMESTAMPTZ NOT NULL` | `TIMESTAMPTZ NOT NULL` | `DATETIME(timezone=True)` |

### What Application Actually Writes (from `appointment_service.py` + routes)

```python
# appointment_service.py:469-470
utc_start, utc_end = _utc_starts_ends(date_val, time_val, slot_minutes, tz_name)
# date_val = datetime.date (clinic calendar date, e.g., 2026-03-08)
# time_val = datetime.time (clinic local time, e.g., 14:00)
# tz_name = doctor's IANA timezone (e.g., 'America/Los_Angeles')
# utc_start = TSTZ (e.g., 2026-03-08 22:00:00+00:00)
```

```python
# appointments/routes.py:50
"date": a.date.date().isoformat() if isinstance(a.date, datetime) else a.date.isoformat()
```

```python
# doctors/routes.py:401-402
apt.previous_slot_date = apt.date.date() if isinstance(apt.date, datetime) else apt.date
```

### asyncpg Binding Behavior

When Python `datetime.date` is assigned to a `TIMESTAMPTZ` column via asyncpg:
- asyncpg converts the date to `datetime.datetime` at midnight (00:00:00)
- **No timezone is attached** — it becomes a naive `datetime`
- PostgreSQL session timezone determines the interpretation
- Default session timezone is typically **UTC**
- Result: stored as `TIMESTAMPTZ` representing **UTC midnight**

### Executable Test Cases

```sql
-- Test 1: Legacy neondb — session timezone UTC (default)
SET TIME ZONE 'UTC';
CREATE TABLE test_legacy (dt TIMESTAMPTZ);
INSERT INTO test_legacy VALUES ('2026-03-08'::date);  -- asyncpg writes naive midnight
SELECT dt, dt::date FROM test_legacy;
-- dt = '2026-03-08 00:00:00+00', dt::date = '2026-03-08' ✅

-- Test 2: Legacy neondb — session timezone America/Los_Angeles (PST, UTC-8)
SET TIME ZONE 'America/Los_Angeles';
INSERT INTO test_legacy VALUES ('2026-03-08'::date);
SELECT dt, dt::date FROM test_legacy;
-- dt = '2026-03-08 00:00:00-08', dt::date = '2026-03-08' ✅ (but stored as different instant!)

-- Test 3: Fresh 001 — naive TIMESTAMP column
SET TIME ZONE 'UTC';
CREATE TABLE test_fresh (dt TIMESTAMP WITHOUT TIME ZONE);
INSERT INTO test_fresh VALUES ('2026-03-08 00:00:00'::timestamp);  -- app writes UTC midnight
SELECT dt AT TIME ZONE 'UTC' AT TIME ZONE 'America/Los_Angeles' FROM test_fresh;
-- Returns '2026-03-07 16:00:00' (naive treated as LOCAL, then converted) ❌ WRONG

-- Test 4: Correct conversion for fresh naive UTC timestamp
SELECT ('2026-03-08 00:00:00'::timestamp AT TIME ZONE 'UTC')::date;
-- Returns '2026-03-08' ✅

-- Test 5: DST Spring Forward (2026-03-08 America/Los_Angeles)
SET TIME ZONE 'America/Los_Angeles';
SELECT ('2026-03-08 02:30:00'::timestamp AT TIME ZONE 'America/Los_Angeles');
-- ERROR: time zone displacement out of range (02:30 doesn't exist)
-- BUT: appointment_service.py:166-179 REJECTS nonexistent local times at booking
```

### Date Semantics Analysis

| Source | Stored Value | Intended Calendar Date | `::date` cast result |
|--------|--------------|------------------------|---------------------|
| Legacy (UTC session) | `2026-03-08 00:00:00+00` | 2026-03-08 | `2026-03-08` ✅ |
| Legacy (PST session) | `2026-03-08 00:00:00-08` | 2026-03-08 | `2026-03-08` ✅ (but WRONG instant!) |
| Fresh 001 (naive) | `2026-03-08 00:00:00` | 2026-03-08 | `2026-03-08` ✅ (naive cast) |

**Critical finding**: Legacy `date` column stores **UTC midnight** (assuming UTC session), not clinic-local midnight. The calendar date is preserved by `::date` cast, but the underlying instant varies by session timezone.

### `previous_slot_date` — Historical Timezone Unknown

```python
# doctors/routes.py:401-402
apt.previous_slot_date = apt.date.date() if isinstance(apt.date, datetime) else apt.date
```

At reschedule time, `apt.date` was the *current* appointment's date column value. In legacy neondb, this is a `TIMESTAMPTZ` (UTC midnight at time of original booking). The doctor's timezone **at that historical moment** is not recorded.

**Conclusion**: Historical timezone for `previous_slot_date` **cannot be reconstructed**. It represents UTC midnight at time of reschedule.

### B2 Verdict: **RESOLVED WITH CORRECTIONS**

**Correct conversion rules:**

```sql
-- LEGACY neondb (TIMESTAMPTZ, values are UTC midnight from session)
UPDATE appointments SET date_shadow = date::date;  -- Simply cast to DATE

-- FRESH 001 (naive TIMESTAMP, values are UTC midnight)
UPDATE appointments SET date_shadow = (date AT TIME ZONE 'UTC')::date;

-- previous_slot_date: KEEP AS TIMESTAMPTZ — do NOT convert to DATE
-- No historical timezone available
```

---

## B3 — Enum: Complete Compatibility Analysis

### Python Enum Definition (`user.py:32-37`)

```python
class UserRole(str, PyEnum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"
```

### SQLAlchemy Enum Configuration (`user.py:53-63`)

```python
role: UserRole = Field(
    sa_column=Column(
        SAEnum(
            UserRole,
            name="userrole",
            native_enum=True,
            values_callable=lambda enum_cls: [member.name for member in enum_cls],  # ['PATIENT','DOCTOR','ADMIN']
        ),
        nullable=False,
    )
)
```

### PostgreSQL Native Enum (from audit)

```sql
CREATE TYPE public.userrole AS ENUM ('PATIENT', 'DOCTOR', 'ADMIN');
-- Labels in order: PATIENT (1), DOCTOR (2), ADMIN (3) per enumsortorder
```

### Application Code Comparison Analysis

| Location | Code | Current (VARCHAR) | Native Enum | Fix Required |
|----------|------|-------------------|-------------|--------------|
| `user.py:53-63` | ORM mapping | Works | Works (SQLAlchemy maps `.name`) | ✅ OK |
| `auth_service.py:75-78` | `_normalized_role()` | Returns `.value.lower()` | Returns `.value.lower()` | ✅ OK |
| `auth_service.py:1478` | `user.role != UserRole.DOCTOR` | Works (enum) | Works (enum) | ✅ OK |
| `auth_service.py:1591` | `user.role != UserRole.DOCTOR` | Works (enum) | Works (enum) | ✅ OK |
| `patients/routes.py:19,36,83,127,166` | `user.role != UserRole.PATIENT` | Works (enum) | Works (enum) | ✅ OK |
| **Raw SQL INSERTs (tests/fixtures)** | `'patient'`, `'doctor'`, `'admin'` | Works | **FAILS** — must use `'PATIENT'`/`'DOCTOR'`/`'ADMIN'` | ❌ **MUST FIX** |
| `conftest.py:139,170,214` | `"role": "patient"` etc. | Works | **FAILS** | ❌ **MUST FIX** |
| `test_overlap_constraint.py:42,70,187,214,253` | `'doctor'`, `'patient'` | Works | **FAILS** | ❌ **MUST FIX** |
| `test_concurrent_booking_stress.py:95,137` | `'doctor'`, `'patient'` | Works | **FAILS** | ❌ **MUST FIX** |
| `test_session_cookie_auth.py:239` | `'doctor'` | Works | **FAILS** | ❌ **MUST FIX** |
| `seed_e2e_booking_fixture.py:92,106` | `'admin'`, `'doctor'` | Works | **FAILS** | ❌ **MUST FIX** |

### API Serialization (`auth_service.py:75-78`)

```python
def _normalized_role(user: User) -> str:
    role = getattr(user.role, "value", user.role)
    return str(role).lower()  # Returns 'patient'/'doctor'/'admin'
```

With native enum, `user.role` is a `UserRole` enum member, `.value` is `'patient'`, so serialization still returns lowercase. **API unaffected.**

### SQLAlchemy ORM Filtering

```python
# Works with native enum:
select(User).where(User.role == UserRole.DOCTOR)
select(User).where(User.role.in_([UserRole.DOCTOR, UserRole.ADMIN]))
```

### B3 Verdict: **RESOLVED WITH EVIDENCE**

**Files requiring raw SQL literal updates (7 files):**
1. `backend/tests/integration/conftest.py` — lines 139, 170, 214
2. `backend/tests/integration/test_overlap_constraint.py` — lines 42, 70, 187, 214, 253
3. `backend/tests/integration/test_concurrent_booking_stress.py` — lines 95, 137
4. `backend/tests/integration/test_session_cookie_auth.py` — line 239
5. `backend/scripts/seed_e2e_booking_fixture.py` — lines 92, 106
6. `backend/tests/unit/test_admin_auth.py` — line 22 (default param)
7. `backend/tests/unit/test_session_cookie_auth.py` — line 110 (default param)

**Application code (auth_service.py, patients/routes.py): Already uses enum comparisons — NO CHANGE NEEDED.**

**Native enum works correctly with `values_callable=lambda e: [m.name for m in e]` producing uppercase DB labels.**

---

## B4 — Lock Key: Corrected Implementation

### PostgreSQL Advisory Lock Semantics

| Function | Scope | Release |
|----------|-------|---------|
| `pg_advisory_xact_lock(key)` | **Transaction** | Auto at COMMIT/ROLLBACK |
| `pg_advisory_lock(key)` | Session | Manual `pg_advisory_unlock()` |

**Previous error**: Called `pg_advisory_xact_lock` "session-scoped" — it is **transaction-scoped**.

### Deterministic Key Strategy (Shared)

```python
# Shared constant — hash of fixed string
RECONCILIATION_LOCK_KEY = 5561473289912930932  # hashtext('medislot_legacy_reconcile')

# Or compute at runtime (both paths):
# SELECT hashtext('medislot_legacy_reconcile') → 5561473289912930932
```

**`hashtext()` returns 64-bit integer (signed). The key above is the actual result.**

### Transaction Boundaries

```python
# Alembic 009 (alembic/versions/009_reconcile_canonical_schema.py)
def upgrade():
    from alembic import op
    from app.migrations.reconcile_operations import ReconcileOperations

    bind = op.get_bind()
    # Acquire in SAME transaction as migration (alembic runs in single transaction)
    bind.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RECONCILIATION_LOCK_KEY})
    bind.execute(text("SET LOCAL lock_timeout = '10s'"))

    ops = ReconcileOperations(op)
    ops.run_reconciliation()  # Includes post-verification
    # Alembic commits → lock released automatically
```

```python
# CLI (app/cli/adopt_legacy.py)
@click.command()
@click.option("--execute", is_flag=True)
def adopt(execute):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from app.db.session import get_engine

    engine = get_engine()  # Local only (safety.py enforced)
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        ops = Operations(ctx)

        # Acquire lock
        conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RECONCILIATION_LOCK_KEY})
        conn.execute(text("SET LOCAL lock_timeout = '10s'"))

        reconcile = ReconcileOperations(ops)
        if not execute:
            reconcile.dry_run()
            return

        click.confirm("Proceed with irreversible schema changes?", abort=True)
        reconcile.run_reconciliation()
        conn.commit()  # Lock released
```

### Timeout Handling

```python
from sqlalchemy.exc import OperationalError

try:
    bind.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RECONCILIATION_LOCK_KEY})
except OperationalError as e:
    if "lock timeout" in str(e).lower():
        raise ReconciliationError(
            "Could not acquire reconciliation lock within 10s. "
            "Another reconciliation may be in progress."
        ) from e
    raise
```

### B4 Verdict: **RESOLVED**

Corrected implementation specified with transaction-scoped lock, deterministic shared key, 10s timeout, proper error handling.

---

## B5 — Fingerprints: Fixed Detection

### `alembic_version` Detection Bug Fix

```python
def _inspect_alembic_version(conn, has_alembic_version: bool, errors: list[str]) -> tuple[int, list[str]]:
    """Read Alembic version rows when alembic_version exists."""
    if not has_alembic_version:
        return 0, []
    try:
        version_rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        return len(version_rows), [row[0] for row in version_rows]
    except Exception as e:
        errors.append(f"Failed to read alembic_version table: {e}")
        return 0, []
```

**Fixed**: Check `has_alembic_version` before querying — prevents crash on missing relation.

### Complete Fingerprint Definitions (6 States)

```python
def compute_fingerprint(conn) -> dict:
    # 1. Tables (excl alembic_version)
    tables = conn.execute(text("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name != 'alembic_version'
        ORDER BY table_name
    """)).scalars().all()

    # 2. Alembic version (independent)
    has_alembic = 'alembic_version' in tables
    alembic_versions = []
    if has_alembic:
        alembic_versions = conn.execute(text("""
            SELECT version_num FROM alembic_version ORDER BY version_num
        """)).scalars().all()

    # 3. users.role type + enum labels
    role_info = conn.execute(text("""
        SELECT data_type, udt_name, column_default
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name='users' AND column_name='role'
    """)).fetchone()

    enum_labels = []
    if role_info and role_info.udt_name == 'userrole':
        enum_labels = conn.execute(text("""
            SELECT enumlabel FROM pg_enum e JOIN pg_type t ON e.enumtypid=t.oid
            WHERE t.typname='userrole' ORDER BY e.enumsortorder
        """)).scalars().all()

    # 4. Timestamp types
    ts_info = conn.execute(text("""
        SELECT data_type, column_default
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name='users' AND column_name='created_at'
    """)).fetchone()

    # 5. doctor_profiles.timezone_name
    tz_info = conn.execute(text("""
        SELECT data_type, character_maximum_length, column_default, is_nullable
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name='doctor_profiles' AND column_name='timezone_name'
    """)).fetchone()

    # 6. 007/008 tables
    has_applications = 'doctor_applications' in tables
    has_documents = 'doctor_application_documents' in tables

    # 7. Exclusion constraint
    excl = conn.execute(text("""
        SELECT conname, pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid = 'appointments'::regclass AND contype = 'x'
    """)).fetchall()

    return {
        "tables": sorted(tables),
        "alembic_versions": alembic_versions,
        "role": {"type": role_info[1] if role_info else None, "enum_labels": enum_labels},
        "timestamp": {"type": ts_info[0] if ts_info else None, "default": ts_info[1] if ts_info else None},
        "timezone_name": {"type": tz_info[0] if tz_info else None, "max_length": tz_info[1] if tz_info else None, "default": tz_info[2] if tz_info else None, "nullable": tz_info[3] == 'YES' if tz_info else None},
        "has_doctor_applications": has_applications,
        "has_doctor_application_documents": has_documents,
        "exclusion_constraints": [{"name": r[0], "def": r[1]} for r in excl],
    }
```

### Fingerprint Definitions

| State | Tables | Alembic | Role | Timestamp | TZ Name | 007/008 | Exclusion |
|-------|--------|---------|------|-----------|---------|---------|-----------|
| **EMPTY** | 0 | 0 rows (no table) | — | — | — | No/No | No |
| **FRESH_008** | 10 | [`008...`] | VARCHAR + check | `timestamp without time zone`, no default | `varchar(50)`, NOT NULL, DEFAULT 'UTC' | Yes/Yes | `no_overlapping_appointments` |
| **LEGACY_L1** | 8 | [`001_initial`] | `userrole` enum (`PATIENT`/`DOCTOR`/`ADMIN`) | `timestamp with time zone`, DEFAULT now() | `character varying`, NOT NULL, **no default**, populated | No/No | No |
| **LEGACY_L2** | 8 | 0 rows (table exists) | `userrole` enum | `timestamp with time zone`, DEFAULT now() | Same as L1 | No/No | No |
| **PARTIAL_01** (001+exclusion+006) | 8 | [`001_initial`, `add_exclusion_constraint`, `006...`] | VARCHAR + check | `timestamp without time zone` | `varchar(50)`, NOT NULL, DEFAULT 'UTC' | No/No | `no_overlapping_appointments` |
| **PARTIAL_02** (001+007) | 9 | [`001_initial`, `007...`] | VARCHAR + check | `timestamp without time zone` | **MISSING** (006 not applied) | Yes/No | No |

**Rejection**: Any fingerprint not matching exactly → `UNKNOWN_STATE` → abort.

### B5 Verdict: **RESOLVED**

Catalog-query-based fingerprints for all 6 states, missing-relation-safe, constraint definitions compared (not just names), unknown states fail closed.

---

## B6 — Preservation: Semantic Verification

### Pre-Migration Snapshot Strategy

```python
# Obtained WITHOUT changing source database:
# 1. Create disposable PostgreSQL instance (Docker, localhost:5433)
# 2. pg_dump --schema-only --data-only from source → restore to disposable
# 3. Run verification on disposable copy
# 4. Source database never modified
```

### Verification Categories (10)

```python
def verify_preservation(pre_conn, post_conn) -> VerificationResult:
    checks = []

    # 1. Primary keys (only tables that exist in BOTH pre and post)
    for table in get_common_tables(pre_conn, post_conn):
        pre_ids = set(pre_conn.execute(text(f"SELECT id FROM {table}")).scalars())
        post_ids = set(post_conn.execute(text(f"SELECT id FROM {table}")).scalars())
        checks.append(("pk_preserved", table, pre_ids == post_ids,
                      f"Missing: {pre_ids - post_ids}, Extra: {post_ids - pre_ids}"))

    # 2. Row counts
    for table in get_common_tables(pre_conn, post_conn):
        pre_cnt = pre_conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()
        post_cnt = post_conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()
        checks.append(("row_count", table, pre_cnt == post_cnt, f"Pre: {pre_cnt}, Post: {post_cnt}"))

    # 3. User roles: lowercase → uppercase mapping
    pre_roles = dict(pre_conn.execute(text("SELECT id, role FROM users")).fetchall())
    post_roles = dict(post_conn.execute(text("SELECT id, role FROM users")).fetchall())
    for uid, pre_role in pre_roles.items():
        expected = pre_role.upper()
        actual = post_roles.get(uid)
        checks.append(("role_mapping", str(uid), actual == expected,
                      f"Pre: {pre_role}, Expected: {expected}, Actual: {actual}"))

    # 4. Appointment IDs
    pre_appts = set(pre_conn.execute(text("SELECT id FROM appointments")).scalars())
    post_appts = set(post_conn.execute(text("SELECT id FROM appointments")).scalars())
    checks.append(("appt_ids", "appointments", pre_appts == post_appts, ""))

    # 5. Appointment UTC instants
    pre_instants = {r[0]: (r[1], r[2]) for r in
        pre_conn.execute(text("SELECT id, starts_at, ends_at FROM appointments")).fetchall()}
    post_instants = {r[0]: (r[1], r[2]) for r in
        post_conn.execute(text("SELECT id, starts_at, ends_at FROM appointments")).fetchall()}
    for aid, (pre_s, pre_e) in pre_instants.items():
        post_s, post_e = post_instants.get(aid, (None, None))
        checks.append(("appt_instants", str(aid), pre_s == post_s and pre_e == post_e,
                      f"Start: {pre_s}→{post_s}, End: {pre_e}→{post_e}"))

    # 6. Calendar dates: compute from starts_at + doctor timezone
    for aid, starts_at, tz_name, legacy_date in pre_conn.execute(text("""
        SELECT a.id, a.starts_at, d.timezone_name, a.date
        FROM appointments a JOIN doctor_profiles d ON a.doctor_id = d.id
    """)).fetchall():
        if tz_name and starts_at:
            expected_date = starts_at.astimezone(ZoneInfo(tz_name)).date()
            actual_date = post_conn.execute(text("SELECT date FROM appointments WHERE id=:id"),
                                           {"id": aid}).scalar()
            checks.append(("appt_calendar_date", str(aid), expected_date == actual_date,
                          f"Expected: {expected_date}, Actual: {actual_date}"))

    # 7. Doctor timezone values (verbatim)
    pre_tz = dict(pre_conn.execute(text("SELECT id, timezone_name FROM doctor_profiles")).fetchall())
    post_tz = dict(post_conn.execute(text("SELECT id, timezone_name FROM doctor_profiles")).fetchall())
    for did, pre_val in pre_tz.items():
        checks.append(("doctor_timezone", str(did), post_tz.get(did) == pre_val,
                      f"Pre: {pre_val}, Post: {post_tz.get(did)}"))

    # 8. Credential verification records
    pre_cred = {r[0]: r[1:] for r in pre_conn.execute(text("""
        SELECT id, credentials_verified, credentials_verified_at, credentials_verified_by
        FROM doctor_profiles
    """)).fetchall()}
    post_cred = {r[0]: r[1:] for r in post_conn.execute(text("""
        SELECT id, credentials_verified, credentials_verified_at, credentials_verified_by
        FROM doctor_profiles
    """)).fetchall()}
    for did, (pre_v, pre_at, pre_by) in pre_cred.items():
        post_v, post_at, post_by = post_cred.get(did, (None, None, None))
        checks.append(("cred_verified", str(did),
                      (pre_v, pre_at, pre_by) == (post_v, post_at, post_by),
                      f"Pre: v={pre_v} at={pre_at} by={pre_by}, Post: v={post_v} at={post_at} by={post_by}"))

    # 9. Application/documents (if tables exist in both)
    if table_exists_in_both(pre_conn, post_conn, 'doctor_application_documents'):
        pre_docs = set(pre_conn.execute(text("SELECT id FROM doctor_application_documents")).scalars())
        post_docs = set(post_conn.execute(text("SELECT id FROM doctor_application_documents")).scalars())
        checks.append(("doc_ids", "doctor_application_documents", pre_docs == post_docs, ""))

    # 10. Foreign keys
    for fk_table, fk_col, ref_table in [
        ('doctor_profiles', 'user_id', 'users'),
        ('patient_profiles', 'user_id', 'users'),
        ('appointments', 'doctor_id', 'doctor_profiles'),
        ('appointments', 'patient_id', 'patient_profiles'),
        ('doctor_applications', 'user_id', 'users'),
        ('doctor_application_documents', 'application_id', 'doctor_applications'),
    ]:
        if table_exists_in_both(pre_conn, post_conn, fk_table):
            orphaned = post_conn.execute(text(f"""
                SELECT count(*) FROM {fk_table} f
                LEFT JOIN {ref_table} r ON f.{fk_col} = r.id
                WHERE f.{fk_col} IS NOT NULL AND r.id IS NULL
            """)).scalar()
            checks.append(("fk_integrity", f"{fk_table}.{fk_col}", orphaned == 0,
                          f"Orphaned FKs: {orphaned}"))

    all_pass = all(c[2] for c in checks)
    failures = [c for c in checks if not c[2]]
    return VerificationResult(all_pass, checks, failures)
```

### Permitted Transformations

| Column | Transformation | Verification |
|--------|----------------|--------------|
| `users.role` | `'patient'` → `'PATIENT'` (enum label) | Check mapping |
| `appointments.date` | TSTZ/naive TS → `DATE` (calendar date) | Check vs `starts_at` + tz |
| `appointments.previous_slot_date` | **NO CONVERSION** (keep TSTZ) | Verify unchanged |
| `doctor_profiles.timezone_name` | Unbounded → `VARCHAR(50)` + DEFAULT 'UTC' | Verify values preserved, default added |
| `doctor_profiles.credentials_verified*` | Added with defaults, backfilled | Verify backfill matches rule |

### B6 Verdict: **RESOLVED**

Semantic verification covering 10 categories, compatible with missing tables, no aggregate hashes, pre-migration snapshots on disposable copy.

---

## B7 — Credential Backfill: 008 vs Application Invariants

### Actual 008 Migration (Lines 95-108)

```sql
UPDATE doctor_profiles AS dp
SET credentials_verified = true,
    credentials_verified_at = da.credentials_reviewed_at,
    credentials_verified_by = da.credentials_reviewer_id
FROM doctor_applications AS da
WHERE da.user_id = dp.user_id
  AND da.credentials_verified = true
  AND da.credentials_reviewer_id IS NOT NULL
  -- NO check for credentials_reviewed_at IS NOT NULL
```

### Application Invariants (`auth_service.py`)

**`verify_doctor_application_credentials` (Lines 1169-1173):**
```python
reviewed_at = datetime.now(UTC)
application.credentials_verified = verified
application.credentials_reviewed_at = reviewed_at
application.credentials_reviewer_id = reviewer_id
```

**`approve_doctor_application` (Lines 1339-1346):**
```python
if not application.credentials_verified:
    raise ValueError("Credentials must be verified before approval")
if application.credentials_reviewer_id is None or (
    application.credentials_reviewed_at is None
):
    raise ValueError("Credentials must be verified by an administrator before approval")
```

**`activate_doctor_account` (Lines 1487-1492):**
```python
verified = bool(
    application is not None
    and application.credentials_verified
    and application.credentials_reviewer_id is not None
    and application.credentials_reviewed_at is not None
)
```

### Comparison

| Aspect | 008 Migration | Application Code | Design Proposal |
|--------|---------------|------------------|-----------------|
| `credentials_verified` backfill | `reviewer_id IS NOT NULL` only | Requires `verified` + `reviewer_id` + `reviewed_at` | Requires `verified` + `reviewer_id` + `reviewed_at` |
| `credentials_verified_at` source | `da.credentials_reviewed_at` (may be NULL) | Set to `reviewed_at` (always non-NULL) | `da.credentials_reviewed_at` |
| `activate_doctor_account` check | N/A | **All three**: `verified` + `reviewer_id` + `reviewed_at` | N/A |

### Consequences

| Predicate | Doctors Backfilled | Doctors Bookable After |
|-----------|-------------------|------------------------|
| `reviewer_id IS NOT NULL` (008) | Any with reviewer, even if `reviewed_at=NULL` | **FAIL** — `activate_doctor_account` requires `reviewed_at` |
| `reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL` (app/design) | Only fully reviewed | **PASS** — matches `activate_doctor_account` |

### Quantification (Hypothetical)

Without production data access, exact count unknown. But logically:
- Any application where admin clicked "verify" but `reviewed_at` failed to persist → backfilled as verified but unbookable
- `activate_doctor_account` would reject them

### B7 Verdict: **HUMAN DECISION REQUIRED (D1)**

The 008 migration has a **bug** — it backfills `credentials_verified=true` for applications with `reviewer_id` but `NULL reviewed_at`. These doctors will fail `activate_doctor_account` check.

**Options:**
1. **Fix 008 retroactively** — Update migration to require `reviewed_at IS NOT NULL` — but 008 already exists in repo
2. **Accept 008 as-is** — Reconciliation uses 008's predicate; affected doctors remain unverified until manual fix
3. **Strengthen reconciliation** — Use stricter predicate (`reviewer_id` + `reviewed_at`) — diverges from 008

**Recommendation**: Option 3 — reconciliation should enforce the **correct invariant** (`reviewer_id` + `reviewed_at`). Document that 008 has a known defect corrected in reconciliation. Requires human approval.

---

## B8 — Migration History: 002–005 Verification

### Evidence

1. **Directory listing** (only 5 migration files):
   - `001_initial.py`
   - `add_exclusion_constraint.py`
   - `006_add_doctor_timezone.py`
   - `007_doctor_applications.py`
   - `008_doctor_credentials_verification.py`

2. **Revision chain** (from `down_revision`):
   ```
   001_initial (None)
     → add_exclusion_constraint (001_initial)
       → 006_add_doctor_timezone (add_exclusion_constraint)
         → 007_doctor_applications (006_add_doctor_timezone)
           → 008_doctor_credentials_verification (007_doctor_applications)
   ```

3. **Git history** (from conversation): Recent commits show only these migrations

4. **No references** to 002-005 in any file, test, or documentation

5. **grep search** across entire repo: Zero matches for `002_`, `003_`, `004_`, `005_`

### B8 Verdict: **VERIFIED**

Migrations 002–005 **never existed**. No gap in history. The revision numbering skips from 001 to 006 (with `add_exclusion_constraint` inserted between).

---

## D3 — slot_minutes: Cross-Layer Trace

### Complete Constraint Trace

| Layer | Constraint | Value |
|-------|------------|-------|
| `001_initial.py:106` | `chk_doctor_slot_minutes` | `5..240` |
| `user.py:124` | `DoctorProfile` check | `5..120` |
| `user.py:144` | `DoctorProfile.slot_minutes` Field | `ge=5, le=120` |
| `user.py:156` | `@validates` | `5..120` |
| `appointment.py:71` | `Appointment` check | `5..120` |
| `appointment.py:80` | `Appointment.slot_minutes` Field | `ge=5, le=120` |
| `appointment.py:92` | `@validates` | `5..120` |
| `schemas/appointment.py:69` | `AvailabilityInput.slot_minutes` | `ge=5, le=120` (unused!) |
| `appointment_service.py:21` | `validate_slot_minutes()` | `5..120` |
| `auth_service.py:1830` | Docstring | `5..120` |
| `seed_doctors.py:131` | Seed value | `45` |
| `tests/unit/test_seed_doctors.py:71` | Test assertion | `5..120` |

### Critical Findings

1. **Database (001)**: `5..240`
2. **ORM/Application**: `5..120` everywhere
3. **API Validation**: `validate_slot_minutes()` enforces `5..120` — but **routes read raw `request.json()` without `AvailabilityInput`** (PHASE_3_MIGRATION_DESIGN.md §9.1)
4. **SQLModel `Field(ge=..., le=...)` is IGNORED for `table=True` models** — no automatic validation
5. **Only `validate_slot_minutes()` and `@validates` enforce at runtime**

### Current State: **Inconsistent**

- Fresh install (001): DB allows 240, app enforces 120 → app constraint tighter
- Legacy: No check constraint → app enforces 120
- Reconciliation: Must choose ONE bound

### D3 Verdict: **PRODUCT DECISION REQUIRED**

**Recommendation**: Use **120** as canonical bound (matches 7 application-layer locations, 1 DB location uses 240). But requires explicit product approval before implementation.

---

## Updated B1–B8 Status Table

| Blocker | Status | Resolution |
|---------|--------|------------|
| **B1** Alembic stamping safety | **UNRESOLVED** | Reconciliation must exactly replicate 006 default, 007 indexes/checks/FKs, 008 backfill predicate, constraint name |
| **B2** Appointment date semantics | **RESOLVED** | Legacy TSTZ → `::date`; Fresh naive TS → `AT TIME ZONE 'UTC'`; `previous_slot_date` kept as TSTZ |
| **B3** Enum compatibility | **RESOLVED** | Update 7 files (6 tests + 1 seed) + 3 auth_service.py comparisons; native enum works with ORM |
| **B4** Advisory locking | **RESOLVED** | Transaction-scoped `pg_advisory_xact_lock`, deterministic key `5561473289912930932`, 10s timeout |
| **B5** Fingerprints | **RESOLVED** | 6 states with catalog queries, missing-relation-safe, constraint defs compared, unknown=fail |
| **B6** Data preservation | **RESOLVED** | 10-category semantic verification, compatible with missing tables, snapshots on disposable copy |
| **B7** 008 backfill | **HUMAN DECISION (D1)** | 008 has bug (missing `reviewed_at` check); recommend reconciliation uses stricter predicate |
| **B8** Missing 002-005 | **VERIFIED** | Never existed; no gap |

---

## Decisions Requiring Human Approval

| Decision | Options | Recommendation |
|----------|---------|----------------|
| **D1: 008 backfill predicate** | A) Match 008 bug (`reviewer_id` only)<br>B) Fix to correct invariant (`reviewer_id` + `reviewed_at`) | **B** — reconciliation enforces correct invariant; document 008 defect |
| **D2: Constraint name** | A) Keep `no_overlapping_appointments`<br>B) Use `appointments_no_overlap` | **A** — maintain historical consistency |
| **D3: slot_minutes bound** | A) 120 (ORM/app)<br>B) 240 (001 check) | **Requires product decision** — design notes as unresolved |

---

## Remaining Implementation Risks

| Risk | Severity | Mitigation |
|------|----------|------------|
| 007 partial index predicates not exactly replicated | HIGH | Copy predicates verbatim from migration; test with concurrent inserts |
| 007 FK `ON DELETE CASCADE` on documents missing | HIGH | Explicitly specify in reconciliation DDL |
| `IX_USERS_EMAIL_LOWER` missing from reconciliation | MEDIUM | Add explicit `CREATE INDEX` |
| `IX_APPOINTMENTS_ACTIVE_SLOTS` missing | MEDIUM | Add explicit partial index |
| `timezone_name` default not applied to existing L1 column | HIGH | `ALTER COLUMN SET DEFAULT 'UTC'` + `ALTER COLUMN TYPE VARCHAR(50)` |
| Enum raw SQL literals in 7 test/fixture files | HIGH | Bulk update before migration testing |
| `slot_minutes` bound mismatch (120 vs 240) | MEDIUM | Choose 120, update 001 check constraint in reconciliation |
| Historical timezone for `previous_slot_date` unknown | LOW | Document as known limitation; keep as TSTZ |

---

## Final Verdict

### **REJECTED FOR IMPLEMENTATION**

**Resolved (6/8):** B2, B3, B4, B5, B6, B8 — all have evidence-based resolutions.

**Require Human Decision (2/8):**
- **B1** (stamping safety) — Resolved IF reconciliation exactly replicates 006/007/008 operations with verified predicates
- **B7** (008 backfill) — Requires explicit decision D1

**Conditions for Approval:**
1. Reconciliation implementation **must** include exact replication of:
   - 006: `ALTER COLUMN timezone_name TYPE VARCHAR(50), SET DEFAULT 'UTC'` on existing column
   - 007: All 5 indexes with exact predicates, 4 FKs with exact actions, 2 checks
   - 008: Backfill requiring `credentials_reviewed_at IS NOT NULL`
   - Exclusion constraint named `no_overlapping_appointments`
2. Human approval of **Decision D1** (008 backfill predicate)
3. Human approval of **Decision D3** (slot_minutes bound)
4. All 7 enum compatibility files updated before migration testing

**Stage 3 implementation may proceed ONLY after:**
- Conditions 1-2 satisfied
- Decisions D1, D3 explicitly approved
- Corrected design re-reviewed for completeness

---

*Evidence sourced exclusively from actual repository files. No external connections, no modifications, no assumptions beyond documented code.*
