# POST-TEST REGRESSION AUDIT — MediSlot
**Date:** 2026-12-07
**Auditor:** Read-only regression audit of post-test changes

---

## 1. Verified Changes (Git Diff Summary)

### Files Modified (28 files)
| Category | Files |
|----------|-------|
| **Migrations** | `backend/alembic/versions/001_initial.py` |
| **Models** | `backend/app/models/user.py`, `backend/app/models/appointment.py`, `backend/app/models/base.py` |
| **API Routes** | `backend/app/api/v1/patients/routes.py`, `backend/app/api/v1/admin/routes.py`, `backend/app/api/v1/doctors/routes.py`, `backend/app/api/v1/appointments/routes.py` |
| **Core** | `backend/app/core/dependencies.py`, `backend/app/core/safety.py` |
| **Services** | `backend/app/services/auth_service.py`, `backend/app/services/appointment_service.py` |
| **Schemas** | `backend/app/schemas/appointment.py` |
| **Scripts** | `backend/scripts/detect_migration_state.py`, `backend/scripts/seed_e2e_booking_fixture.py` |
| **Tests** | 13 test files (unit + integration) |
| **Frontend** | `src/pages/auth/AuthPages.tsx` |
| **Documentation** | `audit_findings.md` |

### `git diff --check`: **PASSED** (no whitespace errors)

---

## 2. Enum Storage Consistency Verification

### Current State
| Layer | Role Column Type | Enum Labels | Notes |
|-------|------------------|-------------|-------|
| **SQLAlchemy Model** (`user.py`) | `SAEnum(UserRole, native_enum=False)` → VARCHAR | `PATIENT`, `DOCTOR`, `ADMIN` (uppercase) | `values_callable` uses `member.value` |
| **Migration 001** (`001_initial.py`) | `sa.String(20)` + CHECK constraint | `PATIENT`, `DOCTOR`, `ADMIN` (uppercase) | Fixed from lowercase |
| **Test DB** (`medislot_integration_test`) | `character varying` (VARCHAR) | No native enum exists | `udt_name = 'varchar'` |
| **Legacy DBs** (l1, l2, partial_01) | `character varying` (VARCHAR) | No native enum exists | All VARCHAR with CHECK |
| **Production** (Neon) | Native `public.userrole` | `PATIENT`, `DOCTOR`, `ADMIN` | Confirmed via read-only inspection |

### Critical Finding
**The working-tree model now uses `native_enum=False` (VARCHAR storage) while production uses native `public.userrole` enum.**

- Test databases and migration 001 both use VARCHAR — **consistent with each other**
- Production uses native enum — **inconsistent with migration 001 and test path**
- The ORM mapping (`values_callable=lambda enum_cls: [member.value for member in enum_cls]`) produces uppercase labels matching production enum labels
- **Risk:** Alembic replay from clean state (migration 001) will produce VARCHAR, not native enum. Production schema has native enum. Reconciliation must handle this.

---

## 3. Legacy Database Recognition & Support

### Verified Legacy States (4 databases on port 5434)
| Database | Role Type | Has Native Enum | Has `timezone_name` | Has 007/008 Tables | Has Exclusion Constraint |
|----------|-----------|-----------------|---------------------|---------------------|--------------------------|
| `medislot_legacy_l1` | VARCHAR | No | Yes | No | Yes (`no_overlapping_appointments`) |
| `medislot_legacy_l2` | VARCHAR | No | No | No | No |
| `medislot_partial_01` | VARCHAR | No | Yes | No | Yes |
| `medislot_migration_test` | VARCHAR | No | Yes | Yes | Yes |

### Migration 006 Conflict
- **006_add_doctor_timezone.py** unconditionally adds `timezone_name VARCHAR(50) NOT NULL DEFAULT 'UTC'`
- **Legacy L1, partial_01, migration_test** already have this column (from prior 006 application)
- **Legacy L2** does not have it
- **Result:** Unconditional `ADD COLUMN` fails on 3/4 legacy states

### Recommendation
Migration 006 must be guarded with `IF NOT EXISTS` or conditional logic in the LegacyReconciler. The current unconditional approach **will fail** on existing databases that already applied 006.

---

## 4. Session Expiration Behavior (UTC-Aware Timestamps)

### Database Configuration
- **PostgreSQL port:** 5434 (Docker)
- **Session timezone:** Asia/Calcutta (UTC+5:30) — **not UTC**
- **Column type:** `user_sessions.expires_at` = `timestamp without time zone`

