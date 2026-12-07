Audit of Phase 1 — Backend Authentication Foundation for MediSlot

Scope: All auth routes, service layer, dependencies, middleware, and unit tests.

Key Files Modified/Verified:
- backend/app/api/v1/auth/routes.py — 6 auth endpoints with consistent response schemas
- backend/app/services/auth_service.py — register_patient/login/logout/refresh return dicts with session_token/csrf_token
- backend/app/core/dependencies.py — get_current_user(), require_role(), _require_* wrappers, get_optional_user()
- backend/app/core/middleware.py — CsrfProtectionMiddleware with double-submit cookie pattern
- backend/tests/unit/test_auth_dependencies.py — 14 fully mocked unit tests

Security Assertions Verified:
- Password hashes never exposed in API responses
- Raw session tokens never exposed in JSON (session_token is HttpOnly cookie only)
- No create_all()/drop_all() against shared database
- No Alembic migration commands executed
- No production/Neon connection (tests use localhost)
- Centralized validation via app.core.safety
- Cookie design: session_token=HttpOnly+SameSite=Lax+secure=COOKIE_SECURE; csrf_token=readable+SameSite=Lax

Bugs Fixed:
- routes.py: register_patient_endpoint uses result.get("csrf_token") to avoid KeyError
- routes.py: logout_endpoint extracts token from both Authorization Bearer header AND session_token cookie
- routes.py: refresh_token_endpoint sources token from JSON body first, then cookie
- middleware.py: settings=get_settings() moved inside dispatch() to fix NameError at module load
- dependencies.py: require_role() uses required_role.value in detail string (was using enum object)
- dependencies.py: _require_patient/_require_doctor/_require_admin wrappers added for Depends() compatibility

All 14 unit tests pass. No database writes, no migrations, no integration tests executed.

## Follow-up stabilization audit — 2026-12-06

### Confirmed findings

- **Release blocker — role schema contract differs:** the working-tree `User.role`
  mapping uses native PostgreSQL enum `userrole` with uppercase labels, while
  `backend/alembic/versions/001_initial.py` creates a lowercase `VARCHAR(20)`
  column. The ORM mapping is a pre-existing, uncommitted edit. A disposable
  PostgreSQL 18 check verified enum labels, ORM insertion/retrieval/filtering,
  patient registration/login, and lowercase API role serialization against a
  schema created from model metadata. This does **not** validate the Alembic
  migration path or production schema reconciliation.
- **Reported production drift remains unverified:** the supplied audit notes
  describe an existing `doctor_profiles.timezone_name`, timezone-aware
  appointment date columns, missing doctor-application tables, and absent
  appointment exclusion support. These points were subsequently verified in
  the read-only Neon comparison below.
- **Fixed — frontend type-check failure:** removed unused `password` and
  `confirmPassword` state from the doctor application form. The API submits no
  password at application time; the doctor sets one after approval.

### Validation performed

- Backend unit tests: **536 passed**, 10 deprecation warnings.
- Ruff lint and format checks: passed; 76 files formatted.
- Disposable PostgreSQL enum/auth flow check: passed.
- Frontend tests: **5 passed**.
- Vite production build and `tsc --noEmit`: passed after the form fix.
- `git diff --check`: passed.

### Not completed / release gates

- Migration tests, PostgreSQL integration/concurrency tests, full E2E journeys,
  and complete frontend/security/configuration review were not run.
- The production/test database inspection was read-only; no migration or
  deployment was performed.
- A production migration remains blocked until reconciliation is tested
  against a suitably isolated representative PostgreSQL copy with existing
  data preserved and a rollback/recovery plan.

## Read-only production / test schema comparison

### Identity and scope

Branch identity was confirmed independently through Neon project and branch
metadata, not inferred from a connection URL:

- Project: `Medislot` (`icy-snow-97580105`).
- Production: default branch `production`
  (`br-wandering-pond-ao067gcq`).
- Comparison branch: `schema-repair-test`
  (`br-frosty-art-aor8rz93`), whose parent is
  `schema-repair-backup-dec05` (`br-ancient-recipe-aoinwn82`), whose parent is
  the production branch.
- Both inspected databases are `neondb`, PostgreSQL `18.7`; current schema is
  `public`, search path is `"$user", public`, and session timezone is `GMT`.
- `alembic_version`: production contains `001_initial`; the test branch table
  exists but contains no rows.
- The SQL inspection sessions reported `transaction_read_only=off` and
  `default_transaction_read_only=off` on both branches. The connection was not
  server-enforced read-only. Every submitted SQL statement in this phase was a
  `SELECT`; no writes, migrations, tests, or seed scripts were run against
  either Neon branch.

**Important isolation finding:** `schema-repair-test` is not a clean or
sanitized disposable database. Its core application row counts and catalog
definitions match production. Treat it as a production-data clone; do not use
it for write testing without explicit privacy/isolation approval.

### Production versus test branch

Both branches have the same nine application tables:
`users`, `patient_profiles`, `doctor_profiles`, `admin_profiles`,
`user_sessions`, `saved_doctors`, `doctor_invitations`, `appointments`, and
`alembic_version`. Both lack `doctor_applications` and
`doctor_application_documents`.

The inspected columns (ordinal order, PostgreSQL type, nullability, defaults,
identity/generated properties), enums, constraints, indexes, and extensions
are structurally identical between the two branches. Both have the native
`public.userrole` enum with labels in order `PATIENT`, `DOCTOR`, `ADMIN`.
`btree_gist` is absent; only `plpgsql` is installed.

| Table | Production rows | Test rows |
|---|---:|---:|
| `users` | 23 | 23 |
| `patient_profiles` | 15 | 15 |
| `doctor_profiles` | 8 | 8 |
| `admin_profiles` | 0 | 0 |
| `user_sessions` | 16 | 16 |
| `saved_doctors` | 0 | 0 |
| `doctor_invitations` | 0 | 0 |
| `appointments` | 0 | 0 |
| `alembic_version` | 1 | 0 |

Counts are a point-in-time comparison, not proof that the test branch is
sanitized. No personal fields, credentials, tokens, documents, or row contents
were retrieved.

Constraints on each branch: 9 primary keys, 9 foreign keys, 5 unique
constraints, no check constraints, and no exclusion constraints. There are 45
indexes on each; all are valid and ready, and none is partial or expression
based. The catalog definitions match between branches. Some profile
`user_id` columns have both a unique constraint and a separate ordinary index,
duplicating index work. Exact-slot uniqueness exists, but there is no
`no_overlapping_appointments` constraint. All inspected columns have no
identity or generated properties. Base created/updated timestamps are
`timestamp with time zone` with `now()` defaults.

#### Database scope clarification

The saved `describe_branch` tree is correctly identified as
`schema-repair-test`, but the tree does not identify a database. Its entries
`ix_appointments_active_slots`, `ix_users_email_lower`, and
`no_overlapping_appointments` correspond to `medislot_integration_test`, not
`neondb`. Database-specific read-only catalog queries now confirm:

- `neondb` on both production and `schema-repair-test`: 45 indexes, no partial
  or expression indexes, no exclusion constraints, and only `plpgsql`.
- `medislot_integration_test` on both branches: 41 indexes,
  `btree_gist` plus `plpgsql`, the partial active-slot index, the
  `lower(email)` expression index, and the `no_overlapping_appointments`
  exclusion constraint.

The previous `neondb` comparison is therefore consistent; the tree was
database-ambiguous and must not be used as evidence for `neondb`.

### ORM and migration comparison

The current working-tree SQLAlchemy/SQLModel metadata agrees with the observed
branch schema for the native uppercase `userrole` mapping. The current model
maps enum member names to PostgreSQL labels and keeps the lowercase role value
at the API boundary.

Confirmed differences and risks:

1. **Native role enum versus revision 001 string — confirmed.** Production and
   test use `users.role public.userrole` (`PATIENT`, `DOCTOR`, `ADMIN`).
   `001_initial.py` creates lowercase `VARCHAR(20)` plus a lowercase check
   constraint. The current ORM agrees with the database, not with revision
   001. Replaying `001` on the test branch would collide with existing tables;
   treating it as the schema specification would also lose the native enum
   contract.
2. **Appointment date columns — confirmed ORM/runtime mismatch.** Both
   branches store `appointments.date` and `previous_slot_date` as
   `timestamp with time zone`; the ORM and revision 001 declare them
   timezone-naive. `starts_at` and `ends_at` are timezone-aware in the
   database, ORM, and revision 001. The service constructs a naive midnight
   for the selected calendar date and assigns `apt.date` back to
   `previous_slot_date`; the aware/naive mismatch can break booking or
   rescheduling and can shift calendar-day interpretation. There are currently
   no appointment rows, but this is not evidence that the code path is safe.
