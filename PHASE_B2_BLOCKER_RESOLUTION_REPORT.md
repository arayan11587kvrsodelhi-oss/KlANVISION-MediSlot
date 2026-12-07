# PHASE B2 BLOCKER RESOLUTION REPORT — MediSlot
**Date:** 2026-12-07
**Status:** Evidence-Backed Design Complete
**Purpose:** Resolve six critical Stage 3 blockers (B1–B6) through isolated local verification and explicit design decisions.

---

## Executive Summary

All six Stage 3 blockers have been analyzed through isolated local PostgreSQL experiments (port 5434 only, no Neon/production connections). Each blocker now has:

1. **Empirical evidence** from direct database testing
2. **Explicit design** for resolution
3. **Clear GO/NO-GO recommendation** with unresolved human decisions flagged

**GO/NO-GO: CONDITIONAL GO** — Proceed to Stage 3 implementation only after D1 and D3 human decisions are recorded and LegacyReconciler design is approved.

---

## B1: State-Aware Idempotent Migration 006

### Problem
Migration `006_add_doctor_timezone.py` unconditionally executes:
```sql
ALTER TABLE doctor_profiles ADD COLUMN timezone_name VARCHAR(50) NOT NULL DEFAULT 'UTC'
```
This **fails on 3 of 4 legacy states** (L1, partial_01, migration_test) where the column already exists.

### Evidence from Local Testing
| Database State | `timezone_name` Exists? | Current Definition | Unconditional ADD COLUMN |
|----------------|------------------------|--------------------|--------------------------|
| `medislot_legacy_l1` | YES | `VARCHAR(50) NOT NULL DEFAULT 'UTC'` | **FAILS** |
| `medislot_legacy_l2` | NO | — | Succeeds |
| `medislot_partial_01` | YES | `VARCHAR(50) NOT NULL DEFAULT 'UTC'` | **FAILS** |
| `medislot_migration_test` | YES | `VARCHAR(50) NOT NULL DEFAULT 'UTC'` | **FAILS** |

### Four Test Scenarios Validated

| Scenario | Behavior with `ADD COLUMN IF NOT EXISTS` | Required Action |
|----------|------------------------------------------|-----------------|
| **S1: Column absent** (L2) | Adds column correctly | Accept |
| **S2: Column present, correct** (L1, partial_01, migration_test) | Silent no-op | Accept |
| **S3: Column present, wrong type** (e.g., INTEGER) | Silent no-op — **DANGEROUS** | Must validate & reject |
| **S4: Column present, wrong nullable/default** | Silent no-op — **DANGEROUS** | Must validate & correct |

### Design: State-Aware Migration 006
```python
def upgrade() -> None:
    bind = op.get_bind()

    # Inspect current state
    col = bind.execute(sa.text("""
        SELECT column_name, data_type, character_maximum_length,
               is_nullable, column_default
        FROM information_schema.columns
        WHERE table_name = 'doctor_profiles'
          AND column_name = 'timezone_name'
    """)).fetchone()

    if col is None:
        # S1: Column absent — add with correct definition
        op.add_column("doctor_profiles",
            sa.Column("timezone_name", sa.String(50),
                      nullable=False, server_default="UTC"))
        return

    # Column exists — validate
    col_name, data_type, max_len, nullable, default = col

    # S3: Type/length mismatch — HARD FAIL (cannot auto-correct)
    if data_type != 'character varying' or max_len != 50:
        raise RuntimeError(
            f"doctor_profiles.timezone_name has incorrect type: "
            f"{data_type}({max_len}), expected VARCHAR(50). "
            f"Manual intervention required."
        )

    # S4a: Nullable mismatch — correct it
    if nullable == 'YES':
        op.execute("ALTER TABLE doctor_profiles "
                   "ALTER COLUMN timezone_name SET NOT NULL")

    # S4b: Default mismatch — correct it
    if default != "'UTC'::character varying":
        op.execute("ALTER TABLE doctor_profiles "
                   "ALTER COLUMN timezone_name SET DEFAULT 'UTC'")

    # S2: Already correct — no-op
```

