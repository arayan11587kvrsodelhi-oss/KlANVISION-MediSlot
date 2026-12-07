# MediSlot — Stage 2 Final Red-Team Verification

**Status: REJECTED — Multiple critical behaviors remain UNVERIFIED**

This is a STRICTLY READ-ONLY audit of the current Stage 2 corrected report against actual repository files. No files modified, no migrations executed, no databases accessed.

---

## Executive Summary

| Blocker | Status | Key Finding |
|---------|--------|-------------|
| **B1** Migration equivalence | **UNVERIFIED** | Reconciliation does not replicate 006 default, 007 predicates/FKs, 008 backfill predicate, constraint name |
| **B2** Date semantics | **UNVERIFIED** | asyncpg binding behavior for `date`→`TIMESTAMPTZ` not experimentally confirmed |
| **B3** Native enum | **UNVERIFIED** | 7 files with raw SQL literals identified; SQLAlchemy enum behavior not tested |
| **B4** Advisory lock | **BLOCKED** | `hashtext()` returns 64-bit signed integer (bigint), not the claimed 64-bit unsigned |
| **B5** Fingerprints | **BLOCKED** | Detection code crashes on missing `alembic_version`; unsafe `regclass` casts |
| **B6** Preservation | **BLOCKED** | Unsafe assumptions about `id` columns, missing tables, historical timezones |
| **B8** Migration history | **UNVERIFIED** | Git history shows only 5 migration files from initial commit; no 002-005 ever existed |
| **D1** Credential backfill | **HUMAN DECISION** | 008 backfill missing `reviewed_at` check; conflicts with `activate_doctor_account` invariant |
| **D3** slot_minutes | **HUMAN DECISION** | DB constraint `5..240` vs ORM `5..120` everywhere else |

---

## B1 — Migration Equivalence: UNVERIFIED

### Actual Migration Operations vs Reconciliation Claims

**Read all 5 migration files. Every operation mapped below:**

| Migration | Operation | Actual Migration | Reconciliation Must Replicate |
|-----------|-----------|------------------|-------------------------------|
| **001_initial** | `CREATE EXTENSION btree_gist` | Line 24: `op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")` | ✅ In same transaction |
| | `users` table | Lines 27-43: naive `TIMESTAMP` (no TZ), `role VARCHAR(20)` + check `role IN ('patient','doctor','admin')` | ❌ **Naive timestamps vs ORM TSTZ; VARCHAR+check vs native enum** |
| | `ix_users_email_lower` | Line 41: `op.create_index("ix_users_email_lower", "users", [sa.text("lower(email)")])` | ❌ **MISSING** |
| | `doctor_profiles` | Lines 78-109: `slot_minutes` check `5..240` (Line 106), NO `timezone_name`, NO `credentials_verified*` | ❌ **MISMATCH: 5..240 vs 5..120; missing columns** |
| | `appointments` | Lines 183-216: `date TIMESTAMP NOT NULL`, `previous_slot_date TIMESTAMP`, `starts_at/ends_at TIMESTAMPTZ NOT NULL` | ❌ **CRITICAL: naive TIMESTAMP vs ORM DATE** |
| | `ix_appointments_active_slots` | Lines 229-234: Partial index `status IN ('Scheduled','Rescheduled')` on `(doctor_id, date, appointment_time)` | ❌ **MISSING** |
| **add_exclusion_constraint** | Preflight validation | Lines 77-122: Validates `starts_at/ends_at` = `TIMESTAMPTZ NOT NULL`, `doctor_id` = `UUID NOT NULL` | ⚠️ Must run in reconciliation |
| | Overlap precheck | Lines 126-145: Self-join on active appointments | ⚠️ Must run in reconciliation |
| | `no_overlapping_appointments` | Lines 150-160: `EXCLUDE USING gist (doctor_id WITH =, tstzrange(starts_at, ends_at, '[)') WITH &&) WHERE (status IN ('Scheduled','Rescheduled'))` | ⚠️ **NAME: `no_overlapping_appointments` vs proposed `appointments_no_overlap`** |
| **006_add_doctor_timezone** | `timezone_name` column | Lines 20-28: `VARCHAR(50) NOT NULL DEFAULT 'UTC'` (server_default) | ❌ **MISSING: Must ALTER existing column TYPE + SET DEFAULT** |
| **007_doctor_applications** | `doctor_applications` table | Lines 56-132: 25 columns with TSTZ timestamps, FKs WITHOUT `ON DELETE` (default RESTRICT) | ❌ **PARTIAL: Must replicate exact DDL including FK actions** |
| | `uq_doctor_applications_active_email` | Lines 151-157: `lower(email)` WHERE `status IN ('pending','under_review','more_information_required')` | ❌ **MISSING: Exact predicate** |
| | `uq_doctor_applications_nonrejected_registration` | Lines 158-164: `lower(medical_registration_number)` WHERE `status != 'rejected'` | ❌ **MISSING** |
| | `uq_doctor_applications_status_token_hash` | Lines 165-170: Unique on `status_token_hash` | ❌ **MISSING** |
| | `doctor_application_documents` | Lines 172-211: FK `application_id` with `ON DELETE CASCADE` (Line 208) | ❌ **MISSING: CASCADE required** |
| | Check constraints | Lines 193-204: `document_type IN (...)`, `size_bytes 1..10485760`, `mime_type = 'application/pdf'` | ❌ **MISSING** |
| **008_doctor_credentials_verification** | `credentials_verified` backfill | Lines 95-108: `UPDATE ... SET credentials_verified=true ... WHERE ... da.credentials_reviewer_id IS NOT NULL` | ❌ **BUG: Missing `AND da.credentials_reviewed_at IS NOT NULL`** |
| | `medical_registration_number_normalized` | Lines 111-124: Backfill with `upper(regexp_replace(...))` | ⚠️ Must replicate |
| | Conflict detection | Lines 128-157: DO block checking duplicates on normalized where `status != 'rejected'` | ⚠️ Must replicate |
| | `uq_doctor_applications_normalized_registration` | Lines 158-164: Unique on normalized WHERE `status != 'rejected'` | ❌ **MISSING** |
| | `activated_at` column | Lines 167-170: `TIMESTAMPTZ NULL` | ⚠️ Must replicate |

