# MediSlot Backend Architecture

**Phase 2: Backend Architecture & Database Foundation**
**Date:** 2026-11-16
**Status:** Foundation complete; authentication endpoints deferred to Phase 3

---

## 1. Technology Stack

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Framework | FastAPI 0.115+ | Native async, auto OpenAPI, Pydantic integration |
| ORM | SQLModel | Type-safe SQLAlchemy + Pydantic in one package |
| Migrations | Alembic | Industry standard, async support via extension |
| Auth DB | PostgreSQL (Neon) | JSONB, range types for overlap prevention |
| Connection | asyncpg | Best async PostgreSQL driver for Python |
| Session Storage | Database-backed sessions | Supports revocation, expiry, CSRF |
---

## 2. Project Structure

backend/app/main.py              # FastAPI entry point
backend/app/core/config.py       # Pydantic Settings  
backend/app/core/security.py     # Password hashing, JWT, CSRF
backend/app/core/middleware.py   # CSRF protection
backend/app/core/cors.py         # CORS configuration
backend/app/db/session.py        # Async DB session management
backend/app/models/user.py       # User, PatientProfile, DoctorProfile models
backend/app/models/appointment.py # Appointment model with constraints
backend/app/services/appointment_service.py # Overlap prevention logic
backend/tests/unit/test_security.py      # Security unit tests (9 tests)
backend/tests/unit/test_appointment_service.py # Service tests (9 tests)

---

## 3. Key Design Decisions

### CSRF Protection (Double-Submit Cookie Pattern)
- GET requests set csrf_token cookie; POST/PATCH/DELETE require matching X-CSRF-Token header
- Works with SameSite=Lax cookies (browser blocks cross-site POST but allows GET)
- Token length: 64 URL-safe characters

### Timezone Handling
- All timestamps stored in UTC (DateTime columns interpreted as UTC)
- appointment_time column stores wall-clock time in doctor local timezone
- Frontend sends dates/times; backend converts to UTC for storage

### Appointment Overlap Prevention — Three-Layer Defense
1. Python-level check: Query existing active appointments before insertion
2. DB unique constraint: (doctor_id, date, appointment_time, slot_minutes) prevents exact duplicates
3. PostgreSQL exclusion constraint: Range-based overlap detection catches edge cases

Concurrent booking attempts caught via IntegrityError handling in service layer.

### Authorization Model
- Row-level ownership: Patients see only their data; doctors see only their appointments
- Role enforcement: FastAPI require_role dependencies validate on every endpoint
- Admin powers: Full read/write across all entities

### Session Management
- Server-side sessions in user_sessions table
- Session token: 128 hex chars; CSRF token: 64 URL-safe chars
- Max idle: 30 min; absolute expiry: 12 hours
- Automatic cleanup of expired sessions; revocation supported

---

## 4. API Contract Alignment with Frontend

| Frontend Call | Backend Endpoint | HTTP Method |
|--------------|------------------|-------------|
| api.getDoctors() | /api/doctors | GET |
| api.getDoctor(id) | /api/doctors/{id} | GET |
| api.getDoctorDirectory() | /api/doctors?active=true | GET |
| api.getDaySlots(doctorId,date) | /api/appointments/doctors/{id}/slots | GET |
| api.saveDoctorAvailability() | /api/doctors/me/availability | PUT |
| api.registerPatient() | /api/auth/register/patient | POST |
| api.login(email,password) | /api/auth/login | POST |
| api.signOut() | /api/auth/logout | POST |
| api.bookAppointment() | /api/appointments | POST |
| api.cancelAppointment(id) | /api/appointments/{id}/cancel | PATCH |
| api.completeAppointment(id) | /api/doctors/me/appointments/{id}/complete | PATCH |
| api.rescheduleAppointment(id) | /api/appointments/{id}/reschedule | PATCH |
| api.getAppointments({patientId}) | /api/patients/me/appointments | GET |
| api.toggleSavedDoctor() | /api/patients/me/saved-doctors/{id} | POST/DELETE |

---

## 5. Testing Results

Test command: python -m pytest tests/unit/ -v
Result: 18 passed, 3 warnings in 0.86s

| Category | Tests | Result |
|----------|-------|--------|
| Password hashing (argon2) | 3 | Pass |
| CSRF token generation | 2 | Pass |
| Session token generation | 2 | Pass |
| JWT create/decode/expire | 3 | Pass |
| Appointment slot validation | 5 | Pass |
| End time calculation | 4 | Pass |

Infrastructure: SQLite in-memory, pytest-asyncio, conftest provides db_session fixture.

---

## 6. Outstanding Items Before Phase 3

| Item | Priority | Notes |
|------|----------|-------|
| PostgreSQL instance provisioning (Neon) | Critical | Required for real migrations |
| Successful alembic revision --autogenerate | Critical | Blocked by no live PostgreSQL |
| Appointment E2E tests with real DB | Medium | Requires DB fixtures |
| Concurrent booking stress test | Medium | Verify no race conditions |
| Rate limiting middleware | Low | Phase 7 |

---

## 7. Commands Reference

bash
cd backend
pip install -e .[dev]
python -m pytest tests/unit/ -v
uvicorn app.main:app --reload --port 8000
ruff check app/ tests/
mypy app/

---

*End of Backend Architecture Documentation*