### Timezone Conversion Issue
| Expression | Result Type | Stored Value (in TIMESTAMP WITHOUT TIME ZONE) |
|------------|-------------|-----------------------------------------------|
| `NOW() - INTERVAL '1 hour'` | `timestamptz` | Converted to session TZ (Asia/Calcutta) → **wrong** |
| `(NOW() AT TIME ZONE 'UTC') - INTERVAL '1 hour'` | `timestamp` (naive) | Stored as UTC midnight → **correct** |

### Test Fix Applied
```sql
-- Before (broken):
UPDATE user_sessions SET expires_at = NOW() - INTERVAL '1 hour' ...

-- After (fixed):
UPDATE user_sessions SET expires_at = (NOW() AT TIME ZONE 'UTC') - INTERVAL '1 hour' ...
```

### Dependency Code Behavior
`_utc_datetime()` in `dependencies.py` treats naive timestamps as UTC:
```python
def _utc_datetime(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
```

**This is correct IF and ONLY IF stored values are UTC.** The test fix ensures this.

### Boundary Conditions
| Scenario | Stored expires_at | NOW() | Comparison Result |
|----------|-------------------|-------|-------------------|
| Expired (1hr ago, UTC) | `2026-12-07 06:53` | `2026-12-07 07:53+00` | **Expired** ✓ |
| Expired (1hr ago, no TZ) | `2026-12-07 12:23` | `2026-12-07 07:53+00` | **Not expired** ✗ (false negative) |
| Valid (future) | `2026-12-08 07:53` | `2026-12-07 07:53+00` | **Valid** ✓ |

---

## 5. Integration Test Database Isolation

### Verified: All connections restricted to local PostgreSQL on port 5434
- `TEST_DATABASE_MODE=local` enforced
- `PGDATABASE=medislot_integration_test` (allowed list)
- `PGTEST_LOCAL_PORT=5434` (approved port in `_ALLOWED_LOCAL_TEST_PORTS`)
- `PGTEST_PASS=medislot_test_local` required
- `PGTEST_DISPOSABLE_CONFIRM=YES` required for migration tests

### Safety Module Validation
- `_ALLOWED_PG_DBS = {"medislot_integration_test"}` — only this database allowed for integration tests
- `_ALLOWED_LOCAL_TEST_PORTS = {5433, 5434, 5435}` — port 5434 explicitly approved
- `_get_local_test_port()` reads `PGTEST_LOCAL_PORT` env var, defaults to 5433
- **All integration tests pass with explicit port 5434**

### No Neon/Production Connections
- Confirmed: No `NEON_TEST_DATABASE_URL` or `NEON_TEST_ALLOWED_HOSTS` in test environment
- Remote mode tests skipped unless explicitly configured

---

## 6. Historical Migration Integrity

### Changes to Migration Files
**Only `001_initial.py` modified:**
- Line 39: `sa.CheckConstraint("role IN ('patient', 'doctor', 'admin')", ...)` → `sa.CheckConstraint("role IN ('PATIENT', 'DOCTOR', 'ADMIN')", ...)`

### No Other Migration Files Modified
- `006_add_doctor_timezone.py` — unchanged (still unconditional ADD COLUMN)
- `007_doctor_applications.py` — unchanged
- `008_doctor_credentials_verification.py` — unchanged
- `add_exclusion_constraint.py` — unchanged

### Impact
- Migration 001 now has uppercase CHECK constraint matching enum labels
- **But** migration 001 still creates VARCHAR(20), not native enum
- Migration 006 still unconditionally adds column (will fail on legacy L1/partial_01/migration_test)
- Migration 008 has backfill defect (missing `reviewed_at` check) — unchanged

---

## 7. Test Reproducibility — Exact Commands & Results

### Unit Tests (540 passed)
```bash
cd backend && PGTEST_PASS=medislot_test_local PGDATABASE=medislot_integration_test PGTEST_LOCAL_PORT=5434 python -m pytest tests/unit/ -q
```
**Result:** 540 passed, 10 warnings (deprecation only), 0 failures, 0 errors

### Integration Tests (43 passed, 1 skipped)
```bash
cd backend && PGTEST_PASS=medislot_test_local PGDATABASE=medislot_integration_test PGTEST_LOCAL_PORT=5434 python -m pytest tests/integration/ -q
```
**Result:** 43 passed, 1 skipped (`test_live_migration.py` requires `MEDISLOT_RUN_MIGRATION_TEST=YES`), 21 warnings (deprecation only), 0 failures, 0 errors