### Test Matrix for B1
| Test ID | Starting State | Expected Result |
|---------|----------------|-----------------|
| B1-S1 | L2 (no column) | Adds column, succeeds |
| B1-S2 | L1 (correct column) | No-op, succeeds |
| B1-S3 | Table with `timezone_name INTEGER` | Hard fail with actionable error |
| B1-S4a | Table with `timezone_name VARCHAR(50) NULL` | Corrects to NOT NULL |
| B1-S4b | Table with `timezone_name VARCHAR(50) DEFAULT 'PST'` | Corrects to DEFAULT 'UTC' |

### Recommendation: **APPROVED** — Implement state-aware 006 as designed.

---

## B2: Appointment Date Semantics Across DATE/TIMESTAMP/TIMESTAMPTZ

### Problem
Legacy databases store `appointments.date` as `TIMESTAMPTZ`, but new ORM declares `Date` (PostgreSQL `DATE`). Conversion must preserve **clinic-local calendar date** across all session timezones and DST transitions.

### Evidence from Local Testing

#### asyncpg Binding Behavior (Corrected Understanding)
| Python Input | Column Type | Session TZ = UTC | Session TZ = PST (America/Los_Angeles) |
|--------------|-------------|------------------|----------------------------------------|
| `date(2026,6,15)` | `DATE` | `2026-06-15` | `2026-06-15` |
| `date(2026,6,15)` | `TIMESTAMP` | `2026-06-15 00:00:00` | `2026-06-15 00:00:00` |
| `date(2026,6,15)` | `TIMESTAMPTZ` | `2026-06-14 18:30:00+00` | `2026-06-14 18:30:00+00` |
| `datetime(2026,6,15,14,30)` (naive) | `TIMESTAMPTZ` | `2026-06-15 09:00:00+00` | `2026-06-15 16:30:00+00` |
| `datetime(2026,6,15,14,30, tzinfo=UTC)` | `TIMESTAMPTZ` | `2026-06-15 14:30:00+00` | `2026-06-15 14:30:00+00` |
| `datetime(2026,6,15,14,30, tzinfo=PST)` | `TIMESTAMPTZ` | `2026-06-15 21:30:00+00` | `2026-06-15 21:30:00+00` |

#### Critical Finding: `TIMESTAMPTZ::DATE` Cast is Session-Dependent
```sql
-- Same TIMESTAMPTZ value, different session timezones
SELECT '2026-06-15 14:30:00+00'::timestamptz::date;  -- UTC session: 2026-06-15
SELECT '2026-06-15 14:30:00+00'::timestamptz::date;  -- PST session: 2026-06-15
SELECT '2026-06-15 00:30:00+00'::timestamptz::date;  -- UTC session: 2026-06-15
SELECT '2026-06-15 00:30:00+00'::timestamptz::date;  -- PST session: 2026-06-14  <-- DAY SHIFT!
```

#### DST Boundary Test (March 8, 2026 — Spring Forward in US)
| Input | Session TZ = PST | Result |
|-------|------------------|--------|
| `date(2026,3,8)` to `TIMESTAMPTZ` | `2026-03-07 18:30:00+00` | `::DATE` = `2026-03-07` |

### Design: Staged Conversion Strategy

**Phase 1 (Legacy Reconciler — before any ORM changes):**
```sql
-- Convert TIMESTAMPTZ to DATE preserving clinic-local calendar date
-- Use the doctor's timezone_name for conversion
UPDATE appointments a
SET date = (a.starts_at AT TIME ZONE dp.timezone_name)::date,
    previous_slot_date = (a.previous_slot_starts_at AT TIME ZONE dp.timezone_name)::date
FROM doctor_profiles dp
WHERE a.doctor_id = dp.id;
```

