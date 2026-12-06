# MediSlot Local Development Setup

This document describes how to run the MediSlot backend locally using the **disposable PostgreSQL database** (`.pg18_disposable/` on port 5433). This is completely separate from the Neon production database.

## Prerequisites

- **PostgreSQL 18** installed at default location (`C:\Program Files\PostgreSQL\18\bin\`)
- **Python 3.12+** with virtual environment at `backend/venv/`
- **Node.js 20+** for frontend (separate process)

## Quick Start (Backend)

```powershell
cd backend

# Option 1: Use the startup script (recommended)
# Set the disposable database password once per session
$env:PGTEST_PASS = 'medislot_test_local'

# Run the startup script
.\start_local_backend.ps1
```

The script will:
1. Check if PostgreSQL is running on port 5433
2. Start it if stopped (using the existing `.pg18_disposable/` data directory)
3. Set local-only environment variables
4. Start Uvicorn on `http://127.0.0.1:8000`

## Manual Start (Alternative)

If you prefer to set environment variables manually:

```powershell
cd backend

# Set required environment variables
$env:PGTEST_PASS = 'medislot_test_local'
$env:SECRET_KEY = 'your-32-char-secret-key-here'  # or let the script generate one

$env:DATABASE_URL = "postgresql+asyncpg://postgres:$env:PGTEST_PASS@localhost:5433/medislot_integration_test"
$env:MIGRATION_DATABASE_URL = "postgresql+asyncpg://postgres:$env:PGTEST_PASS@localhost:5433/medislot_integration_test"
$env:ENVIRONMENT = "development"
$env:DEBUG = "true"
$env:HOST = "127.0.0.1"
$env:PORT = "8000"
$env:PGDATABASE = "medislot_integration_test"
$env:TEST_DATABASE_MODE = "local"
$env:PGTEST_DISPOSABLE_CONFIRM = "YES"

# Start server
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

## Verify Backend Endpoints

Once the server is running:

```bash
# Health checks
curl http://127.0.0.1:8000/health
# {"status":"healthy","service":"MediSlot API"}

curl http://127.0.0.1:8000/ready
# {"status":"ready"}

# Doctor listing (empty initially - no verified doctors in test DB)
curl http://127.0.0.1:8000/api/v1/doctors
# {"doctors":[]}

# API documentation
# Open http://127.0.0.1:8000/docs in browser
```

## Test Authentication Flow

```bash
# 1. Register a patient
curl -X POST http://127.0.0.1:8000/api/v1/auth/register/patient \
  -H "Content-Type: application/json" \
  -d '{
    "email": "patient@example.com",
    "password": "Test1234!",
    "full_name": "Test Patient",
    "phone": "+15550001",
    "date_of_birth": "1990-01-01",
    "age": 36,
    "gender": "Other"
  }'
# Returns 201 with access_token, csrf_token, and sets session_token cookie

# 2. Get current user (uses cookie)
curl http://127.0.0.1:8000/api/v1/auth/me
# Returns 200 with user profile

# 3. Logout (requires CSRF token from registration response)
curl -X POST http://127.0.0.1:8000/api/v1/auth/logout \
  -H "X-CSRF-Token: <csrf_token_from_registration>"
# Returns 200, clears cookies

# 4. Verify logout
curl http://127.0.0.1:8000/api/v1/auth/me
# Returns 401
```

## Test Appointment Booking Flow

**Prerequisites:** A verified doctor must exist in the database. The disposable test database starts empty.

```bash
# 1. Create a verified doctor (via admin API or direct DB insert)
# For testing, you can use the seed script or insert directly:
# See backend/scripts/seed_doctors.py

# 2. Get doctor availability
curl "http://127.0.0.1:8000/api/v1/appointments/doctors/<DOCTOR_ID>/slots?target_date=2025-06-16"

# 3. Book appointment (as authenticated patient)
curl -X POST http://127.0.0.1:8000/api/v1/appointments \
  -H "Content-Type: application/json" \
  -H "X-CSRF-Token: <csrf_token>" \
  -d '{
    "doctor_id": "<DOCTOR_ID>",
    "date": "2025-06-16",
    "time": "09:00",
    "reason": "Checkup"
  }'

# 4. List appointments
curl http://127.0.0.1:8000/api/v1/appointments

# 5. Cancel appointment
curl -X POST http://127.0.0.1:8000/api/v1/appointments/<APPT_ID>/cancel \
  -H "X-CSRF-Token: <csrf_token>" \
  -d '{"note": "Schedule conflict"}'
```

## Database Management

The disposable database is at `.pg18_disposable/` and uses port **5433** (not 5432).

### Start/Stop Database

```powershell
# Start (handled automatically by start_local_backend.ps1)
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" start -D ".\.pg18_disposable" -o "-p 5433"

# Stop
& "C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe" stop -D ".\.pg18_disposable"

# Status
netstat -ano | findstr ":5433"
```

### Run Migrations (if needed)

```powershell
cd backend
$env:PGTEST_PASS = 'medislot_test_local'
$env:PGTEST_DISPOSABLE_CONFIRM = 'YES'
$env:TEST_DATABASE_MODE = 'local'
$env:ALEMBIC_TEST_MODE = '1'
$env:ALEMBIC_TEST_DATABASE_KIND = 'integration'
$env:ALEMBIC_TEST_DATABASE_URL = "postgresql+asyncpg://postgres:$env:PGTEST_PASS@localhost:5433/medislot_integration_test"

.\venv\Scripts\python.exe -m alembic upgrade head
```

### Run Tests

```powershell
# Unit tests (no database required)
cd backend
.\venv\Scripts\python.exe -m pytest tests/unit -q

# Integration tests (requires disposable PostgreSQL running)
$env:PGTEST_PASS = 'medislot_test_local'
$env:PGTEST_DISPOSABLE_CONFIRM = 'YES'
$env:TEST_DATABASE_MODE = 'local'
$env:ALEMBIC_TEST_MODE = '1'
.\venv\Scripts\python.exe -m pytest tests/integration -q
```

## Important Notes

| Aspect | Local Development | Production (Neon) |
|--------|-------------------|-------------------|
| Database | `.pg18_disposable/` (port 5433) | Neon serverless |
| Data | Synthetic, disposable | Real (if configured) |
| Migrations | Applied to local DB only | Applied via `MIGRATION_DATABASE_URL` |
| Email | Stubbed (logged, not sent) | Requires SMTP |
| Secrets | `PGTEST_PASS`, generated `SECRET_KEY` | From `.env` (Neon credentials) |

**NEVER** commit `.env.local`, `.env`, or any file containing real credentials to version control.

The `.gitignore` already excludes:
- `.env`
- `.env.*`
- `.pg18_disposable/`
- `venv/`
- `__pycache__/`