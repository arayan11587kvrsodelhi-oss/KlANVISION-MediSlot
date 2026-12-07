"""Admin management routes."""

import json
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Query as QueryParam
from fastapi.responses import FileResponse
from sqlmodel import select

from app.core.dependencies import require_admin
from app.db.session import get_session_factory
from app.models.appointment import Appointment, AppointmentStatus
from app.models.user import (
    DoctorApplicationDocument,
    DoctorProfile,
    PatientProfile,
    User,
    UserSession,
)
from app.schemas.doctor_application import (
    ApplicationMessage,
    ApplicationRejection,
    CredentialVerification,
)
from app.services.auth_service import (
    approve_doctor_application,
    create_doctor,
    get_doctor_application,
    list_doctor_applications,
    list_doctors,
    list_patients,
    mark_doctor_application_under_review,
    pending_activation_deliveries,
    reissue_activation_invitation,
    reject_doctor_application,
    request_more_information,
    toggle_doctor_status,
    verify_doctor_application_credentials,
    verify_doctor_profile_credentials,
)
from app.services.auth_service import (
    update_doctor as update_doctor_service,
)
from app.services.doctor_application_files import resolve_stored_document

router = APIRouter(prefix="/admin", tags=["Admin"])


def _application_http_error(exc: ValueError) -> HTTPException:
    """Translate service errors without exposing database internals."""
    message = str(exc)
    if "not found" in message.lower():
        return HTTPException(status_code=404, detail="Application not found")
    return HTTPException(status_code=409, detail=message)


@router.get(
    "/stats",
    summary="Platform statistics",
    dependencies=[Depends(require_admin)],
)
async def get_stats():
    """Return platform statistics."""

    session_factory = get_session_factory()

    async with session_factory() as session:
        users = (await session.execute(select(User))).scalars().all()

        doctors = (await session.execute(select(DoctorProfile))).scalars().all()

        patients = (await session.execute(select(PatientProfile))).scalars().all()

        active_sessions = (
            (await session.execute(select(UserSession).where(UserSession.is_active.is_(True))))
            .scalars()
            .all()
        )

    return {
        "totalUsers": len(users),
        "activeDoctors": len(doctors),
        "totalPatients": len(patients),
        "activeSessions": len(active_sessions),
    }


@router.get(
    "/doctors",
    summary="List all doctors",
    dependencies=[Depends(require_admin)],
)
async def list_doctors_endpoint(
    search_query: str = "",
    specialization: str = "",
):
    """List doctors for the admin roster.

    Unlike the public listing this includes inactive doctors, otherwise an
    administrator could never see (and therefore never re-activate) a doctor
    they had deactivated.
    """

    doctors = await list_doctors(
        search_query=search_query,
        specialization_filter=specialization,
        bookable_only=False,
    )

    return {"doctors": doctors}


@router.post(
    "/doctors",
    summary="Create doctor",
    dependencies=[Depends(require_admin)],
)
async def create_doctor_endpoint(request: Request):
    """Create a doctor account."""

    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON request body",
        ) from None

    email = body.get("email")
    password = body.get("password")
    full_name = body.get("full_name")
    specialization = body.get("specialization")

    if not all([email, password, full_name, specialization]):
        raise HTTPException(
            status_code=400,
            detail="Missing required fields",
        )

    try:
        result = await create_doctor(
            email=email,
            password=password,
            full_name=full_name,
            phone=body.get("phone") or "",
            specialization=specialization,
            experience_years=body.get("experience_years") or 0,
            location=body.get("location") or "",
            tone=body.get("tone", "blue"),
            slot_minutes=body.get("slot_minutes", 30),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
    else:
        return {
            "result": result,
            "status": "created",
        }


@router.patch(
    "/doctors/{doctor_id}",
    summary="Update doctor",
    dependencies=[Depends(require_admin)],
)
async def update_doctor(doctor_id: str, request: Request):
    """Update supported doctor fields."""

    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid JSON request body",
        ) from None

    allowed_fields = {
        "name",
        "phone",
        "tone",
        "slot_minutes",
        "bio",
        "languages",
        "specialization",
        "location",
        "experience_years",
    }

    updates = {key: value for key, value in body.items() if key in allowed_fields}

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="No valid fields to update",
        )

    try:
        return await update_doctor_service(doctor_id, updates)
    except ValueError as exc:
        message = str(exc)
        status_code = 404 if "not found" in message.lower() else 400
        raise HTTPException(
            status_code=status_code,
            detail=message,
        ) from None