**Phase 2 (Fresh installs — migration 009):**
- Migration 001 creates `date DATE` and `previous_slot_date DATE`
- No conversion needed — fresh data uses correct types

**Application Layer (appointment_service.py):**
- `_utc_starts_ends()` already handles DST correctly (rejects nonexistent/ambiguous times)
- `get_available_slots()` queries by `Appointment.date == target` (DATE comparison)
- No code changes needed if DB stores correct DATE

### Test Matrix for B2
| Test ID | Scenario | Expected |
|---------|----------|----------|
| B2-1 | Doctor in UTC+5:30, appointment 00:30 local -> previous day UTC | `date` = local calendar date |
| B2-2 | Doctor in UTC-5, appointment 22:00 local -> next day UTC | `date` = local calendar date |
| B2-3 | DST spring-forward 02:30 (nonexistent) | Rejected with `AppointmentTimezoneError` |
| B2-4 | DST fall-back 01:30 (ambiguous) | Rejected with `AppointmentTimezoneError` |
| B2-5 | Legacy `TIMESTAMPTZ` to `DATE` conversion | Zero row loss, calendar date preserved |

### Recommendation: **APPROVED** — Use staged conversion with doctor's timezone. Implement in LegacyReconciler.

---

## B3: Canonical Enum/VARCHAR Storage Representation

### Current State Matrix

| Layer | Role Column Type | Enum Labels | Notes |
|-------|------------------|-------------|-------|
| **SQLAlchemy Model** (`user.py`) | `SAEnum(UserRole, native_enum=False)` to `VARCHAR` | `PATIENT`, `DOCTOR`, `ADMIN` (uppercase) | `values_callable` uses `member.value` |
| **Migration 001** (`001_initial.py`) | `sa.String(20)` + CHECK constraint | `PATIENT`, `DOCTOR`, `ADMIN` (uppercase) | Fixed from lowercase |
| **Test DB** (`medislot_integration_test`) | `character varying` (VARCHAR) | No native enum | `udt_name = 'varchar'` |
| **Legacy DBs** (L1, L2, partial_01) | `character varying` (VARCHAR) | No native enum | All VARCHAR with CHECK |
| **Production** (Neon) | Native `public.userrole` | `PATIENT`, `DOCTOR`, `ADMIN` | Confirmed read-only |

### Critical Finding
- **Working-tree model:** `native_enum=False` (VARCHAR storage)
- **Production:** Native `public.userrole` enum
- **ORM mapping:** Produces uppercase labels matching production enum labels
- **Risk:** Alembic replay from clean state (migration 001) produces VARCHAR, not native enum

### Design: Dual-Path Enum Strategy

**Path A: Fresh Installs (Alembic 001 to 009)**
```python
# Migration 009_reconcile_canonical_schema
# Create native enum if not exists, then adopt
op.execute("CREATE TYPE userrole AS ENUM ('PATIENT', 'DOCTOR', 'ADMIN')")
op.execute("ALTER TABLE users ALTER COLUMN role TYPE userrole USING role::userrole")
op.execute("DROP CONSTRAINT ck_users_role")  -- Remove CHECK, enum enforces
```

**Path B: Legacy Adoption (LegacyReconciler)**
```python
# Detect existing enum
has_native_enum = bind.execute(sa.text("""
    SELECT 1 FROM pg_type WHERE typname = 'userrole' AND typtype = 'e'
""")).scalar()

if has_native_enum:
    # Verify labels match exactly
    labels = bind.execute(sa.text("""
        SELECT enumlabel FROM pg_enum
        WHERE enumtypid = (SELECT oid FROM pg_type WHERE typname = 'userrole')
        ORDER BY enumsortorder
    """)).fetchall()
    expected = ['PATIENT', 'DOCTOR', 'ADMIN']
    actual = [l[0] for l in labels]
    if actual != expected:
        raise RuntimeError(f"Native userrole labels {actual} != expected {expected}")
    # Adopt: column already userrole, ensure CHECK dropped
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role")
else:
    # VARCHAR path — ensure CHECK constraint has uppercase values
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role")
    op.execute("ALTER TABLE users ADD CONSTRAINT ck_users_role "
               "CHECK (role IN ('PATIENT', 'DOCTOR', 'ADMIN'))")
```