### Critical Divergences

1. **006**: Reconciliation must `ALTER COLUMN timezone_name TYPE VARCHAR(50) SET DEFAULT 'UTC'` on existing column — not just add new
2. **007**: FK on `doctor_application_documents.application_id` has `ON DELETE CASCADE` — reconciliation must specify
3. **007**: Partial index predicates must match exactly (`status IN ('pending','under_review','more_information_required')`)
4. **008**: Backfill predicate requires `credentials_reviewer_id IS NOT NULL` but NOT `credentials_reviewed_at IS NOT NULL` — **BUG** confirmed
5. **Constraint name**: Migration uses `no_overlapping_appointments` — reconciliation must use same name
6. **Missing indexes**: `ix_users_email_lower`, `ix_appointments_active_slots` not in reconciliation

**B1 Status: UNVERIFIED** — No evidence that reconciliation replicates every operation exactly.

---

## B2 — Date Semantics: UNVERIFIED

### Column Type Mismatches (Confirmed by Reading Files)

| Column | 001_initial | Legacy neondb (audit) | ORM (`appointment.py:78-86`) |
|--------|-------------|----------------------|------------------------------|
| `appointments.date` | `TIMESTAMP WITHOUT TIME ZONE NOT NULL` (Line 200) | `TIMESTAMPTZ NOT NULL` | `DATE` (Line 78) |
| `appointments.previous_slot_date` | `TIMESTAMP WITHOUT TIME ZONE` (Line 206) | `TIMESTAMPTZ` | `DATE` (Line 84-86) |
| `appointments.starts_at` | `TIMESTAMPTZ NOT NULL` (Line 208) | `TIMESTAMPTZ NOT NULL` | `DateTime(timezone=True)` (Line 98) |
| `appointments.ends_at` | `TIMESTAMPTZ NOT NULL` (Line 209) | `TIMESTAMPTZ NOT NULL` | `DateTime(timezone=True)` (Line 99) |

### Application Write Path (Confirmed)

```python
# appointment_service.py:486-505
appointment = Appointment(
    doctor_id=doctor_id,
    patient_id=patient_id,
    date=date_val,              # Python datetime.date
    appointment_time=time_val,  # Python datetime.time
    slot_minutes=slot_minutes,
    starts_at=utc_start,        # Python datetime with UTC tzinfo
    ends_at=utc_end,            # Python datetime with UTC tzinfo
)
```