3. **Other timestamps — confirmed migration mismatch.** The inspected
   created/updated and relevant expiry, login, patient date-of-birth,
   registration, and invitation timestamps are timezone-aware in both the
   database and runtime ORM metadata. Revision 001 creates many of these as
   timezone-naive. In particular, runtime inspection resolves
   `PatientProfile.date_of_birth` to SQLModel's timezone-aware `UTCDateTime`,
   despite the unusual `sa_column=DateTime(timezone=False)` source argument;
   the registration service also supplies UTC-aware midnight. Both database
   sessions reporting `GMT` does not make naive and aware types or their
   semantics equivalent. The 15 existing patient rows require explicit
   calendar-date/instant preservation tests before any conversion.
4. **Doctor timezone field — confirmed migration conflict.**
   `doctor_profiles.timezone_name` already exists on both branches, is
   non-null, and has no database default. Current ORM metadata is unbounded
   `VARCHAR` with a Python-side `UTC` default and no server default.
   `006_add_doctor_timezone.py` unconditionally adds `VARCHAR(50) NOT NULL
   DEFAULT 'UTC'`. Against either observed branch, the unconditional add fails;
   even a naïve “column exists” skip would leave its declared length/default
   contract unresolved.
5. **Application and verification schema — confirmed missing tables/columns.**
   The ORM and revisions 007/008 describe `doctor_applications`,
   `doctor_application_documents`, and
   `doctor_profiles.credentials_verified`,
   `credentials_verified_at`, and `credentials_verified_by`. None exists in
   either database. Application or doctor-booking code that queries these
   structures can fail with missing-relation/column errors. Existing doctors
   must remain unverified unless an attributable administrator verification
   record exists; no such evidence can be inferred from account activation.
6. **Exclusion support — confirmed absent.** `btree_gist` and
   `no_overlapping_appointments` are absent on both branches. The exclusion
   migration includes a preflight for overlapping active intervals and
   installs the extension before adding the constraint. The current appointment
   count is zero, but preflight must be repeated immediately before a future
   change and concurrent booking writes must be controlled.
7. **Migration-created checks/indexes — confirmed drift.** Revision 001
   declares check constraints and index definitions that are absent or differ
   in the observed catalog. Existing primary/unique enforcement and some
   ordinary profile indexes overlap. A replay or a non-catalog-aware
   reconciliation may fail on duplicate object names or add redundant indexes.
8. **Alembic state — confirmed divergence.** Production records only
   `001_initial` despite the additional native enum/timezone structures and
   missing exclusion/application/verification structures. The test branch has
   an empty version table despite already containing all nine tables. Neither
   version state alone describes the actual schema. A normal `upgrade` from
   the test branch would start at base and try to create existing objects; an
   upgrade from production is expected to encounter the existing timezone
   column at revision 006 after earlier pending revisions. Do not run either.

The complete migration chain is:
`001_initial` → `add_exclusion_constraint` → `006_add_doctor_timezone` →
`007_doctor_applications` → `008_doctor_credentials_verification`.
Revision 008 has a fail-closed false default and only backfills verification
from an explicit reviewed application record. Its documented downgrade loses
`activated_at` and removes the profile-level verification decision; rollback
can regress bookability.

The migration-state diagnostic `backend/scripts/detect_migration_state.py`
uses the centralized local/test database safety guard and is not configured
as a Neon production inspector. `backend/app/db/migration_precheck.py` builds
the read-only overlap count/diagnostic queries for the exclusion migration; it
does not reconcile arbitrary schema drift.

### Confirmed risks ranked by severity

- **Critical — migration execution may fail after partial progress.** The
  production revision row does not match the full schema; revision 006 attempts
  to add an existing column. The test version table is empty while its tables
  exist. A routine `upgrade head` is unsafe on either branch.
- **High — runtime failures / unbookable doctors.** Application tables and
  credential-verification columns expected by current code are absent.
- **High — appointment correctness.** The model binds calendar-date fields as
  naive while the database returns/stores timezone-aware values; booking and
  rescheduling need an explicit, tested contract.
- **High — unsafe interpretation during timestamp reconciliation.** Revision
  001's naive timestamp definitions conflict with the production
  `timestamptz` schema and populated patient profiles. A mass cast can shift
  instants or calendar dates if assumptions about historical values are wrong.
- **High — appointment overlap remains database-unprotected.** Application
  checks alone do not provide a concurrency guarantee; the extension and
  exclusion constraint are absent.
- **Moderate — fresh-install drift and redundant indexes.** Revision 001 does
  not produce the current native enum/timestamp/catalog contract, and naïve
  index creation may duplicate existing enforcement or fail.

### Proposed reconciliation sequence (design only; not executable)

#### A. Required code changes

- Make the ORM's role enum name, labels, and API conversion explicit and
  test them against PostgreSQL's native uppercase enum.
- Decide and document whether appointment `date` fields represent a clinic
  calendar `DATE` or a UTC-midnight instant. Align model, serialization,
  booking, and rescheduling code with that single contract; retain UTC-aware
  `starts_at`/`ends_at` for interval logic.
- Align timestamp metadata with the approved database contract. Keep actual
  instants timezone-aware; do not change patient birth-date or appointment
  calendar semantics implicitly.
- Align `timezone_name` type and default policy between model and schema.
  Database-side defaults versus Python-side defaults must be an explicit
  choice.
- Ensure application code handles absent/unverified doctors fail-closed until
  verification columns and attributable review records exist.

#### B. Required migration changes

- Preserve the existing migration files and first inventory every deployed
  environment's revision and schema. Do not edit an already-applied
  historical revision or use `stamp` as a substitute for schema verification.
- Design a catalog-aware compatibility/adoption path for databases whose
  actual objects predate or diverge from their Alembic row. It must validate
  each existing object's type, nullability, default, constraints, indexes,
  and enum labels before recording progress. If a pending historical revision
  must be made compatible (notably 006), first prove it has not been applied
  in any environment; otherwise use a forward/branch-compatible migration
  design rather than silently rewriting history.
- For a fresh install, require the complete approved migration path to produce
  one canonical schema matching ORM metadata. Correct the migration graph or
  add a verified normalization path so fresh installs do not retain the
  revision-001 timestamp/enum mismatch.
- Preserve `userrole` and its data. Do not cast it to text/lowercase or drop
  and recreate the type; map existing uppercase labels explicitly and only
  add labels through a separately reviewed, PostgreSQL-compatible step if
  required.
- For the pre-existing timezone column, validate and preserve its values,
  settle the VARCHAR limit/default contract, and only add or alter it when
  inspection proves the operation is needed.
- Add doctor application tables and credential fields only after resolving
  table/column presence. Default every profile to unverified. Backfill
  `true` only from a linked application with an explicit reviewer and review
  timestamp; do not infer verification from role, activation, or existing
  profile presence.
- Resolve timestamp meaning before conversion. Use explicit timezone
  expressions only after proving the source convention; preserve existing
  instants and calendar dates. Do not treat GMT session output as proof of
  source semantics.
- Before adding the exclusion constraint, take a fresh overlap count,
  resolve conflicts without deleting bookings, coordinate/lock concurrent
  booking writes, verify `btree_gist`, then add and validate the constraint.
  Compare index definitions before creating anything; avoid duplicate
  constraint-backed and standalone indexes.

#### C. Required disposable-database tests

- Use a newly provisioned, access-controlled, sanitized disposable database;
  do not write to the current `schema-repair-test` clone.
- Test both a fresh database from empty and an anonymized schema/data fixture
  matching the observed production shape. Exercise all supported starting
  revision states without using production credentials.
- Before and after each test migration, compare per-table row counts,
  primary/foreign/unique constraints, enum labels/order, defaults, nullability,
  timestamp types, indexes and predicates, extension presence, and Alembic
  rows. Require unchanged user/doctor counts and zero unexplained row changes.
- Test booking, rescheduling, UTC/local-date boundaries, overlapping and
  adjacent intervals, simultaneous booking attempts, role reads/writes, and
  fail-closed doctor verification.
- Require zero unresolved duplicate normalized registrations, zero
  overlapping active appointments, all intended indexes valid/ready, all
  constraints validated, and ORM metadata/catalog parity before acceptance.
- Rehearse restore and downgrade limitations from a backup; do not treat
  successful `upgrade` alone as acceptance.

#### D. Production operations requiring explicit human approval

- Approve the exact production branch/database and a maintenance window;
  verify the project/branch identity again through Neon control-plane
  metadata immediately before any operation.
- Approve a current backup/PITR recovery point, access controls, sanitized
  test-data policy, and a tested restore procedure.
- Review the migration SQL, lock duration, write coordination, data-count
  checks, observability, abort thresholds, and rollback limitations.
- Authorize each production schema write explicitly. No production operation
  is authorized by this read-only report.

### Read-only SQL evidence

The following are representative forms of the `SELECT` catalog and count
queries used on each independently confirmed branch. They return schema
metadata or counts only; no personal values are selected.