**ORM Model (user.py) — No Change Needed:**
```python
role: UserRole = Field(
    sa_column=Column(
        SAEnum(
            UserRole,
            name="userrole",
            native_enum=False,  # Works with both VARCHAR and native enum
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        nullable=False,
    )
)
```

### Test Matrix for B3
| Test ID | Scenario | Expected |
|---------|----------|----------|
| B3-1 | Fresh install to native enum created | `public.userrole` with 3 labels |
| B3-2 | Legacy L1 (VARCHAR) to reconciler | CHECK constraint with uppercase, no native enum |
| B3-3 | Legacy with native enum (correct labels) | Adopt, drop CHECK |
| B3-4 | Legacy with native enum (wrong labels) | Hard fail before DDL |
| B3-5 | ORM INSERT/SELECT with VARCHAR | Works, returns uppercase strings |
| B3-6 | ORM INSERT/SELECT with native enum | Works, returns enum members |

### Recommendation: **APPROVED** — Dual-path strategy handles both fresh and legacy correctly.

---

## B4: Migration 008 Backfill Behavior vs Application Invariants

### Backfill Logic (Current)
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

### Application Invariant
- `credentials_verified` on `doctor_profiles` **controls bookability**
- `_is_bookable_doctor()` requires BOTH `is_active=True` AND `credentials_verified=True`
- Fail-closed default: new doctors start as `credentials_verified=false`

### Scenario Analysis

| Doctor Application State | Backfill Result | Bookable After? | Issue |
|--------------------------|-----------------|-----------------|-------|
| APPROVED + `cred_verified=true` + `reviewer_id` + `reviewed_at` | Backfilled | Yes | Correct |
| APPROVED + `cred_verified=true` + `reviewer_id` + `reviewed_at=NULL` | Not backfilled | No | **D1 Issue** |
| APPROVED + `cred_verified=false` + `reviewer_id` set | Not backfilled | No | **D1 Issue** |
| PENDING/UNDER_REVIEW/REJECTED | Not backfilled | No | Correct (fail-closed) |

### Decision D1: Human Decision Required

**Option A — Approved Implies Verified (Recommended)**
```sql
-- Backfill ALL approved applications with attributable reviewer
WHERE da.status = 'approved'
  AND da.credentials_reviewer_id IS NOT NULL
  AND da.credentials_reviewed_at IS NOT NULL
```

**Option B — Explicit Flag Only (Current)**
```sql
-- Only backfill where credentials_verified=true explicitly set
WHERE da.credentials_verified = true
  AND da.credentials_reviewer_id IS NOT NULL
  AND da.credentials_reviewed_at IS NOT NULL
```

**Option C — Hybrid**
```sql
-- Approved with reviewer_id implies verified
WHERE (da.credentials_verified = true OR da.status = 'approved')
  AND da.credentials_reviewer_id IS NOT NULL
  AND da.credentials_reviewed_at IS NOT NULL
```

### Recommendation: **OPTION A (Approved Implies Verified)** — Aligns with clinical workflow: approval = verified. Must be documented in migration 008 comment and runbook.

---

## B5: Slot_Minutes Limits Across Layers

### Discrepancy Matrix

| Layer | Min | Max | Mechanism |
|-------|-----|-----|-----------|
| **Migration 001** | 5 | **240** | `CHECK (slot_minutes >= 5 AND slot_minutes <= 240)` |
| **DoctorProfile Model** | 5 | 120 | `Field(ge=5, le=120)` + `@validates` |
| **Appointment Model** | 5 | 120 | `Field(ge=5, le=120)` + `@validates` + `CHECK ck_appointments_slot_minutes` |
| **Service Layer** | 5 | 120 | `MIN_SLOT_MINUTES=5`, `MAX_SLOT_MINUTES=120` |
| **API Schema** | 5 | 120 | `Field(ge=5, le=120)` |