@router.patch(
    "/doctors/{doctor_id}/toggle",
    summary="Activate/deactivate doctor",
    dependencies=[Depends(require_admin)],
)
async def toggle_doctor_endpoint(doctor_id: str, request: Request):
    """Set or flip a doctor's bookability.

    The admin UI sends ``{"activate": false}`` when deactivating; omitting the
    body (or the key) flips the current state.
    """

    activate: bool | None = None

    if await request.body():
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="Invalid JSON request body",
            ) from None

        if isinstance(body, dict) and "activate" in body:
            activate = body["activate"]
            if not isinstance(activate, bool):
                raise HTTPException(
                    status_code=400,
                    detail="'activate' must be a boolean",
                )

    try:
        return await toggle_doctor_status(doctor_id, activate)
    except ValueError as exc:
        raise HTTPException(
            status_code=404 if "not found" in str(exc).lower() else 409,
            detail=str(exc),
        ) from exc


@router.get(
    "/doctor-activations/pending",
    summary="List doctors awaiting activation",
    dependencies=[Depends(require_admin)],
)
async def admin_pending_activations(
    limit: int = QueryParam(default=50, ge=1, le=200),
) -> dict:
    """List approved doctors whose activation email may not have arrived.

    Recovery path for a failed post-commit email: the account and its invitation
    remain valid, so re-issuing is possible without recreating the account.
    """
    try:
        pending = await pending_activation_deliveries(limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {"pending": pending}


@router.post(
    "/doctors/{doctor_id}/reissue-activation",
    summary="Re-issue a doctor activation link",
    dependencies=[Depends(require_admin)],
)
async def admin_reissue_activation(doctor_id: UUID) -> dict:
    """Invalidate outstanding activation tokens and email a fresh one."""
    try:
        return await reissue_activation_invitation(str(doctor_id))
    except ValueError as exc:
        raise _application_http_error(exc) from None


@router.get(
    "/patients",
    summary="List all patients",
    dependencies=[Depends(require_admin)],
)
async def list_patients_endpoint():
    """List patients."""

    patients = await list_patients()

    return {"patients": patients}


@router.get(
    "/appointments",
    summary="List all appointments",
    dependencies=[Depends(require_admin)],
)
async def list_appointments_endpoint(
    status: str = "",
    doctor_id: str = "",
    patient_id: str = "",
    start_date: str = "",
    end_date: str = "",
):
    """List appointments with optional filters."""

    session_factory = get_session_factory()

    async with session_factory() as session:
        query = select(Appointment)

        if status:
            try:
                status_enum = AppointmentStatus(status)
                query = query.where(Appointment.status == status_enum)
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid appointment status",
                ) from None

        if doctor_id:
            query = query.where(Appointment.doctor_id == doctor_id)

        if patient_id:
            query = query.where(Appointment.patient_id == patient_id)

        if start_date:
            try:
                start_dt = datetime.strptime(
                    start_date,
                    "%Y-%m-%d",
                ).date()
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid start_date. Expected YYYY-MM-DD.",
                ) from None

            query = query.where(Appointment.date >= start_dt)

        if end_date:
            try:
                end_dt = datetime.strptime(
                    end_date,
                    "%Y-%m-%d",
                ).date()
            except ValueError:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid end_date. Expected YYYY-MM-DD.",
                ) from None

            query = query.where(Appointment.date <= end_dt)

        result = await session.execute(
            query.order_by(
                Appointment.date.desc(),
                Appointment.created_at.desc(),
            )
        )

        appointments = result.scalars().all()

        return {
            "appointments": [
                {
                    "id": str(appointment.id),
                    "doctor_id": str(appointment.doctor_id),
                    "patient_id": str(appointment.patient_id),
                    "date": (
                        appointment.date.date().isoformat()
                        if isinstance(appointment.date, datetime)
                        else (
                            appointment.date.isoformat()
                            if hasattr(appointment.date, "isoformat")
                            else str(appointment.date)
                        )
                    ),
                    "time": (
                        str(appointment.appointment_time)
                        if appointment.appointment_time
                        else "unknown"
                    ),
                    "status": (
                        appointment.status.value
                        if hasattr(appointment.status, "value")
                        else str(appointment.status)
                    ),
                    "reason": appointment.reason or "",
                    "history": (
                        json.loads(appointment.history)
                        if isinstance(appointment.history, str)
                        else (appointment.history or [])
                    ),
                    "startsAt": (
                        appointment.starts_at.isoformat() if appointment.starts_at else None
                    ),
                    "endsAt": (appointment.ends_at.isoformat() if appointment.ends_at else None),
                }
                for appointment in appointments
            ]
        }