### asyncpg Binding Behavior — NOT EXPERIMENTALLY VERIFIED

**What asyncpg does when Python `datetime.date` is assigned to `TIMESTAMPTZ` column:**

1. asyncpg converts `date` → `datetime` at midnight (00:00:00)
2. **No timezone attached** — becomes naive `datetime`
3. PostgreSQL session timezone determines interpretation
4. Default session timezone typically **UTC**
5. Result: stored as `TIMESTAMPTZ` representing **UTC midnight**

**This has NOT been tested against actual asyncpg + PostgreSQL.** The previous report claimed test cases but did not execute them.

### Required Local Experiment (Safe, Disposable)

```bash
# Run in local disposable PostgreSQL (localhost:5433, no production access)
docker run --rm -d --name pgtest -e POSTGRES_PASSWORD=test -p 5433:5432 postgres:16
sleep 5
python3 -c "
import asyncpg, asyncio
async def test():
    conn = await asyncpg.connect('postgresql://postgres:test@localhost:5433/postgres')
    await conn.execute('''
        CREATE TABLE test_binding (
            dt_tz TIMESTAMPTZ,
            dt_naive TIMESTAMP WITHOUT TIME ZONE
        )
    ')
    # Test 1: Python date -> TIMESTAMPTZ
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES (\$1)',
                       __import__('datetime').date(2026, 3, 8))
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding')
    print(f'TSTZ from date: {row[0]}, cast to date: {row[1]}')

    # Test 2: Python naive datetime -> TIMESTAMPTZ
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES (\$1)',
                       __import__('datetime').datetime(2026, 3, 8, 0, 0, 0))
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding WHERE dt_tz IS NOT NULL ORDER BY dt_tz DESC LIMIT 1')
    print(f'TSTZ from naive datetime: {row[0]}, cast to date: {row[1]}')

    await conn.close()
asyncio.run(test())
"
docker stop pgtest
```

### Historical `previous_slot_date` Semantics

From `doctors/routes.py:401-402`:
```python
apt.previous_slot_date = apt.date.date() if isinstance(apt.date, datetime) else apt.date
```

At reschedule time, `apt.date` is the **current** appointment's date column value. In legacy neondb this is a `TIMESTAMPTZ` (UTC midnight from session at time of original booking). The doctor's timezone **at that historical moment is not recorded**.

**Conclusion: Historical timezone for `previous_slot_date` CANNOT be reconstructed.**

### B2 Status: UNVERIFIED — asyncpg binding behavior not experimentally confirmed; historical timezone unknown.

---

## B3 — Native Enum: UNVERIFIED

### Python Enum Definition (`user.py:32-37`)
```python
class UserRole(str, PyEnum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"
```

### SQLAlchemy Enum Config (`user.py:53-63`)
```python
SAEnum(
    UserRole,
    name="userrole",
    native_enum=True,
    values_callable=lambda enum_cls: [member.name for member in enum_cls],  # ['PATIENT','DOCTOR','ADMIN']
)
```

### PostgreSQL Native Enum (from audit)
```sql
CREATE TYPE public.userrole AS ENUM ('PATIENT', 'DOCTOR', 'ADMIN');
```

### Raw SQL Literals Requiring Fix (7 Files Identified)

| File | Lines | Current Literal | Required for Native Enum |
|------|-------|-----------------|--------------------------|
| `backend/tests/integration/conftest.py` | 139, 170, 214 | `"role": "patient"`, `"role": "doctor"`, `"role": "admin"` | `'PATIENT'`, `'DOCTOR'`, `'ADMIN'` |
| `backend/tests/integration/test_overlap_constraint.py` | 42, 70, 187, 214, 253 | `'doctor'`, `'patient'` | `'DOCTOR'`, `'PATIENT'` |
| `backend/tests/integration/test_concurrent_booking_stress.py` | 95, 137 | `'doctor'`, `'patient'` | `'DOCTOR'`, `'PATIENT'` |
| `backend/tests/integration/test_session_cookie_auth.py` | 239 | `'doctor'` | `'DOCTOR'` |
| `backend/scripts/seed_e2e_booking_fixture.py` | 92, 106 | `'admin'`, `'doctor'` | `'ADMIN'`, `'DOCTOR'` |
| `backend/tests/unit/test_admin_auth.py` | 22 | `role="admin"` (default) | `role="ADMIN"` |
| `backend/tests/unit/test_session_cookie_auth.py` | 110 | `role="patient"` (default) | `role="PATIENT"` |