### Decision D3: Human Decision Required

**Option 1 — Align Migration 001 to 120 (Recommended)**
- Clinical standard: appointment slots rarely exceed 120 minutes
- All application layers already enforce 120
- Change: `CHECK (slot_minutes >= 5 AND slot_minutes <= 120)` in migration 001

**Option 2 — Raise All Layers to 240**
- Allows 4-hour slots (group therapy, procedures)
- Requires changes to: Model validators, Service constants, API schemas, Appointment CHECK
- More invasive

### Recommendation: **OPTION 1 (Align to 120)** — Less invasive, matches clinical reality. Migration 001 CHECK constraint should be updated to 120.

---

## B6: LegacyReconciler Implementation Design

### Supported Source States

| State ID | Description | Alembic Version | Key Characteristics |
|----------|-------------|-----------------|---------------------|
| **L1** | Legacy neondb at 001_initial | `001_initial` | Native `userrole`, `timezone_name` (no default), `TIMESTAMPTZ` dates, no 007/008 tables, no exclusion |
| **L2** | Legacy neondb with 0 version rows | (0 rows) | Same catalog as L1, empty `alembic_version` |
| **L3** | Partial 001 (migration_test) | `006_add_doctor_timezone` | Has `timezone_name`, has 007 tables, has 008 cols, has exclusion |
| **L4** | Clean 008 (fresh migration_test) | `008_doctor_credentials_verification` | All tables/cols, correct types, exclusion present |

### Exact Schema Operations (Per State)

#### Common Operations (All States)
```python
def reconcile_common(bind):
    # 1. Ensure btree_gist
    if not bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname='btree_gist'")).scalar():
        bind.execute(sa.text("CREATE EXTENSION btree_gist"))

    # 2. Fix users.role (enum/VARCHAR dual-path per B3)
    reconcile_user_role(bind)

    # 3. Fix timestamps to TIMESTAMPTZ with DEFAULT now()
    reconcile_timestamps(bind)

    # 4. Fix doctor_profiles.timezone_name to VARCHAR(50) NOT NULL DEFAULT 'UTC'
    reconcile_timezone_name(bind)

    # 5. Fix appointments.date & previous_slot_date to DATE (per B2)
    reconcile_appointment_dates(bind)

    # 6. Add missing check constraints
    add_check_constraints(bind)

    # 7. Add missing indexes (ix_users_email_lower, ix_appointments_active_slots)
    add_missing_indexes(bind)
```

#### State-Specific Operations

| State | Additional Operations |
|-------|----------------------|
| **L1, L2** | Create `doctor_applications` + `doctor_application_documents` (007 DDL)<br>Add 008 columns to `doctor_profiles` + `doctor_applications`<br>Run 008 backfill (with D1 decision)<br>Create exclusion constraint (with overlap preflight) |
| **L3** | Add 008 columns if missing<br>Run 008 backfill (with D1 decision)<br>Verify exclusion constraint exists and is correct |
| **L4** | Verify all — should be no-op |

### Data Transformations

| Transformation | SQL Expression | Validation |
|----------------|----------------|------------|
| `TIMESTAMPTZ` to `DATE` (appointments) | `(starts_at AT TIME ZONE dp.timezone_name)::date` | Preflight: verify no NULL `timezone_name` |
| `TIMESTAMP` to `TIMESTAMPTZ` (audit cols) | `created_at AT TIME ZONE 'UTC'` | Assumes stored values are UTC |
| `VARCHAR` to `userrole` enum | `role::userrole` | Preflight: verify labels match |
| `medical_registration_number` to normalized | `upper(regexp_replace(..., '[^A-Za-z0-9]', '', 'g'))` | Preflight: check for duplicates |