```sql
SELECT current_database(), current_setting('server_version'),
       current_schema(), current_setting('search_path'),
       current_setting('TimeZone'),
       current_setting('transaction_read_only'),
       current_setting('default_transaction_read_only');

SELECT table_name, ordinal_position, column_name, data_type, udt_name,
       is_nullable, column_default, is_identity, is_generated
FROM information_schema.columns
WHERE table_schema = 'public'
ORDER BY table_name, ordinal_position;

SELECT t.typname, e.enumlabel, e.enumsortorder
FROM pg_type AS t
JOIN pg_enum AS e ON e.enumtypid = t.oid
JOIN pg_namespace AS n ON n.oid = t.typnamespace
WHERE n.nspname = 'public'
ORDER BY t.typname, e.enumsortorder;

SELECT c.relname AS table_name, con.conname, con.contype,
       con.convalidated, pg_get_constraintdef(con.oid)
FROM pg_constraint AS con
JOIN pg_class AS c ON c.oid = con.conrelid
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
ORDER BY c.relname, con.conname;

SELECT t.relname AS table_name, i.relname AS index_name,
       pg_get_indexdef(i.oid), x.indisunique, x.indisvalid, x.indisready,
       pg_get_expr(x.indpred, x.indrelid) AS predicate
FROM pg_index AS x
JOIN pg_class AS t ON t.oid = x.indrelid
JOIN pg_class AS i ON i.oid = x.indexrelid
JOIN pg_namespace AS n ON n.oid = t.relnamespace
WHERE n.nspname = 'public'
ORDER BY t.relname, i.relname;

SELECT extname, extversion FROM pg_extension ORDER BY extname;
SELECT version_num FROM alembic_version;
```

Table counts were obtained with `SELECT count(*)` for the named tables. Counts
for absent application tables were not queried. These representative queries
are provided for reproducibility; branch identity was established separately
through Neon metadata, not by SQL URL.

### Unresolved questions and blockers

- Confirm the intended semantic type for appointment `date` and
  `previous_slot_date` (clinic-local calendar date versus UTC-midnight
  instant), including API behavior around timezone boundaries.
- Confirm which other environments have applied revisions 002/006/007/008;
  production's single row is not a global migration-history inventory.
- Confirm whether the production branch's role enum, timezone field, indexes,
  and timestamp conventions were created manually or by another deployment
  path; the inspected catalog cannot establish authorship.
- Decide the canonical database default/length for `timezone_name` and the
  target timestamp contract for fresh installs.
- Determine how application-document storage and retention should be handled
  before a migration creates `doctor_application_documents`.
- Establish an approved sanitized test environment and explicit production
  recovery/maintenance approvals before migration design becomes execution.

**COMPARISON COMPLETE — READY FOR ISOLATED MIGRATION DESIGN**

## Phase 2 — Isolated synthetic PostgreSQL migration testing

### Scope and isolation

All migration and ORM behavior tests in this phase used two newly created
PostgreSQL 18.7 Docker containers published only on loopback:

- `medislot-p2-fresh-20261206` at `127.0.0.1:5434`
- `medislot-p2-legacy-20261206` at `127.0.0.1:5435`

Both contained a local database named `medislot_migration_test`. The existing
container on port 5433 was left untouched. Migration and ORM connections were
constructed through the centralized safety helpers with
`TEST_DATABASE_MODE=local`, the selected allowlisted `PGTEST_LOCAL_PORT`, and
`PGTEST_DISPOSABLE_CONFIRM=YES`; no URL or credential was printed. The legacy
fixture started with zero rows and received synthetic-only records. No
production, backup, or `schema-repair-test` database was written, migrated, or
used by the tests. The only Neon calls after Phase 1 were database-specific
`SELECT` catalog checks to resolve the tree scope above. After testing, the two
named containers were stopped and no longer appeared in `docker ps -a`; the
existing port-5433 container remained running.

### Synthetic databases and baseline results

**Fresh-install database:** started empty and successfully ran the existing
chain to `008_doctor_credentials_verification`. It contained the 11 expected
application/version tables, `btree_gist`, and the appointment exclusion
constraint. This proves the current chain can complete on an empty database;
it does not prove that the result matches current ORM metadata.

**Legacy-production-shaped database:** started from local revision
`001_initial`, then a local-only DDL fixture transformation represented the
recorded `neondb` shape: nine tables including `alembic_version`; native
`public.userrole` labels `PATIENT`, `DOCTOR`, `ADMIN`; existing non-null
`doctor_profiles.timezone_name` with no database default; timezone-aware
appointment date columns and other observed timestamps; 9 primary keys, 9
foreign keys, 5 unique constraints, 45 valid indexes, and no check or
exclusion constraints; only `plpgsql`; no doctor application tables or
credential-verification fields; and the version row `001_initial`.

The synthetic schema check returned zero application rows before records were
inserted. ORM tests then created only synthetic users, profiles, sessions, and
one appointment. The legacy schema fixture was built locally from the
migration baseline and the recorded catalog differences; it did not copy or
read production row contents. A final local catalog check confirmed the legacy
fixture had 45 valid/ready indexes, no partial or expression indexes, no
unvalidated/check/exclusion constraints, `timezone_name` as non-null unbounded
`VARCHAR` with no database default, and the uppercase native enum labels. Its
26 timestamp columns were all timezone-aware, matching the recorded
`neondb` catalog.

### ORM compatibility results

- **Native role enum on legacy shape — passed.** ORM inserts for `PATIENT`,
  `DOCTOR`, and `ADMIN`, role filtering, and authorization checks worked.
  Patient registration and login both returned lowercase API role `patient`.
- **Patient profile — passed.** Registration, login, and ORM retrieval worked;
  the retrieved date of birth was timezone-aware.
- **Appointment retrieval — partially passed with a confirmed semantic risk.**
  The ORM retrieved the appointment and its UTC interval. A synthetic
  `appointments.date` written as `2026-03-08 00:00:00+05:30` was returned as
  `2026-03-07 18:30:00+00:00`; `previous_slot_date` shifted the same way.
  PostgreSQL preserved the instant, but the model declares these columns
  timezone-naive and the product meaning (clinic calendar date versus instant)
  remains unresolved.
- **Doctor profile retrieval — expected failure on the legacy shape.** Current
  ORM selection includes `credentials_verified`; that column is absent before
  revision 008. PostgreSQL returned undefined-column SQLSTATE `42703`.
- **Fresh-install role mapping — failed.** The current ORM attempted a native
  enum insert against the fresh migration schema and PostgreSQL returned
  undefined-type SQLSTATE `42704` (`userrole` does not exist). Revision 001
  creates lowercase `VARCHAR(20)` plus a lowercase check, while the current
  ORM requires native uppercase `userrole`.

An initial local fixture attempt used a synthetic user ID where the appointment
foreign key requires a patient-profile ID. PostgreSQL rejected that fixture
insert; the appointment transaction rolled back. The fixture was corrected to
use the profile ID before recording the ORM results above.

### Migration and constraint test results

- A fresh empty database reached revision
  `008_doctor_credentials_verification`; the existing opt-in live exclusion
  migration test passed (`1 passed`). It created synthetic overlapping
  appointments, observed the migration preflight reject the overlap, cleaned
  up, and restored the database to head.
- On the fresh schema, an isolated SQL transaction confirmed that the
  exclusion constraint rejects overlapping active intervals, accepts adjacent
  half-open intervals, and permits an overlapping cancelled interval. The
  transaction was rolled back.
- The legacy-shaped database was at `001_initial` with `timezone_name`
  already present. A guarded local `alembic upgrade head` failed at revision
  `006_add_doctor_timezone` with `DuplicateColumnError`. PostgreSQL rolled
  back the earlier pending extension/constraint DDL in the same migration
  transaction. Before and after the failed upgrade, the synthetic row counts
  were unchanged (6 users: 2 per role; 2 patient profiles; 1 doctor profile;
  1 appointment; 4 sessions), the user-ID/role digest was identical, appointment
  instants were unchanged, the version remained `001_initial`, and neither
  `btree_gist` nor the exclusion constraint was left installed.
- On the fresh database, revision 008 backfilled a doctor as verified when its
  linked application had `credentials_verified=true`, a reviewer, and a review
  timestamp. It left doctors unverified when no reviewer was present or no
  application existed. An edge case exposed a policy gap: a linked application
  with a reviewer but a NULL `credentials_reviewed_at` still marked the doctor
  verified while leaving `credentials_verified_at` NULL. The future
  reconciliation must require a complete, attributable verification record
  if a review timestamp is part of the approval policy.
- A read-only Alembic `MigrationContext` comparison of fresh schema to current
  `SQLModel.metadata` found **60 differences**, including role type, timestamp
  types/defaults, checks, indexes, and model-only structures. No autogenerate
  migration was created.