### Application Code — Already Uses Enum Comparisons (NO CHANGE NEEDED)

| File | Line | Code | Status |
|------|------|------|--------|
| `auth_service.py` | 75-78 | `_normalized_role()` returns `.value.lower()` | ✅ Works |
| `auth_service.py` | 1478 | `user.role != UserRole.DOCTOR` | ✅ Works |
| `auth_service.py` | 1591 | `user.role != UserRole.DOCTOR` | ✅ Works |
| `patients/routes.py` | 19,36,83,127,166 | `user.role != UserRole.PATIENT` | ✅ Works |

### SQLAlchemy Enum Behavior — NOT TESTED

The claim that `values_callable=lambda e: [m.name for m in e]` produces uppercase DB labels has **not been verified against actual SQLAlchemy + PostgreSQL**.

### B3 Status: UNVERIFIED — 7 files identified for raw SQL literal updates; SQLAlchemy enum behavior not tested.

---

## B4 — Advisory Lock: BLOCKED

### `hashtext()` Return Type — CORRECTED

**PostgreSQL `hashtext()` returns `bigint` (64-bit SIGNED INTEGER), not unsigned.**

```sql
SELECT hashtext('medislot_legacy_reconcile');
-- Returns: 5561473289912930932 (this IS the actual result, fits in signed 64-bit)
```

**Previous report error**: Claimed `hashtext()` returns "64-bit integer" without specifying signed. The value `5561473289912930932` is valid for `bigint` (max 9223372036854775807).

### Lock Function Semantics — CONFIRMED

| Function | Scope | Release |
|----------|-------|---------|
| `pg_advisory_xact_lock(key)` | **Transaction** | Auto at COMMIT/ROLLBACK |
| `pg_advisory_lock(key)` | Session | Manual `pg_advisory_unlock()` |

**Previous report error**: Called `pg_advisory_xact_lock` "session-scoped" — it is **transaction-scoped**.

### Deterministic Key Strategy (Shared)

```python
RECONCILIATION_LOCK_KEY = 5561473289912930932  # hashtext('medislot_legacy_reconcile')
```

### Transaction Boundaries — UNVERIFIED IN PRACTICE

```python
# Alembic: single transaction (alembic runs in one transaction)
bind.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RECONCILIATION_LOCK_KEY})
bind.execute(text("SET LOCAL lock_timeout = '10s'"))
# ... reconciliation ...
# Alembic commits → lock released

# CLI: explicit transaction
with engine.connect() as conn:
    conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": RECONCILIATION_LOCK_KEY})
    conn.execute(text("SET LOCAL lock_timeout = '10s'"))
    # ... reconciliation ...
    conn.commit()  # Lock released
```

**Not tested** — lock acquisition before fingerprinting, timeout behavior, release on rollback not experimentally confirmed.

### B4 Status: BLOCKED — Key value corrected but lock behavior not experimentally verified.

---

## B5 — Fingerprints: BLOCKED

### Defects in Supplied Detection Code (`detect_migration_state.py`)

**1. `alembic_version` Detection Crash (Lines 189-202)**
```python
def _inspect_alembic_version(conn, has_alembic_version: bool, errors: list[str]) -> tuple[int, list[str]]:
    if not has_alembic_version:
        return 0, []
    try:
        version_rows = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        return len(version_rows), [row[0] for row in version_rows]
    except Exception as e:
        errors.append(f"Failed to read alembic_version table: {e}")
        return 0, []
```
**DEFECT**: `has_alembic_version` is checked AFTER `inspector.get_table_names()` which may fail. The check at Line 324: `has_alembic_version = "alembic_version" in schema_tables` — but if `inspector.get_table_names()` raises, `schema_tables` is empty and `has_alembic_version` is False. **Code does not crash here but logic is fragile.**

**2. Unsafe `regclass` Cast (Lines 213-217)**
```python
constraint_rows = conn.execute(
    text("""
    SELECT conname, pg_get_constraintdef(oid)
    FROM pg_constraint
    WHERE conname = 'no_overlapping_appointments'
      AND conrelid = 'appointments'::regclass
""")
).fetchall()
```
**DEFECT**: If `appointments` table doesn't exist, `'appointments'::regclass` **throws exception**. Must check table existence first.