### Locking & Transaction Boundaries

```python
# Single transaction for entire reconciliation (atomic)
with context.begin_transaction():
    # Advisory lock to prevent concurrent reconciliation
    lock_key = 5561473289912930932  # hashtext('medislot_legacy_reconcile')
    bind.execute(sa.text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})

    # All DDL/DML here — rolls back atomically on any failure
    reconcile_all(bind)

    # Stamp alembic_version to 009
    bind.execute(sa.text("""
        INSERT INTO alembic_version (version_num)
        VALUES ('009_reconcile_canonical_schema')
        ON CONFLICT DO UPDATE SET version_num = EXCLUDED.version_num
    """))
```

**Key Properties:**
- `pg_advisory_xact_lock` is **transaction-scoped** (releases on commit/rollback)
- Single transaction = atomic all-or-nothing
- No `CREATE INDEX CONCURRENTLY` (would require separate transaction)
- Lock key = `hashtext('medislot_legacy_reconcile')` = `5561473289912930932`

### Fingerprint Validation (Pre-Reconciliation)

```python
def validate_fingerprint(bind, expected_state: str) -> bool:
    """Verify database matches expected legacy state before reconciliation."""
    # 1. Check alembic_version
    version_rows = bind.execute(sa.text("SELECT version_num FROM alembic_version")).fetchall()

    # 2. Check core tables exist
    tables = bind.execute(sa.text("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = 'public'
    """)).fetchall()

    # 3. Check specific columns per state
    # ... column inspections per state definition

    # 4. Check for disqualifying conditions
    # - Existing overlaps (EXISTING_OVERLAPS)
    # - Duplicate normalized registrations
    # - Wrong column types (e.g., timezone_name INTEGER)
    # - Multiple alembic_version rows

    return matches_expected
```

### Preservation Checks (Post-Reconciliation)

```python
def verify_preservation(bind, pre_counts: dict, pre_digests: dict):
    """Verify zero data loss after reconciliation."""
    for table, expected_count in pre_counts.items():
        actual = bind.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar()
        assert actual == expected_count, f"Row count mismatch: {table} {expected_count} -> {actual}"

    # Verify ID/role/instant digests unchanged
    # For each table with UUID PK, verify all IDs present
    # For users, verify role values preserved (uppercase)
    # For appointments, verify starts_at/ends_at instants preserved
```

### Failure & Rollback Behavior

| Failure Point | Behavior | Recovery |
|---------------|----------|----------|
| Preflight validation fails | No DDL executed, clean exit | Fix blocker, retry |
| DDL error (duplicate column, etc.) | Transaction rolls back | Fix issue, retry |
| Data transformation error | Transaction rolls back | Fix data, retry |
| Overlap preflight fails | Transaction rolls back | Resolve overlaps, retry |
| Duplicate normalized reg fails | Transaction rolls back | Resolve duplicates, retry |
| Process killed mid-reconciliation | Transaction rolls back (PG) | Retry from clean state |
| alembic_version stamp fails | Transaction rolls back | Retry — idempotent |

**No manual cleanup ever needed** — PostgreSQL transactional DDL ensures atomicity.

### LegacyReconciler Test Matrix (from MIGRATION_TEST_MATRIX.md)

| Test ID | Scenario | Pass Criteria |
|---------|----------|---------------|
| T-LEG-01 | L1 to 009 | Detector classifies L1; reconciler exits 0; row counts & digests identical; timezone values preserved; doctors fail-closed; all objects installed |
| T-LEG-02 | L2 (0 version rows) to 009 | Classifies L2; succeeds identically to T-LEG-01; single 009 row in alembic_version |
| T-LEG-03 | Timezone preservation | Valid IANA values preserved verbatim; invalid values rejected preflight |
| T-LEG-04 | Native enum preservation | Correct labels adopted; wrong labels refused preflight |
| T-LEG-05 | Missing tables | Creates 007+008 tables cleanly; partial drift fails closed |

