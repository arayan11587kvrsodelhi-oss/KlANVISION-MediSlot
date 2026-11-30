# MediSlot — Healthcare Appointment Management

MediSlot is a full-stack healthcare appointment management system built as an internship project. It features a React + TypeScript + Vite frontend connected to a FastAPI + PostgreSQL backend.

> **Internship demo:** Uses synthetic data only. Do not enter real patient, health, or other sensitive information.

## Stack

**Frontend:** React 19, TypeScript, Vite, React Router, Tailwind CSS v4

**Backend:** Python 3.12, FastAPI, SQLAlchemy (async), SQLModel, Alembic, argon2 password hashing, JWT sessions (httpOnly cookies)

**Database:** PostgreSQL 18 (local dev), Neon serverless PostgreSQL (cloud)

## Run locally

### Requirements
- Node.js 20.19+ or 22.12+
- Python 3.12+
- PostgreSQL 18

### Frontend

```bash
npm install
npm run dev        # http://localhost:5173
npm run build      # production bundle → dist/
npm test           # vitest unit tests
```

### Backend

```bash
cd backend
python -m venv venv
venv\Scripts\activate      # Windows
pip install -r requirements.txt

# Configure environment
cp .env.example .env       # fill in DATABASE_URL, SECRET_KEY, etc.

# Apply database migrations
alembic upgrade head

# Start the API server
uvicorn app.main:app --reload   # http://localhost:8000
```

API documentation is available at `http://localhost:8000/docs` when the server is running.

## API endpoints

| Route | Description |
|---|---|
| `GET /health` | Liveness check |
| `GET /ready` | Readiness check (DB connectivity) |
| `POST /api/v1/auth/register/patient` | Patient self-registration |
| `POST /api/v1/auth/login` | Log in (sets httpOnly session cookie) |
| `GET /api/v1/auth/me` | Current user profile |
| `POST /api/v1/auth/logout` | Invalidate session |
| `GET /api/v1/doctors` | List verified doctors (public) |
| `GET /api/v1/doctors/{id}/availability` | Doctor availability slots |
| `POST /api/v1/appointments` | Book an appointment (patient) |
| `GET /api/v1/appointments` | List my appointments |
| `POST /api/v1/appointments/{id}/cancel` | Cancel appointment |
| `POST /api/v1/appointments/{id}/reschedule` | Reschedule appointment |
| `GET /api/v1/admin/doctors` | Admin: list all doctors |
| `POST /api/v1/admin/doctors/{id}/verify` | Admin: verify doctor credentials |

## Demo accounts

The seeded database includes these synthetic accounts:

| Role | Email | Password |
|---|---|---|
| Patient | `amara.okafor@medislot-demo.example` | `Demo1234!` |
| Doctor | `elena.marsh@medislot-demo.example` | `Demo1234!` |
| Administrator | `jordan.lee@medislot-demo.example` | `Demo1234!` |

Doctor registration requires an invite code. The demo invite code is `MEDISLOT-INVITE-2026`.

## Running tests

```bash
# Backend unit tests (no database required)
cd backend
venv\Scripts\python.exe -m pytest tests/unit -q

# Backend integration tests (requires local PostgreSQL 18 on port 5433)
$env:PGTEST_DISPOSABLE_CONFIRM='YES'
$env:TEST_DATABASE_MODE='local'
$env:ALEMBIC_TEST_MODE='1'
venv\Scripts\python.exe -m pytest tests/integration -q

# Frontend tests
npm test
```

## Architecture

```
medislot/
├── src/                    # React frontend
│   ├── components/         # UI components (patients, doctors, admin, appointments)
│   ├── hooks/              # useAuth, useAsync, useAppointments, ...
│   ├── pages/              # Route-level page components
│   └── services/api.ts     # HTTP client (fetch → FastAPI backend)
└── backend/
    ├── app/
    │   ├── api/v1/         # FastAPI route handlers (auth, doctors, appointments, admin)
    │   ├── core/           # Config, security, middleware, dependencies
    │   ├── models/         # SQLModel ORM models
    │   ├── schemas/        # Pydantic request/response schemas
    │   └── services/       # Business logic (auth, appointments, doctors)
    ├── alembic/            # Database migrations
    └── tests/              # Unit + integration test suites
```

## Security notes

- Passwords are hashed with argon2id.
- Sessions use signed JWT tokens stored in httpOnly, SameSite=Strict cookies.
- CSRF protection is enforced on all state-changing endpoints via double-submit cookie pattern.
- Doctors must pass a credential verification step (admin-approved) before appearing in public listings.
- The disposable local test database runs on a separate port (5433) and is never shared with production.

## Known limitations (internship scope)

1. No email delivery — registration confirmation and password reset are stubbed.
2. No real payment processing — appointments are booked without billing.
3. Availability is manually set by doctors; no calendar sync.
4. The app has not undergone a full security or compliance audit and is not suitable for clinical or production use without additional review.