@router.get(
    "/doctor-applications",
    summary="List doctor applications",
    dependencies=[Depends(require_admin)],
)
async def admin_list_doctor_applications(
    status: str | None = None,
    specialization: str = "",
    limit: int = QueryParam(default=50, ge=1, le=100),
    offset: int = QueryParam(default=0, ge=0),
) -> dict:
    """List application metadata with bounded filtering and pagination."""
    try:
        return await list_doctor_applications(
            status=status,
            specialization=specialization,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get(
    "/doctor-applications/{application_id}",
    summary="Get doctor application details",
    dependencies=[Depends(require_admin)],
)
async def admin_get_doctor_application(application_id: UUID) -> dict:
    """Return applicant details and document metadata without storage paths."""
    application = await get_doctor_application(str(application_id))
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return application


@router.get(
    "/doctor-applications/{application_id}/documents/{document_id}",
    summary="Download private application evidence",
    dependencies=[Depends(require_admin)],
)
async def admin_get_application_document(
    application_id: UUID,
    document_id: UUID,
) -> FileResponse:
    """Serve a private PDF only to an authorized administrator."""
    async with get_session_factory()() as session:
        result = await session.execute(
            select(DoctorApplicationDocument).where(
                DoctorApplicationDocument.id == document_id,
                DoctorApplicationDocument.application_id == application_id,
            )
        )
        document = result.scalar_one_or_none()

    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        path = resolve_stored_document(document.storage_filename)
    except ValueError:
        raise HTTPException(status_code=404, detail="Document not found") from None

    if not path.is_file():
        raise HTTPException(status_code=404, detail="Document not found")

    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"application-document-{document.id}.pdf",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch(
    "/doctor-applications/{application_id}/review",
    summary="Mark application under review",
)
async def admin_mark_application_under_review(
    application_id: UUID,
    administrator: User = Depends(require_admin),
) -> dict:
    try:
        return await mark_doctor_application_under_review(
            str(application_id),
            administrator.id,
        )
    except ValueError as exc:
        raise _application_http_error(exc) from None


@router.post(
    "/doctor-applications/{application_id}/request-information",
    summary="Request more application information",
)
async def admin_request_application_information(
    application_id: UUID,
    payload: ApplicationMessage,
    administrator: User = Depends(require_admin),
) -> dict:
    try:
        return await request_more_information(
            str(application_id),
            administrator.id,
            payload.message,
        )
    except ValueError as exc:
        raise _application_http_error(exc) from None


@router.post(
    "/doctor-applications/{application_id}/credentials-verification",
    summary="Record credentials evidence review",
)
async def admin_verify_application_credentials(
    application_id: UUID,
    payload: CredentialVerification,
    administrator: User = Depends(require_admin),
) -> dict:
    try:
        return await verify_doctor_application_credentials(
            str(application_id),
            administrator.id,
            payload.verified,
        )
    except ValueError as exc:
        raise _application_http_error(exc) from None


@router.post(
    "/doctors/{doctor_id}/credentials-verification",
    summary="Verify or revoke clinical credentials on a doctor profile",
)
async def admin_verify_doctor_profile_credentials(
    doctor_id: UUID,
    payload: CredentialVerification,
    administrator: User = Depends(require_admin),
) -> dict:
    """Explicitly record attributable clinical verification for legacy/direct doctor profiles."""
    try:
        return await verify_doctor_profile_credentials(
            str(doctor_id),
            administrator.id,
            payload.verified,
        )
    except ValueError as exc:
        raise _application_http_error(exc) from None


@router.post(
    "/doctor-applications/{application_id}/approve",
    summary="Approve application and create inactive doctor account",
)
async def admin_approve_doctor_application(
    application_id: UUID,
    administrator: User = Depends(require_admin),
) -> dict:
    try:
        return await approve_doctor_application(
            str(application_id),
            administrator.id,
        )
    except ValueError as exc:
        raise _application_http_error(exc) from None


@router.post(
    "/doctor-applications/{application_id}/reject",
    summary="Reject doctor application",
)
async def admin_reject_doctor_application(
    application_id: UUID,
    payload: ApplicationRejection,
    administrator: User = Depends(require_admin),
) -> dict:
    try:
        return await reject_doctor_application(
            str(application_id),
            administrator.id,
            payload.reason,
        )
    except ValueError as exc:
        raise _application_http_error(exc) from None