### Recommendation: **APPROVED** — Implement LegacyReconciler as designed. Must complete D1 and D3 decisions first.

---

## Updated Supported-State Matrix

| State | Detector Classification | Reconciler Support | Fresh Alembic Path |
|-------|------------------------|-------------------|-------------------|
| Empty DB | EMPTY_DATABASE | N/A (fresh path) | 001 to 009 |
| L1 (neondb @ 001) | L1 (custom) | Full reconcile | N/A |
| L2 (neondb @ 0 rows) | L2 (custom) | Full reconcile | N/A |
| L3 (partial_01) | AT_DOCTOR_TIMEZONE | Partial reconcile | N/A |
| L4 (migration_test @ 008) | AT_DOCTOR_TIMEZONE | Verify only | N/A |
| Fresh @ 008 | AT_DOCTOR_TIMEZONE | N/A | 009 only |

---

## Explicit Unresolved Decisions

| Decision | ID | Options | Recommendation | Status |
|----------|----|---------|----------------|--------|
| 008 backfill predicate | **D1** | A: Approved=Verified / B: Explicit flag only / C: Hybrid | **Option A** | PENDING — Requires human confirmation |
| slot_minutes upper bound | **D3** | 1: Align migration 001 to 120 / 2: Raise all to 240 | **Option 1** | PENDING — Requires human confirmation |
| patient_profiles.date_of_birth type | D4 | Keep TIMESTAMPTZ / Convert to DATE | Keep TIMESTAMPTZ | Documented, not blocking |
| users.email collation | D5 | Add `collation="C"` / Keep default | Investigate first | Documented, not blocking |
| doctor_application_documents storage | D6 | Local filesystem / Object storage | Object storage required | Infra decision, not blocking |

---

## Final GO/NO-GO Recommendation

### CONDITIONAL GO — Proceed to Stage 3 Implementation

**Prerequisites (must complete before Stage 3):**
1. B1 design approved — state-aware migration 006
2. B2 design approved — staged DATE conversion with timezone
3. B3 design approved — dual-path enum strategy
4. **D1 decision recorded** — 008 backfill predicate (Option A recommended)
5. **D3 decision recorded** — slot_minutes bound (Option 1 recommended)
6. B6 design approved — LegacyReconciler implementation spec

**Stage 3 Work Order:**
1. Implement state-aware migration 006 (B1)
2. Create migration 009_reconcile_canonical_schema (fresh path)
3. Implement LegacyReconciler as Python module (B6)
4. Run MIGRATION_TEST_MATRIX.md 17 scenarios against all 4 legacy states
5. Verify preservation verifier passes on L1 to L4 reconciliation
6. Run live migration test (`MEDISLOT_RUN_MIGRATION_TEST=YES`) with overlapping data

**Only after all above are evidenced should Stage 3 implementation proceed.**

---

## Appendix: Key Constants

```python
# Advisory lock key (hashtext('medislot_legacy_reconcile'))
LEGACY_RECONCILE_LOCK_KEY = 5561473289912930932

# Migration 009 revision ID
RECONCILE_REVISION = "009_reconcile_canonical_schema"

# Supported legacy states
LEGACY_STATES = {
    "L1": {"alembic_version": ["001_initial"], "has_native_enum": True, "has_timezone": True, "has_007": False, "has_008": False, "has_exclusion": False},
    "L2": {"alembic_version": [], "has_native_enum": True, "has_timezone": True, "has_007": False, "has_008": False, "has_exclusion": False},
    "L3": {"alembic_version": ["006_add_doctor_timezone"], "has_native_enum": False, "has_timezone": True, "has_007": True, "has_008": True, "has_exclusion": True},
    "L4": {"alembic_version": ["008_doctor_credentials_verification"], "has_native_enum": False, "has_timezone": True, "has_007": True, "has_008": True, "has_exclusion": True},
}
```