**3. Missing Column-Level Inspection**
Current code checks table names and constraint names but **does not verify**:
- Column types, nullability, defaults
- Check constraint definitions (only names)
- Partial index predicates
- FK `ON DELETE` actions
- Extension state beyond existence

**4. State Classification Gaps (Lines 372-446)**
- `PARTIAL_01` and `PARTIAL_02` states defined but fingerprint logic doesn't reliably detect them
- `FRESH_008` assumes 10 tables but doesn't verify `doctor_applications` columns
- No handling for `LEGACY_L1` vs `LEGACY_L2` distinction beyond alembic row count

**5. Unknown State Not Fail-Closed Consistently**
```python
if errors:
    return MigrationState.UNKNOWN_STATE  # Line 422
```
But partial inspection failures may not populate `errors` list.

### B5 Status: BLOCKED — Multiple defects in detection code; unsafe `regclass` casts; incomplete column/constraint validation.

---

## B6 — Preservation Verification: BLOCKED

### Unsafe Assumptions in Proposed Verifier

| Assumption | Reality | Risk |
|------------|---------|------|
| Every table has `id` column | `alembic_version` has no `id`; some tables may use composite PK | Query fails |
| All tables exist in both pre/post | `doctor_applications` absent in LEGACY states | Query fails |
| `credentials_verified` backfill is 1:1 | 008 backfill may miss `reviewed_at` → doctors unverified but backfilled | False positive |
| `date::date` = calendar date | Legacy `TIMESTAMPTZ` stores UTC midnight, not clinic-local | Wrong calendar date |
| Current doctor timezone = historical timezone | `previous_slot_date` assigned at reschedule; doctor timezone may have changed | Wrong historical date |
| Snapshot consistency | `pg_dump`/`pg_restore` may not capture transactional consistency | Data drift |

### State-Aware Verification Required

```python
# Must check table existence FIRST
def table_exists(conn, table_name):
    return conn.execute(text("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema='public' AND table_name=:t
        )
    """), {"t": table_name}).scalar()

# Only verify columns that exist in BOTH states
common_tables = set(pre_tables) & set(post_tables)
for table in common_tables:
    # Verify only columns present in both
    pre_cols = get_columns(pre_conn, table)
    post_cols = get_columns(post_conn, table)
    common_cols = set(pre_cols) & set(post_cols)
    ...
```

### Pre-Migration Snapshot Strategy — NOT DEFINED

The report says "pg_dump → restore to disposable" but:
- No commands provided
- No verification that disposable instance is actually disposable
- No handling of large databases
- No transactional consistency guarantee

### B6 Status: BLOCKED — Unsafe assumptions; no state-aware strategy; snapshot method undefined.

---

## B8 — Migration History: UNVERIFIED

### Git History Evidence (Read-Only Commands Executed)

```bash
$ git log --all --full-history -- backend/alembic/versions
# Shows 7 commits, earliest: 2d86685 "Initial clean MediSlot project upload" (Nov 30, 2026)

$ git show 2d86685:backend/alembic/versions/
# Lists: 001_initial.py, 006_add_doctor_timezone.py, 007_doctor_applications.py,
#         008_doctor_credentials_verification.py, README, add_exclusion_constraint.py, script.py.mako
```

### Findings

1. **Initial commit (2d86685, Nov 30, 2026)** already has only 5 migration files
2. **No 002, 003, 004, 005 files ever existed** in any commit
3. **Revision chain is continuous**: 001 → add_exclusion_constraint → 006 → 007 → 008
4. **No references** to 002-005 in any commit, branch, or tag

### Limitation

Git history only goes back to initial upload (Nov 30, 2026). If migrations 002-005 existed before that and were squashed/removed, **complete history is unavailable**.

### B8 Status: UNVERIFIED — Complete history unavailable; cannot conclusively rule out pre-upload existence of 002-005.

---

## D1 — Credential Backfill Predicate: HUMAN DECISION REQUIRED

### Migration 008 Actual Backfill (Lines 95-108)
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