- After cleanup of the fresh-database verification fixtures, a read-only check
  confirmed zero users, revision `008_doctor_credentials_verification`,
  `btree_gist`, the exclusion constraint, and 54 indexes.

### Exact local commands and safeguards

The relevant local invocations were:

```text
# From the repository root:
docker ps --format "{{.Names}} {{.Ports}}"
docker stop medislot-p2-fresh-20261206 medislot-p2-legacy-20261206
docker ps -a --filter name=medislot-p2-fresh-20261206 --filter name=medislot-p2-legacy-20261206 --format "{{.Names}} {{.Status}} {{.Ports}}"
.\backend\.venv\Scripts\ruff.exe check backend\app\core\safety.py backend\scripts\detect_migration_state.py backend\tests\db_safety.py backend\tests\integration\test_live_migration.py backend\tests\unit\test_alembic_env.py backend\tests\unit\test_db_safety.py

# From backend:
docker exec -i medislot-p2-legacy-20261206 psql -v ON_ERROR_STOP=1 -U postgres -d medislot_migration_test
.\.venv\Scripts\python.exe -m pytest tests/integration/test_live_migration.py -q
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest tests/unit/test_db_safety.py tests/unit/test_alembic_env.py -q
```

For Alembic and ORM commands, the environment selected only `local` mode,
database `medislot_migration_test`, and port 5434 or 5435; Alembic test mode
used the approved migration URL builder rather than `DATABASE_URL` or
`MIGRATION_DATABASE_URL`. The legacy `upgrade head` invocation was expected to
fail at the existing timezone column. The SQL fixture/constraint commands were
sent only through `docker exec` to the named loopback containers. The focused
safety/Alembic environment tests passed (**191 passed**) and Ruff passed for
the modified Python files. No migration file was created and no historical
migration was edited.

### Confirmed risks and severity after isolated tests

1. **Critical — current fresh schema is not ORM-compatible.** The fresh chain
   creates a string role column, but current ORM insertion requires native
   `userrole`; this fails at runtime with SQLSTATE `42704`.
2. **Critical — current chain cannot upgrade the observed legacy shape.**
   Revision 006 unconditionally adds a column that already exists. The local
   reproduction failed exactly there. The test branch’s `neondb` remains
   production-like and is not a migration target.
3. **High — appointment calendar semantics are undefined.** The timezone-aware
   database value round-trips as a different UTC calendar date while the ORM
   declares the field naive. Booking/rescheduling behavior needs a product
   contract and boundary tests before conversion or code changes.
4. **High — legacy doctor queries require not-yet-present fields.** ORM
   retrieval fails until credential-verification columns are installed.
5. **High — verification backfill can omit its audit timestamp.** Revision 008
   requires a reviewer ID but does not require `credentials_reviewed_at` before
   marking a profile verified.
6. **High — actual schema state and Alembic state are not interchangeable.**
   Production records `001_initial` while its actual schema already differs;
   the test branch has an empty version table despite having application
   tables. Neither condition is safe to resolve by blindly stamping.
7. **Moderate — substantial fresh-schema drift.** The read-only metadata
   comparison found 60 differences. Some include redundant or differently
   named indexes, checks, server defaults, and timestamp types.
8. **Operational blocker — Neon query sessions were not server-enforced
   read-only.** Their `transaction_read_only` settings were `off`; this phase
   submitted only SELECTs. No future writes are authorized by this report.

### Proposed reconciliation plan — design only

#### A. Required code changes

- Select one canonical role contract for fresh and existing databases.
  Preserve the existing uppercase native enum and its data when that is the
  approved contract; make the mapping and API lowercase conversion explicit.
- Define whether appointment `date` and `previous_slot_date` are clinic-local
  calendar values or instants. Align model, service, serialization, and
  rescheduling logic, retaining aware UTC `starts_at`/`ends_at` for interval
  enforcement.
- Align `timezone_name` length/default metadata with the catalog. Decide
  explicitly between the observed unbounded `VARCHAR`/no server default and
  application-side defaults.
- Keep doctors unbookable until verification fields are available and a
  complete attributable decision exists. If review time is required, require
  both reviewer and timestamp in the backfill predicate.

#### B. Required migration changes

- Leave already-deployed historical files unchanged until every deployed
  environment’s revision and schema have been inventoried. The tested
  linear path is unsuitable for both empty installs and the observed legacy
  shape.
- Design a separate, forward-only, catalog-validated reconciliation path for
  known legacy states, plus a canonical fresh-install path. It must inspect
  each object’s type, nullability, default, enum labels, constraints, and
  index definitions before acting. It must not skip an object merely because
  its name exists.
- Preserve `userrole` and existing role values. Never drop/recreate the enum
  or cast existing roles through lowercase text without a separately reviewed
  data-preservation procedure.
- Treat the pre-existing timezone column and indexes as validated existing
  objects; do not duplicate or unconditionally add them. Create missing
  application tables and credential fields only after catalog checks.
- Add credential fields with a fail-closed false default. Backfill true only
  from explicit linked verification evidence and preserve reviewer/timestamp
  attribution.
- Resolve timestamp meaning before any type conversion. For existing values,
  require a documented source timezone and round-trip tests; do not infer
  semantics from GMT/UTC session output.
- Preflight appointment overlaps immediately before installing
  `btree_gist` and the exclusion constraint. Resolve conflicts without
  deleting bookings, coordinate concurrent booking writes, and compare
  indexes/constraints before creation.
- Let a successful, verified migration write its own Alembic revision.
  Version advancement must occur only after all object and data checks pass;
  do not use `stamp` as a replacement for reconciliation.

#### C. Required disposable-database tests and acceptance criteria

- Test a clean install and each explicitly supported legacy starting state
  using fresh local PostgreSQL databases with synthetic data only.
- Compare schema, extension, enum order, constraints, indexes, defaults,
  timestamp types, and Alembic rows before and after. Require unchanged
  synthetic IDs/roles and expected row counts, with no unexplained data
  changes.
- Prove role insert/filter/auth/serialization, doctor retrieval, registration
  and login, appointment date semantics, credential verification fail-closed
  behavior, overlap rejection, adjacent interval acceptance, cancelled
  interval handling, and concurrency behavior.
- Exercise both successful and blocked migrations. Require a second run of
  the proposed reconciler to create no duplicate tables, columns, indexes, or
  constraints. Verify the recorded revision matches the resulting schema.
- Rehearse restore and downgrade limitations. The existing chain’s
  successful fresh upgrade alone is not acceptance.

The current tests do **not** prove reconciliation idempotence: no new
reconciliation mechanism was created or run in this phase.

#### D. Production operations requiring explicit human approval

- Reconfirm exact production project/branch/database identity through Neon
  control-plane metadata immediately before any proposed write.
- Approve a current recovery point, backup/restore rehearsal, maintenance
  window, write coordination, lock-duration estimate, monitoring, abort
  thresholds, and exact migration plan.
- Review sanitized-test evidence and data-retention requirements. Authorize
  each production schema write explicitly; this report grants no authorization.

### Rollback limitations and remaining blockers

The existing revision 008 downgrade removes profile-level verification
decisions and `activated_at`; bookability can regress and `activated_at` cannot
be reconstructed. Revision 007 refuses to drop non-empty application tables,
but a downgrade can delete application metadata after data is removed, and
private uploaded documents are outside database rollback. Timestamp
reinterpretation or conversion may be lossy without a verified source-time
policy and a recoverable copy. Prefer a forward corrective migration after
review over an untested downgrade.

Unresolved: appointment calendar-date semantics; the revision states in every
deployed environment; the timestamp conversion policy; whether verification
requires both reviewer and timestamp; and the catalog-aware fresh/legacy
migration architecture. No migration has been proposed for execution or
created, no Neon writes or deployment occurred, and no commit was made.

## Phase 2B — Read-only blocker diagnosis

### Scope and evidence availability

This diagnosis inspected the repository and the recorded Phase 2 synthetic
PostgreSQL results only. It opened no database connection, ran no Alembic
command, and made no change to application or migration files. The two
Phase 2 containers had already been stopped and were absent from Docker; this
phase did not recreate them. Their historical targets were the fresh database
`medislot_migration_test` at `127.0.0.1:5434` and the legacy-shaped database
with the same database name at `127.0.0.1:5435`. No Neon target was used.

The prior audit and saved command output retain the SQLSTATEs and exception
summary but do not retain the complete ORM or Alembic traceback, the exact
ORM test/script name, or the original wire SQL and bind parameters. A search
of the available saved outputs found no full traceback. The legacy container
is no longer available, and rerunning `alembic upgrade`, `downgrade`, or
`stamp` is prohibited for this diagnosis. These unavailable details are
identified as such below rather than reconstructed as if they were captured.

### A. Fresh-install role mismatch

#### Verified evidence and root cause

