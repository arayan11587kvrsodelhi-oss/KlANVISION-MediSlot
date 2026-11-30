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