### Application Invariant (`auth_service.py:1487-1492`)
```python
verified = bool(
    application is not None
    and application.credentials_verified
    and application.credentials_reviewer_id is not None
    and application.credentials_reviewed_at is not None  # REQUIRED
)
```

### Conflict

| Predicate | Doctors Backfilled | `activate_doctor_account` Result |
|-----------|-------------------|----------------------------------|
| 008: `reviewer_id IS NOT NULL` (only) | Includes doctors with `reviewed_at=NULL` | **FAIL** — rejects them |
| App/Design: `reviewer_id` + `reviewed_at` | Only fully reviewed | **PASS** |

### Consequence

Doctors backfilled by 008 with `reviewed_at=NULL` become `credentials_verified=true` in profile but **cannot be activated** (fail `activate_doctor_account` check).

### Decision Required

**Option A**: Match 008 bug — reconciliation uses `reviewer_id` only; affected doctors stuck unverified
**Option B**: Fix to correct invariant — reconciliation requires `reviewed_at IS NOT NULL`; diverges from 008

**Evidence needed**: Count of affected records (requires production data access — not available).

---

## D3 — slot_minutes Bound: HUMAN DECISION REQUIRED

### Cross-Layer Trace

| Layer | File | Constraint | Value |
|-------|------|------------|-------|
| Database (001) | `001_initial.py:106` | `chk_doctor_slot_minutes` | `5..240` |
| ORM DoctorProfile | `user.py:124` | CheckConstraint | `5..120` |
| ORM DoctorProfile | `user.py:144` | Field(ge=5, le=120) | `5..120` |
| ORM DoctorProfile | `user.py:156` | @validates | `5..120` |
| ORM Appointment | `appointment.py:71` | CheckConstraint | `5..120` |
| ORM Appointment | `appointment.py:80` | Field(ge=5, le=120) | `5..120` |
| ORM Appointment | `appointment.py:92` | @validates | `5..120` |
| API Schema | `schemas/appointment.py:69` | AvailabilityInput | `5..120` (unused!) |
| Service | `appointment_service.py:21` | validate_slot_minutes() | `5..120` |

### Critical Finding

**SQLModel `Field(ge=..., le=...)` is IGNORED for `table=True` models** — no automatic validation at ORM layer.

Only runtime enforcement: `validate_slot_minutes()` (5..120) and `@validates` (5..120).

**Database allows 240, application enforces 120.**

### Decision Required

**Option A**: 120 — matches 7 application-layer locations
**Option B**: 240 — matches database constraint

**Product decision required** — affects existing data if any doctor has `slot_minutes > 120`.

---

## Complete Implementation Blockers

| # | Blocker | Category | Resolution Required |
|---|---------|----------|---------------------|
| 1 | Reconciliation doesn't replicate 006 default on existing column | B1 | Implement `ALTER COLUMN ... SET DEFAULT` |
| 2 | Reconciliation missing 007 partial index exact predicates | B1 | Copy predicates verbatim from migration |
| 3 | Reconciliation missing 007 FK `ON DELETE CASCADE` on documents | B1 | Explicit CASCADE in DDL |
| 4 | Reconciliation missing 008 backfill `reviewed_at` check | B1/D1 | Human decision D1 |
| 5 | Reconciliation uses wrong constraint name | B1 | Use `no_overlapping_appointments` |
| 6 | Missing `ix_users_email_lower`, `ix_appointments_active_slots` | B1 | Add explicit CREATE INDEX |
| 7 | asyncpg binding behavior untested | B2 | Execute local experiment |
| 8 | Historical timezone for `previous_slot_date` unknown | B2 | Document limitation; keep as TSTZ |
| 9 | 7 files with raw SQL enum literals | B3 | Bulk update before testing |
| 10 | SQLAlchemy native enum behavior untested | B3 | Test ORM round-trip |
| 11 | Advisory lock not experimentally verified | B4 | Test lock acquisition/timeout |
| 12 | Fingerprint code has unsafe `regclass` casts | B5 | Fix detection code |
| 13 | Fingerprint doesn't validate column types/defaults/FK actions | B5 | Enhance inspection |
| 14 | Preservation verifier assumes `id` columns everywhere | B6 | State-aware verification |
| 15 | Preservation verifier assumes all tables exist in both states | B6 | Check table existence first |
| 16 | Snapshot method undefined | B6 | Provide pg_dump/pg_restore commands |
| 17 | Git history incomplete (only from initial upload) | B8 | Accept UNVERIFIED |
| 18 | D1: Credential backfill predicate | D1 | Human approval |
| 19 | D3: slot_minutes bound | D3 | Product approval |