### Specific Test Runs
| Test Module | Command | Result |
|-------------|---------|--------|
| Overlap Constraint | `pytest tests/integration/test_overlap_constraint.py -v` | 12 passed |
| Auth Integration | `pytest tests/integration/test_auth_integration.py -v` | 15 passed |
| Session Cookie | `pytest tests/integration/test_session_cookie_auth.py -v` | 13 passed |
| Admin Auth | `pytest tests/integration/test_admin_auth.py -v` | 4 passed |
| Concurrent Booking | `pytest tests/integration/test_concurrent_booking_stress.py -v` | 1 passed |
| Live Migration | `pytest tests/integration/test_live_migration.py -v` | 1 skipped (needs env var) |

---

## 8. Impact on B1–B8 Phase B Workstreams

| Workstream | Status | Impact |
|------------|--------|--------|
| **B1** Migration Equivalence | ⚠️ **Blocked** | Migration 006 unconditional ADD COLUMN fails on 3/4 legacy states; reconciliation not implemented |
| **B2** Asyncpg Date Binding | ✅ **Verified** | Phase A confirmed: asyncpg date → naive midnight → interpreted via session TZ; test suite uses UTC |
| **B3** Enum Fixture Fixes | ✅ **Complete** | All 7 fixture/seed files updated to uppercase enum literals; tests pass |
| **B4** Advisory Lock Semantics | ✅ **Verified** | `pg_advisory_xact_lock` is transaction-scoped (not session); key `5561473289912930932` = hashtext('medislot_legacy_reconcile') |
| **B5** Fingerprint Detection | ✅ **Complete** | `test_fingerprints.py` tests 4 states + edge cases; all passing |
| **B6** Preservation Verification | ⚠️ **Partial** | `test_preservation.py` runs; FK integrity fails because legacy states missing 007/008 tables (expected) |
| **B7** Schema Comparison | ✅ **Complete** | `compare_schemas.py` compares 4 database states; 18 canonical discrepancies documented |
| **B8** Migration Test Matrix | ✅ **Designed** | `MIGRATION_TEST_MATRIX.md` defines 17 scenarios (T-FRESH-01 through T-REC-04) |

---

## 9. Remaining Blockers for Stage 3

| Blocker | Severity | Description |
|---------|----------|-------------|
| **Migration 006 unconditional ADD COLUMN** | 🔴 Critical | Fails on legacy L1, partial_01, migration_test. Must be guarded or handled in LegacyReconciler. |
| **Migration 008 backfill defect** | 🔴 Critical | Missing `reviewed_at` check means already-verified doctors get NULL timestamps. D1 human decision required. |
| **slot_minutes upper bound** | 🟡 Medium | Migration 001: 240; Model: 120. D3 human decision required. |
| **LegacyReconciler not implemented** | 🔴 Critical | Two-path migration design (Alembic for fresh, Reconciler for legacy) exists only in design docs. |
| **Production native enum vs VARCHAR** | 🟡 Medium | Production has `public.userrole`; migration 001 creates VARCHAR. Reconciler must handle. |
| **Appointment date/type mismatch** | 🟡 Medium | DB: `timestamptz`; ORM/Migration 001: naive. Staged conversion design exists but untested. |
| **btree_gist / exclusion constraint absent in production** | 🟡 Medium | Both Neon branches lack extension and constraint. Migration preflight needed. |

---

## 10. Explicit Recommendation

### **STOP — Do Not Proceed to Stage 3**

**Rationale:**
1. **Critical migration defects unresolved:** Migration 006 will fail on existing databases; migration 008 backfill is defective.
2. **Human decisions D1 and D3 pending:** Cannot implement correct reconciliation without these.
3. **LegacyReconciler not built:** Only design documents exist; no executable code.
4. **Production schema drift unaddressed:** Native enum, missing tables/columns, missing exclusion support all require reconciliation logic.
5. **Test suite passing ≠ migration safety:** Current tests run against clean migration_test database, not against legacy states with real data patterns.

### Required Before Stage 3:
1. ✅ Fix migration 006 to be idempotent (`IF NOT EXISTS` or conditional)
2. ✅ Resolve D1 (008 backfill predicate) and D3 (slot_minutes bound)
3. ✅ Implement LegacyReconciler with fingerprint-based routing
4. ✅ Run MIGRATION_TEST_MATRIX.md 17 scenarios against all 4 legacy states
5. ✅ Verify preservation verifier passes on legacy L1 → migration_test reconciliation
6. ✅ Run live migration test (`MEDISLOT_RUN_MIGRATION_TEST=YES`) with overlapping data

**Only after all above are evidenced should Stage 3 begin.**