- Offline SQLAlchemy metadata inspection of `User.__table__.c.role` returned
  `Enum`, name `userrole`, `native_enum=True`, database labels
  `PATIENT`, `DOCTOR`, `ADMIN`; Python enum values are `patient`, `doctor`,
  `admin`. The model sets `values_callable` to each enum member's `.name`.
- The prior read-only catalog comparison and local synthetic fixture both
  show the existing database form is PostgreSQL `USER-DEFINED public.userrole`
  with ordered labels `PATIENT`, `DOCTOR`, `ADMIN`.
- Revision `001_initial` instead creates `users.role VARCHAR(20)` with a
  check allowing lowercase `patient`, `doctor`, `admin`. It creates no
  PostgreSQL type named `userrole`.
- The previous fresh-database ORM insert failed with PostgreSQL SQLSTATE
  `42704` because the native enum type `userrole` was absent. An offline
  SQLAlchemy asyncpg-dialect compilation of a synthetic `PATIENT` insert
  rendered:

  ```sql
  INSERT INTO users (created_at, updated_at, id, email, password_hash, role, is_active)
  VALUES ($1::TIMESTAMP WITH TIME ZONE, $2::TIMESTAMP WITH TIME ZONE, $3::UUID,
          $4::VARCHAR, $5::VARCHAR, $6::userrole, $7::BOOLEAN)
  ```

  This is a local offline compilation, not a captured statement from the
  failed database request. The persisted evidence does not establish the
  exact driver wrapper or full traceback.
- No checked-in test specifically named for this failed ORM role insert was
  found. The prior finding came from an ORM compatibility insertion, not a
  recorded pytest failure. The checked-in
  `test_actual_migration_rejects_overlaps_and_recovers` is an overlap test and
  passed; it is not the role-mismatch test.

Authentication/API behavior supports the existing native-enum mapping:
`UserRole` retains lowercase Python values; `_normalized_role()` serializes
the enum `.value` as lowercase for API responses; authentication and
authorization compare `User.role` with `UserRole` members; ORM role filters
also use those members. The upper-case PostgreSQL labels are storage values,
not the API representation. The prior production comparison counted 23 user
rows without retrieving personal fields, and the synthetic legacy test
successfully inserted/read all three roles and exercised lowercase API
serialization.

#### Viable designs

1. **Canonical native PostgreSQL enum (recommended proposal).** Preserve
   `public.userrole` and its uppercase labels as the database contract. For
   fresh installs, introduce a forward, catalog-validated transition from
   the legacy lowercase `VARCHAR` to the native enum: reject unknown role
   strings, map only the three known values, preserve user IDs and semantic
   roles, and verify labels/order before recording the new revision. For
   already-native databases, validate and adopt the type without dropping or
   recreating it. This matches production and current ORM behavior, but the
   data conversion and table lock require synthetic tests and explicit
   operational review. Do not edit `001_initial` unless every deployed
   environment proves it has never been applied.
2. **Canonical lowercase `VARCHAR` plus check constraint.** Change the ORM
   database mapping so it binds lowercase strings rather than native enum
   values, while preserving the `UserRole` API abstraction and current
   lowercase serialization. Convert existing native-enum values to lowercase
   strings only after validating the exact enum labels and role values; retain
   a check constraint and verify every auth/filtering path. This avoids
   native-enum lifecycle concerns for fresh databases, but requires a
   production data/type conversion and coordinated ORM deployment. Mixed
   application versions may disagree on enum-vs-string binds, and dropping
   the enum is unsafe until no dependent column or object uses it.

**Recommendation — proposal requiring review:** adopt the native enum as the
canonical contract because it is already present in production and is the
current ORM contract. Leave applied historical revisions unchanged. First
inventory every deployed revision/schema state; then design a versioned
forward normalization for fresh `VARCHAR` installs and catalog-validated
adoption for already-native installations. This is not authorization to
create or run that migration.

### B. Legacy revision 006 failure

#### Verified evidence and root cause

`006_add_doctor_timezone.py` has no catalog check. Its `upgrade()` unconditionally
calls `op.add_column("doctor_profiles", sa.Column("timezone_name",
sa.String(50), nullable=False, server_default="UTC"))`. The corresponding
PostgreSQL operation is an `ALTER TABLE ... ADD COLUMN timezone_name
VARCHAR(50) DEFAULT 'UTC' NOT NULL`. The legacy-shaped catalog already has
`doctor_profiles.timezone_name` as non-null, unbounded `character varying`,
with no database default. Therefore PostgreSQL rejects the duplicate column;
the failure is caused by the migration's “column absent” assumption, not by
the existing column's data.

The prior local execution was `python -m alembic upgrade head`, with local
test mode targeting `localhost:5435`, database `medislot_migration_test`,
starting at `001_initial`. The recorded failure is
`DuplicateColumnError` at revision `006_add_doctor_timezone`; the complete
exception/stack trace and server-emitted SQL were not preserved. No such
command was run in Phase 2B.

The existing column must be treated as data-bearing state: preserve every
value, never drop/re-add it, and do not overwrite existing values with `UTC`.
Before any proposed reconciliation, validate its type, nullability, default,
and row values. The recorded production schema is unbounded `VARCHAR`, NOT
NULL, no server default; current ORM metadata is also unbounded `VARCHAR`
with a Python-side `UTC` default. The migration's `VARCHAR(50)` and server
default therefore also differ from the observed legacy contract.

#### Viable designs

1. **Make revision 006 conditional, only if globally safe to amend.** If the
   all-environment inventory proves revision 006 has never been applied,
   revise its upgrade behavior so an absent column is added and an existing
   column is adopted only when its type/nullability/default satisfy an
   explicitly approved contract. Preserve values; fail closed on an
   incompatible definition. This permits the same chain to proceed from
   empty and known legacy schemas, but changes historical migration behavior
   and is unsafe without complete deployment inventory and replay tests.
2. **Keep historical 006 immutable; use an explicit legacy-adoption path.**
   Build a separate, forward-only reconciler for recognized legacy states.
   It validates the existing column and every other required object, applies
   only missing compatible changes, verifies data/schema invariants, and
   records a version only after the entire resulting schema is proven. This
   is not blind stamping, but requires a carefully versioned adoption
   mechanism and success/failure/idempotence tests. A fresh-install path must
   remain distinct and produce the same canonical final schema.

**Recommendation — proposal requiring review:** do not choose between these
until migration history is inventoried across every environment. If 006 is
known unapplied everywhere, approach 1 is smaller; otherwise preserve it and
design approach 2 or an explicitly branched migration path. In either case,
match the approved `timezone_name` type/default contract, validate the
existing column, and preserve its values. No migration was created.

### C. Migration-chain implications

- `001_initial` creates the lowercase string role/check and many
  timezone-naive timestamps, unlike the observed native enum and
  timezone-aware database columns. It also declares checks/index definitions
  that differ from the legacy catalog.
- `add_exclusion_constraint` checks appointment interval/doctor column types
  and overlaps, then creates `btree_gist` and the exclusion constraint. It
  does not first adopt an already-existing same-named constraint; drifted
  starting states can fail on duplicate objects. Existing active overlaps or
  malformed intervals must fail closed and be resolved without deleting
  bookings.
- `007_doctor_applications` unconditionally creates both application tables
  and their indexes. It can fail if an environment has partial or manually
  created copies. Its downgrade refuses non-empty tables, but dropping them
  after emptying still loses application metadata; private document files are
  outside database rollback.
- `008_doctor_credentials_verification` unconditionally adds profile columns,
  application columns, a foreign key, and indexes. It can fail on partial
  prior objects. Its normalized-registration unique index fails on
  non-rejected collisions. Its backfill requires a reviewer but not a review
  timestamp, so a doctor can become verified with a NULL verification time.
  Downgrade loses `activated_at` and the profile-level verification decision.
- Alembic state cannot be inferred from schema shape. Production records
  `001_initial` although its schema contains the native enum and timezone
  column and lacks later structures. `schema-repair-test` has an empty version
  table despite existing application tables. Blind stamping head would claim
  missing objects exist; replaying from base can collide with existing
  objects; rewriting an applied historical revision can make environments
  with different history behave inconsistently. A verified reconciler must
  prove the full object/data contract before it advances any version state.

**Fresh-install requirement:** produce one canonical schema that matches
current ORM types, role serialization, timestamp semantics, constraints, and
indexes from an empty database. Reaching the present Alembic head alone is
insufficient.

**Legacy requirement:** start from explicit, catalog-verified revision/schema
combinations; adopt compatible pre-existing objects and preserve their values;
create only missing objects; block unknown or partial states; and advance
version state only after postconditions pass. Do not run the present linear
chain on the production-like branch.

### Proposed test matrix