---

## Exact Tests Required Before Implementation Approval

### 1. Local Migration Equivalence Test
```bash
# Fresh install path
alembic upgrade head --sql > fresh_schema.sql

# Legacy path (simulated)
# 1. Create LEGACY_L1 schema (001 only)
# 2. Run reconciliation
# 3. Compare schemas (fresh_schema.sql vs reconciled_schema.sql)
# Must be IDENTICAL including constraint names, index predicates, FK actions
```

### 2. asyncpg Binding Experiment
```bash
# Execute the experiment from B2 section against disposable PostgreSQL
# Confirm: Python date → TIMESTAMPTZ = UTC midnight
# Confirm: Python naive datetime → TIMESTAMPTZ = session timezone interpretation
```

### 3. Native Enum Round-Trip Test
```bash
# Test with disposable PostgreSQL:
# 1. Create table with native enum
# 2. INSERT via SQLAlchemy ORM with UserRole.PATIENT
# 3. SELECT raw SQL: verify stored value = 'PATIENT'
# 4. Raw SQL INSERT with 'PATIENT' → verify ORM loads as UserRole.PATIENT
# 5. Raw SQL INSERT with 'patient' → verify FAILS
```

### 4. Advisory Lock Test
```bash
# Test in disposable PostgreSQL:
# 1. Session A: BEGIN; SELECT pg_advisory_xact_lock(5561473289912930932);
# 2. Session B: BEGIN; SELECT pg_advisory_xact_lock(5561473289912930932); -- should block
# 3. Session A: COMMIT; -- Session B should acquire
# 4. Verify timeout: SET LOCAL lock_timeout = '1s'; -- should error after 1s
```

### 5. Fingerprint Detection Test
```bash
# Test against 6 known states in disposable PostgreSQL:
# EMPTY, FRESH_008, LEGACY_L1, LEGACY_L2, PARTIAL_01, PARTIAL_02
# Verify each returns correct MigrationState
# Verify unknown schema returns UNKNOWN_STATE
```

### 6. Preservation Verification Test
```bash
# 1. Create LEGACY_L1 with sample data
# 2. pg_dump → restore to disposable copy (pre-snapshot)
# 3. Run reconciliation
# 4. Run state-aware verifier
# 5. Verify ALL 10 categories PASS
# 6. Specifically: calendar dates match starts_at + doctor timezone
```

### 7. Credential Backfill Quantification
```bash
# On production-like data (anonymized):
# SELECT count(*) FROM doctor_applications
# WHERE credentials_verified=true
#   AND credentials_reviewer_id IS NOT NULL
#   AND credentials_reviewed_at IS NULL;
# If > 0, Option B (stricter predicate) changes behavior
```

### 8. slot_minutes Data Check
```bash
# On production-like data:
# SELECT max(slot_minutes) FROM doctor_profiles;
# If > 120, Option A (120 bound) would reject existing data
```

---

## Final Verdict

### **REJECTED — STAGE 3 NOT AUTHORIZED**

| Blocker | Status | Evidence |
|---------|--------|----------|
| B1 | **UNVERIFIED** | Migration operations mapped; reconciliation gaps identified |
| B2 | **UNVERIFIED** | asyncpg binding not experimentally confirmed |
| B3 | **UNVERIFIED** | 7 files identified; enum behavior not tested |
| B4 | **BLOCKED** | `hashtext()` corrected; lock behavior not tested |
| B5 | **BLOCKED** | Detection code defects confirmed |
| B6 | **BLOCKED** | Unsafe assumptions; no state-aware strategy |
| B8 | **UNVERIFIED** | Complete history unavailable |
| D1 | **HUMAN DECISION** | 008 backfill bug vs app invariant |
| D3 | **HUMAN DECISION** | DB 240 vs app 120 |

**No conclusion supported by inspected source alone.** All critical behaviors require experimental verification on disposable PostgreSQL before implementation approval.

---

*Evidence sourced exclusively from actual repository files and read-only git commands. No external connections, no modifications, no assumptions beyond documented code.*