| Scenario | Required proof / expected result |
|---|---|
| Empty fresh database | Full approved chain reaches the canonical schema; role inserts for all three roles, filters, auth checks, and lowercase API serialization succeed. |
| Legacy shape at revision `001_initial` | Reconciler preserves synthetic user IDs/roles, doctor timezone values, appointment instants, counts, and verified/unverified state; only expected missing objects appear. |
| Legacy doctors without explicit verification evidence | Doctors remain unverified when no linked application/reviewer exists; the NULL-review-time case follows an explicitly approved policy and never produces an unaudited verified profile. |
| Appointment calendar boundaries | `date` and `previous_slot_date` preserve the product-approved clinic-calendar or instant semantics across UTC and non-UTC offsets; test booking and rescheduling around midnight. |
| Same reconciler run twice | Second run is a no-op; no duplicate tables, columns, indexes, constraints, enum labels, or version rows. |
| Existing `timezone_name` exact-compatible | Column and all values remain unchanged; migration/adoption succeeds. |
| Existing column wrong type/null/default or null values | Preflight fails before mutation/version advancement with actionable diagnostics. |
| Role labels/values unexpected or duplicate/malformed objects | Preflight fails closed; user rows and revision state remain unchanged. |
| Existing overlap or invalid appointment interval | Constraint migration blocks and reports safe diagnostics; no booking is removed or rewritten. |
| Existing application tables / partial verification fields | Exact catalog-compatible objects are adopted only if supported; otherwise fail before version advancement. |
| Normalized registration-number collision | Revision 008 path blocks, preserves applications, and reports conflicts; no auto-merge. |
| Any failed step | Transaction/rollback test proves synthetic rows, IDs, roles, timestamps, schema objects, and Alembic state are unchanged or restored. |

### Commands and database targets for this diagnosis

Phase 2B executed only offline repository inspection and metadata rendering.
The ORM metadata and SQL rendering commands were run from `backend`; they
opened no connection:

```text
.\.venv\Scripts\python.exe -c "from app.models.user import User, UserRole; t=User.__table__.c.role.type; print('sqlalchemy_type=' + type(t).__name__); print('name=' + str(t.name)); print('native_enum=' + str(t.native_enum)); print('labels=' + repr(t.enums)); print('python_values=' + repr([r.value for r in UserRole])); print('db_labels=' + repr([r.name for r in UserRole]))"
.\.venv\Scripts\python.exe -c "import uuid; from sqlalchemy import insert; from sqlalchemy.dialects.postgresql.asyncpg import dialect; from app.models.user import User, UserRole; stmt=insert(User).values(id=uuid.UUID(int=1), email='synthetic@example.test', password_hash='synthetic-hash', role=UserRole.PATIENT, is_active=True); print(stmt.compile(dialect=dialect()))"
```

The following are historical Phase 2 commands documented for provenance,
not run in Phase 2B: `python -m alembic upgrade head` targeted only the
loopback legacy container at `127.0.0.1:5435`, database
`medislot_migration_test`; the fresh ORM role attempt targeted only the
loopback fresh container at `127.0.0.1:5434`, database
`medislot_migration_test`. Both containers are now absent. No database or
container was created, deleted, restarted, or queried in this diagnosis; no
Neon connection, SQL statement, Alembic command, or production operation was
used.

**Traceback/test-name limitation:** the prior evidence supports the SQLSTATE
`42704` role-type failure and `DuplicateColumnError` at revision 006, but
does not contain complete tracebacks, the role-insert script/test name, or
captured wire SQL. The only named live migration pytest
(`test_actual_migration_rejects_overlaps_and_recovers`) passed and is not
either blocker. These details were unverified at the end of Phase 2B; Phase
2C below now reproduces both failures and captures their SQLSTATEs and
tracebacks.

## Phase 2C — Reproduced migration blockers

### Isolation and targets

Two new local Docker containers were created from the already-cached
`postgres:18-alpine` image. `docker inspect` confirmed both were bound only to
loopback; PostgreSQL reported version 18.7 and database
`medislot_migration_test` in each container. Containers use local trust
authentication, synthetic records only, and the migration safety environment
required `TEST_DATABASE_MODE=local` and
`PGTEST_DISPOSABLE_CONFIRM=YES`. A non-secret placeholder was set only for
the safety helper's required `PGTEST_PASS`; no database URL or credential was
printed.

| Test | Container | Local host/port | Container ID prefix | Initial database state |
|---|---|---|---|---|
| A — fresh | `medislot-p2c-fresh-20261206` | `127.0.0.1:5434` | `f754f7beda11` | New empty database; no `alembic_version` table |
| B — legacy | `medislot-p2c-legacy-20261206` | `127.0.0.1:5435` | `2001122f1262` | New empty database; no `alembic_version` table |

No existing container was modified, stopped, or deleted. The only application
database endpoints used in Phase 2C were these two loopback targets. No Neon
connection, branch, credential, or data was accessed.

### Test A — fresh-install enum failure

The fresh database was migrated locally with
`.\.venv\Scripts\python.exe -m alembic upgrade head` under the guarded
migration-test environment. It completed at
`008_doctor_credentials_verification`. Before the ORM attempt, catalog
inspection showed `users.role` was `character varying` (`udt_name=varchar`),
NOT NULL, with the lowercase role check; the public enum catalog had no
`userrole`. The ORM metadata reports native enum `userrole`, labels
`PATIENT`, `DOCTOR`, `ADMIN`, while the Python values remain lowercase
`patient`, `doctor`, `admin`.

The failure was reproduced by an inline ORM insert (not a named pytest test)
of one synthetic `PATIENT` user. It returned SQLSTATE `42704`,
`asyncpg.exceptions.UndefinedObjectError: type "userrole" does not exist`,
wrapped as `sqlalchemy.exc.ProgrammingError`. The exact statement was:

```sql
INSERT INTO users (created_at, updated_at, id, email, password_hash, role, is_active, last_login_at)
VALUES ($1::TIMESTAMP WITH TIME ZONE, $2::TIMESTAMP WITH TIME ZONE, $3::UUID,
        $4::VARCHAR, $5::VARCHAR, $6::userrole, $7::BOOLEAN, $8::TIMESTAMP WITH TIME ZONE)
```

The full captured traceback is included below. After rollback, the fresh DB
still recorded revision `008_doctor_credentials_verification`, `users.role`
was still `varchar`, `userrole` remained absent, and `users` still had zero
rows. Thus the user insert was not partially persisted.

### Test B — legacy duplicate-column failure

The legacy database was first advanced locally to `001_initial`, then
transformed using synthetic DDL only. It had a native uppercase
`public.userrole`, all baseline tables, timezone-aware timestamp columns, and
one synthetic doctor whose already-present
`doctor_profiles.timezone_name` value was `America/Los_Angeles`. The column
was unbounded `character varying`, NOT NULL, with no server default. The
fixture had one synthetic user and one doctor profile; no appointment or
application records. It removed the baseline check constraints, the two
known mismatching indexes, and `btree_gist` to represent the relevant
documented legacy properties. This was a targeted legacy-shaped reproduction,
not a claim that every one of the production catalog's 45 index definitions
was recreated.

Initial Alembic state was `001_initial`. The exact failing CLI command,
executed locally from `backend` with the safety environment selecting port
5435, was:

```text
.\.venv\Scripts\python.exe -m alembic upgrade head
```

It reached `006_add_doctor_timezone.py:20` and emitted:

```sql
ALTER TABLE doctor_profiles ADD COLUMN timezone_name VARCHAR(50) DEFAULT 'UTC' NOT NULL
```

PostgreSQL returned SQLSTATE `42701` (duplicate column), surfaced as
`asyncpg.exceptions.DuplicateColumnError` and then
`sqlalchemy.exc.ProgrammingError`, with message
`column "timezone_name" of relation "doctor_profiles" already exists`.
The complete captured CLI traceback is included below.

After failure, the version remained `001_initial`; the column remained
unbounded `character varying`, NOT NULL, no default, with the same one
synthetic timezone value. User/profile counts remained one each.
`btree_gist` remained absent and `no_overlapping_appointments` remained
absent, confirming the earlier pending exclusion-revision DDL was rolled back
with the failed migration transaction. The schema showed one
`timezone_name` column before and after; no partial schema changes remained.

### Commands and result provenance

The actual container creation commands were:

```text
docker run -d --name medislot-p2c-fresh-20261206 --restart no --env POSTGRES_DB=medislot_migration_test --env POSTGRES_HOST_AUTH_METHOD=trust --publish 127.0.0.1:5434:5432 postgres:18-alpine
docker run -d --name medislot-p2c-legacy-20261206 --restart no --env POSTGRES_DB=medislot_migration_test --env POSTGRES_HOST_AUTH_METHOD=trust --publish 127.0.0.1:5435:5432 postgres:18-alpine
```

The environment setup used for guarded local Alembic execution (from
`backend`) was:

```powershell
$env:TEST_DATABASE_MODE='local'
$env:PGTEST_LOCAL_PORT='5434' # 5435 for the legacy target
$env:PGDATABASE='medislot_migration_test'
$env:PGTEST_PASS='local-test-only-placeholder'
$env:PGTEST_DISPOSABLE_CONFIRM='YES'
$env:ALEMBIC_TEST_MODE='1'
$env:ALEMBIC_TEST_DATABASE_KIND='migration'
$env:ALEMBIC_TEST_DATABASE_URL = .\.venv\Scripts\python.exe -c "from app.core.safety import get_migration_test_database_url; print(get_migration_test_database_url())"
```

The generated URL was assigned to the process environment and was never
printed. Commands executed under that guarded environment:

```text
# Fresh DB:
.\.venv\Scripts\python.exe -m alembic upgrade head

# Legacy DB, after applying the synthetic fixture DDL:
.\.venv\Scripts\python.exe -m alembic upgrade 001_initial
docker exec -i medislot-p2c-legacy-20261206 psql -v ON_ERROR_STOP=1 -U postgres -d medislot_migration_test
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The first command completed successfully; the second established the legacy
baseline; the final command reproduced the revision-006 failure. The fixture
SQL was piped to the named legacy container's `psql`; its complete stdin body
was not retained. The fresh ORM reproduction used an inline Python script
piped to `.\.venv\Scripts\python.exe -` with
`get_migration_test_database_url()` and an `AsyncSession`; it inserted only
one synthetic user. The inline script body and a named pytest test do not
exist in the retained evidence, so neither is represented as an exact source
artifact here. A guarded Python Alembic API invocation captured the driver's
SQLSTATE and statement. Read-only catalog checks used
`docker exec ... psql -At -c "SELECT ..."` only against the corresponding
named container.

During this continuation, the legacy CLI failure was rerun under the same
guarded local target to save and verify the full raw traceback; the command
again exited with the same `42701` error. A preliminary invocation missing
`PGDATABASE` was rejected by the safety helper before connecting; it did not
reach either database. No production or Neon target was configured or used.

### Captured tracebacks

The inline ORM reproduction has no pytest test name. Its full exception chain
is:

```text
Traceback (most recent call last):
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 596, in _prepare_and_execute
    prepared_stmt, attributes = await adapt_connection._prepare(
                                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
        operation, self._invalidate_schema_cache_asof
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 834, in _prepare
    prepared_stmt = await self._connection.prepare(
                    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
        operation, name=self._prepared_statement_name_func()
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\asyncpg\connection.py", line 661, in prepare
    return await self._prepare(
           ^^^^^^^^^^^^^^^^^^^^
    ...<4 lines>...
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\asyncpg\connection.py", line 680, in _prepare
    stmt = await self._get_statement(
           ^^^^^^^^^^^^^^^^^^^^^^^^^^
    ...<5 lines>...
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\asyncpg\connection.py", line 466, in _get_statement
    statement = await self._protocol.prepare(
                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    ...<5 lines>...
    )
    ^
  File "asyncpg/protocol/protocol.pyx", line 161, in prepare
asyncpg.exceptions.UndefinedObjectError: type "userrole" does not exist

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1977, in _exec_single_context
    self.dialect.do_execute(
    ~~~~~~~~~~~~~~~~~~~~~~~^
        cursor, str_statement, effective_parameters, context
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\default.py", line 1192, in do_execute
    cursor.execute(statement, parameters)
    ~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 671, in execute
    await_(self._prepare_and_execute(operation, parameters))
    ~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 171, in await_
    return current.parent.switch(awaitable)  # type: ignore[no-any-return]
           ~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 209, in greenlet_spawn
    value = await result
            ^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 633, in _prepare_and_execute
    self._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 583, in _handle_exception
    self._adapt_connection._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 862, in _handle_exception
    super()._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\connectors\asyncio.py", line 412, in _handle_exception
    self._handle_exception_no_connection(self.dbapi, error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 855, in _handle_exception_no_connection
    raise translated_error from error
sqlalchemy.dialects.postgresql.asyncpg.AsyncAdapt_asyncpg_dbapi.ProgrammingError: type "userrole" does not exist

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "<stdin>", line 18, in main
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\ext\asyncio\session.py", line 1309, in commit
    await greenlet_spawn(self.sync_session.commit)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 216, in greenlet_spawn
    result = context.switch(value)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\session.py", line 2177, in commit
    trans.commit(_to_root=True)
    ~~~~~~~~~~~~^^^^^^^^^^^^^^^
  File "<sqlalchemy generated _go() wrapper for sqlalchemy.orm.session.SessionTransaction.commit>", line 2, in commit
    return target(fn, self, _to_root=_to_root)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\state_changes.py", line 137, in _go
    ret_value = fn(self, *arg, **kw)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\session.py", line 1412, in commit
    self._prepare_impl()
    ~~~~~~~~~~~~~~~~~~^^
  File "<sqlalchemy generated _go() wrapper for sqlalchemy.orm.session.SessionTransaction._prepare_impl>", line 2, in _prepare_impl
    return target(fn, self)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\state_changes.py", line 137, in _go
    ret_value = fn(self, *arg, **kw)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\session.py", line 1386, in _prepare_impl
    self.session.flush()
    ~~~~~~~~~~~~~~~~~~^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\session.py", line 4626, in flush
    self._flush(objects)
    ~~~~~~~~~~~^^^^^^^^^
  File "<sqlalchemy generated warned() wrapper for sqlalchemy.orm.session.Session._flush>", line 2, in _flush
    return target(fn, self, objects=objects)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\deprecations.py", line 281, in warned
    return fn(*args, **kwargs)  # type: ignore[no-any-return]
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\session.py", line 4769, in _flush
    with util.safe_reraise():
         ~~~~~~~~~~~~~~~~~^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\langhelpers.py", line 166, in __exit__
    raise exc_value.with_traceback(exc_tb)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\session.py", line 4730, in _flush
    flush_context.execute()
    ~~~~~~~~~~~~~~~~~~~~~^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\unitofwork.py", line 467, in execute
    rec.execute(self)
    ~~~~~~~~~~~^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\unitofwork.py", line 643, in execute
    util.preloaded.orm_persistence._save_obj(
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^
        self.mapper,
        ^^^^^^^^^^^^
        uow.states_for_mapper_hierarchy(self.mapper, False, False),
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
        uow,
        ^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\persistence.py", line 92, in _save_obj
    _emit_insert_statements(
    ~~~~~~~~~~~~~~~~~~~~~~~^
        base_mapper,
        ^^^^^^^^^^^^
    ...<3 lines>...
        insert,
        ^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\orm\persistence.py", line 1065, in _emit_insert_statements
    result = connection.execute(
        statement, multiparams, execution_options=execution_options
    )
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1494, in execute
    return meth(
        self,
        distilled_parameters,
        execution_options or NO_OPTIONS,
    )
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\sql\elements.py", line 534, in _execute_on_connection
    return connection._execute_clauseelement(
           ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^
        self, distilled_params, execution_options
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1714, in _execute_clauseelement
    ret = self._execute_context(
        dialect,
    ...<9 lines>...
        param_dict=param_dict,
    )
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1868, in _execute_context
    return self._exec_single_context(
           ~~~~~~~~~~~~~~~~~~~~~~~~~^
        dialect, context, statement, parameters
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1996, in _exec_single_context
    self._handle_dbapi_exception(
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~^
        e, str_statement, effective_parameters, cursor, context
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 2351, in _handle_dbapi_exception
    raise sqlalchemy_exception.with_traceback(exc_info[2]) from e
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1977, in _exec_single_context
    self.dialect.do_execute(
    ~~~~~~~~~~~~~~~~~~~~~~~^
        cursor, str_statement, effective_parameters, context
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\default.py", line 1192, in do_execute
    cursor.execute(statement, parameters)
    ~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 671, in execute
    await_(self._prepare_and_execute(operation, parameters))
    ~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 171, in await_
    return current.parent.switch(awaitable)  # type: ignore[no-any-return]
           ~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 209, in greenlet_spawn
    value = await result
            ^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 633, in _prepare_and_execute
    self._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 583, in _handle_exception
    self._adapt_connection._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 862, in _handle_exception
    super()._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\connectors\asyncio.py", line 412, in _handle_exception
    self._handle_exception_no_connection(self.dbapi, error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 855, in _handle_exception_no_connection
    raise translated_error from error
sqlalchemy.exc.ProgrammingError: (sqlalchemy.dialects.postgresql.asyncpg.ProgrammingError) type "userrole" does not exist
[SQL: INSERT INTO users (created_at, updated_at, id, email, password_hash, role, is_active, last_login_at) VALUES ($1::TIMESTAMP WITH TIME ZONE, $2::TIMESTAMP WITH TIME ZONE, $3::UUID, $4::VARCHAR, $5::VARCHAR, $6::userrole, $7::BOOLEAN, $8::TIMESTAMP WITH TIME ZONE)]
[parameters: (datetime.datetime(2026, 12, 6, 11, 10, 52, 8923, tzinfo=datetime.timezone.utc), datetime.datetime(2026, 12, 6, 11, 10, 52, 8923, tzinfo=datetime.timezone.utc), UUID('96d25d54-15cd-477f-add2-06a38236044a'), 'p2c-fresh-patient@example.test', 'synthetic-placeholder', 'PATIENT', True, None)]
(Background on this error at: https://sqlalche.me/e/21/f405)
```

The legacy migration exception chain:

```text
Traceback (most recent call last):
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 620, in _prepare_and_execute
    self._rows = deque(await prepared_stmt.fetch(*parameters))
                       ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\asyncpg\prepared_stmt.py", line 177, in fetch
    data = await self.__bind_execute(args, 0, timeout)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\asyncpg\prepared_stmt.py", line 268, in __bind_execute
    data, status, _ = await self.__do_execute(
                      ^^^^^^^^^^^^^^^^^^^^^^^^
        lambda protocol: protocol.bind_execute(
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
            self._state, args, '', limit, True, timeout))
            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\asyncpg\prepared_stmt.py", line 257, in __do_execute
    return await executor(protocol)
           ^^^^^^^^^^^^^^^^^^^^^^^^
  File "asyncpg/protocol/protocol.pyx", line 197, in bind_execute
asyncpg.exceptions.DuplicateColumnError: column "timezone_name" of relation "doctor_profiles" already exists

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1977, in _exec_single_context
    self.dialect.do_execute(
    ~~~~~~~~~~~~~~~~~~~~~~~^
        cursor, str_statement, effective_parameters, context
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\default.py", line 1192, in do_execute
    cursor.execute(statement, parameters)
    ~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 671, in execute
    await_(self._prepare_and_execute(operation, parameters))
    ~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 171, in await_
    return current.parent.switch(awaitable)  # type: ignore[no-any-return]
           ~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 209, in greenlet_spawn
    value = await result
            ^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 633, in _prepare_and_execute
    self._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 583, in _handle_exception
    self._adapt_connection._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 862, in _handle_exception
    super()._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\connectors\asyncio.py", line 412, in _handle_exception
    self._handle_exception_no_connection(self.dbapi, error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 855, in _handle_exception_no_connection
    raise translated_error from error
sqlalchemy.dialects.postgresql.asyncpg.AsyncAdapt_asyncpg_dbapi.ProgrammingError: column "timezone_name" of relation "doctor_profiles" already exists

The above exception was the direct cause of the following exception:

Traceback (most recent call last):
  File "<frozen runpy>", line 203, in _run_module_as_main
  File "<frozen runpy>", line 88, in _run_code
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\__main__.py", line 4, in <module>
    main(prog="alembic")
    ~~~~^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\config.py", line 1039, in main
    CommandLine(prog=prog).main(argv=argv)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\config.py", line 1029, in main
    self.run_cmd(cfg, options)
    ~~~~~~~~~~~~^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\config.py", line 963, in run_cmd
    fn(
    ~~^
        config,
        ^^^^^^^
        *[getattr(options, k, None) for k in positional],
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
        **{k: getattr(options, k, None) for k in kwarg},
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\command.py", line 487, in upgrade
    script.run_env()
    ~~~~~~~~~~~~~~^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\script\base.py", line 550, in run_env
    util.load_python_file(self.dir, "env.py")
    ~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\util\pyfiles.py", line 114, in load_python_file
    module = load_module_py(module_id, path)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\util\pyfiles.py", line 132, in load_module_py
    spec.loader.exec_module(module)  # type: ignore
    ~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^
  File "<frozen importlib._bootstrap_external>", line 759, in exec_module
  File "<frozen importlib._bootstrap>", line 491, in _call_with_frames_removed
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\alembic\env.py", line 362, in <module>
    run_migrations_online()
    ~~~~~~~~~~~~~~~~~~~~~^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\alembic\env.py", line 356, in run_migrations_online
    asyncio.run(run_async_migrations())
    ~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\AppData\Local\Python\pythoncore-3.14-64\Lib\asyncio\runners.py", line 205, in run
    return runner.run(main)
           ~~~~~~~~~~^^^^^^
  File "C:\Users\sharm\AppData\Local\Python\pythoncore-3.14-64\Lib\asyncio\runners.py", line 128, in run
    return self._loop.run_until_complete(task)
           ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^
  File "C:\Users\sharm\AppData\Local\Python\pythoncore-3.14-64\Lib\asyncio\base_events.py", line 720, in run_until_complete
    return future.result()
           ~~~~~~~~~~~~~^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\alembic\env.py", line 344, in run_async_migrations
    await connection.run_sync(do_run_migrations)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\ext\asyncio\engine.py", line 907, in run_sync
    return await greenlet_spawn(
           ^^^^^^^^^^^^^^^^^^^^^
        fn, self._proxied, *arg, _require_await=False, **kw
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 216, in greenlet_spawn
    result = context.switch(value)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\alembic\env.py", line 307, in do_run_migrations
    context.run_migrations()
    ~~~~~~~~~~~~~~~~~~~~~~^^
  File "<string>", line 8, in run_migrations
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\runtime\environment.py", line 970, in run_migrations
    self.get_context().run_migrations(**kw)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\runtime\migration.py", line 616, in run_migrations
    step.migration_fn(**kw)
    ~~~~~~~~~~~~~~~~~^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\alembic\versions\006_add_doctor_timezone.py", line 20, in upgrade
    op.add_column(
    ~~~~~~~~~~~~~^
        "doctor_profiles",
        ^^^^^^^^^^^^^^^^^^
    ...<5 lines>...
        ),
        ^^
    )
    ^
  File "<string>", line 8, in add_column
  File "<string>", line 3, in add_column
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\operations\ops.py", line 2236, in add_column
    return operations.invoke(op)
           ~~~~~~~~~~~~~~~~~^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\operations\base.py", line 448, in invoke
    return fn(self, operation)
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\operations\toimpl.py", line 181, in add_column
    operations.impl.add_column(
    ~~~~~~~~~~~~~~~~~~~~~~~~~~^
        table_name,
        ^^^^^^^^^^^
    ...<5 lines>...
        **kw,
        ^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\ddl\impl.py", line 384, in add_column
    self._exec(
    ~~~~~~~~~~^
        base.AddColumn(
        ^^^^^^^^^^^^^^^
    ...<6 lines>...
        )
        ^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\alembic\ddl\impl.py", line 252, in _exec
    return conn.execute(construct, params)
           ~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1494, in execute
    return meth(
        self,
        distilled_parameters,
        execution_options or NO_OPTIONS,
    )
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\sql\ddl.py", line 203, in _execute_on_connection
    return connection._execute_ddl(
           ~~~~~~~~~~~~~~~~~~~~~~~^
        self, distilled_params, execution_options
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1603, in _execute_ddl
    ret = self._execute_context(
        dialect,
    ...<4 lines>...
        compiled,
    )
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1868, in _execute_context
    return self._exec_single_context(
           ~~~~~~~~~~~~~~~~~~~~~~~~~^
        dialect, context, statement, parameters
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1996, in _exec_single_context
    self._handle_dbapi_exception(
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~^
        e, str_statement, effective_parameters, cursor, context
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 2351, in _handle_dbapi_exception
    raise sqlalchemy_exception.with_traceback(exc_info[2]) from e
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\base.py", line 1977, in _exec_single_context
    self.dialect.do_execute(
    ~~~~~~~~~~~~~~~~~~~~~~~^
        cursor, str_statement, effective_parameters, context
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\engine\default.py", line 1192, in do_execute
    cursor.execute(statement, parameters)
    ~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 671, in execute
    await_(self._prepare_and_execute(operation, parameters))
    ~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 171, in await_
    return current.parent.switch(awaitable)  # type: ignore[no-any-return]
           ~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\util\concurrency.py", line 209, in greenlet_spawn
    value = await result
            ^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 633, in _prepare_and_execute
    self._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 583, in _handle_exception
    self._adapt_connection._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 862, in _handle_exception
    super()._handle_exception(error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\connectors\asyncio.py", line 412, in _handle_exception
    self._handle_exception_no_connection(self.dbapi, error)
    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^
  File "C:\Users\sharm\Downloads\medislot-clean-upload\backend\.venv\Lib\site-packages\sqlalchemy\dialects\postgresql\asyncpg.py", line 855, in _handle_exception_no_connection
    raise translated_error from error
sqlalchemy.exc.ProgrammingError: (sqlalchemy.dialects.postgresql.asyncpg.ProgrammingError) column "timezone_name" of relation "doctor_profiles" already exists
[SQL: ALTER TABLE doctor_profiles ADD COLUMN timezone_name VARCHAR(50) DEFAULT 'UTC' NOT NULL]
(Background on this error at: https://sqlalche.me/e/21/f405)
```

**BLOCKED — MIGRATION DESIGN NEEDS REVISION**