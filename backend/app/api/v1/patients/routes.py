"""Patient management routes."""

from fastapi import APIRouter, HTTPException, Request, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.user import User, UserRole
from app.db.session import get_session
from app.schemas.base import BaseResponse
from app.core.dependencies import get_current_user
from app.services.appointment_service import book_appointment

router = APIRouter(prefix="/patients", tags=["Patients"])


@router.get("/me", summary="Get my profile")
async def get_my_profile(user: User = Depends(get_current_user)):
    """Get the current patient's profile."""
    if user.role != UserRole.PATIENT:
        raise HTTPException(status_code=403, detail="Patient role required")

    # Get patient profile
    return {
        "id": str(user.id),
        "email": user.email,
        "role": user.role,
    }


@router.patch("/me", summary="Update my profile")
async def update_my_profile(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Update the current patient's profile."""
    if user.role != UserRole.PATIENT:
        raise HTTPException(status_code=403, detail="Patient role required")

    body = await request.json()
    full_name = body.get("full_name")
    phone = body.get("phone")
    date_of_birth = body.get("date_of_birth")

    from app.db.session import get_session_factory as get_sf
    from app.models.user import PatientProfile
    from datetime import datetime

    sf = get_sf()
    async with sf() as session:
        # Get the patient profile through the authenticated user
        result = await session.execute(select(PatientProfile).where(PatientProfile.user_id == user.id))
        patient = result.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")

        # Update allowed fields on PatientProfile
        if full_name is not None:
            patient.name = full_name
        if phone is not None:
            patient.phone = phone
        if date_of_birth is not None:
            # Validate date format
            try:
                if isinstance(date_of_birth, str):
                    patient.date_of_birth = datetime.fromisoformat(date_of_birth)
                else:
                    patient.date_of_birth = date_of_birth
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD")

        await session.commit()

    return {"full_name": patient.name, "phone": patient.phone, "date_of_birth": patient.date_of_birth.isoformat() if patient.date_of_birth else None}


@router.get("/me/appointments", summary="My appointments")
async def get_my_appointments(user: User = Depends(get_current_user)):
    """Get the current patient's appointments."""
    if user.role != UserRole.PATIENT:
        raise HTTPException(status_code=403, detail="Patient role required")

    from app.db.session import get_session_factory as get_sf
    from app.models.user import PatientProfile
    from app.models.appointment import Appointment

    sf = get_sf()
    async with sf() as session:
        # Get patient profile first
        result = await session.execute(select(PatientProfile).where(PatientProfile.user_id == user.id))
        patient = result.scalar_one_or_none()
        if not patient:
            return {"appointments": []}

        # Fetch appointments for this patient
        appoint_result = await session.execute(
            select(Appointment).where(Appointment.patient_id == patient.id)
        )
        appointments = appoint_result.scalars().all()

        return {
            "appointments": [
                {
                    "id": str(a.id),
                    "doctor_id": str(a.doctor_id),
                    "date": a.date.isoformat() if hasattr(a.date, 'isoformat') else str(a.date),
                    "time": str(a.appointment_time) if a.appointment_time else "unknown",
                    "status": a.status.value if hasattr(a.status, 'value') else str(a.status),
                    "reason": a.reason or "",
                }
                for a in appointments
            ]
        }


@router.post("/me/saved-doctors/{doctor_id}", summary="Save doctor")
async def save_doctor(
    doctor_id: str,
    user: User = Depends(get_current_user),
):
    """Save a doctor to the patient's saved doctors list."""
    if user.role != UserRole.PATIENT:
        raise HTTPException(status_code=403, detail="Patient role required")

    from app.db.session import get_session_factory as get_sf
    from app.models.user import SavedDoctor, PatientProfile, DoctorProfile, User as UserModel

    sf = get_sf()
    async with sf() as session:
        # Get the patient profile
        result = await session.execute(select(PatientProfile).where(PatientProfile.user_id == user.id))
        patient = result.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")

        # Check if already saved
        existing = (await session.execute(
            select(SavedDoctor).where(
                SavedDoctor.patient_id == patient.id,
                SavedDoctor.doctor_id == doctor_id
            )
        )).scalar_one_or_none()

        if existing:
            raise HTTPException(status_code=409, detail="Doctor already saved")

        # Save the doctor
        saved = SavedDoctor(
            patient_id=patient.id,
            doctor_id=doctor_id
        )
        session.add(saved)
        await session.commit()

    return {"message": f"Doctor {doctor_id} saved", "status": "saved"}


@router.delete("/me/saved-doctors/{doctor_id}", summary="Unsave doctor")
async def unsave_doctor(
    doctor_id: str,
    user: User = Depends(get_current_user),
):
    """Remove a saved doctor from the patient's list."""
    if user.role != UserRole.PATIENT:
        raise HTTPException(status_code=403, detail="Patient role required")

    from app.db.session import get_session_factory as get_sf
    from app.models.user import SavedDoctor, PatientProfile

    sf = get_sf()
    async with sf() as session:
        # Get the patient profile
        result = await session.execute(select(PatientProfile).where(PatientProfile.user_id == user.id))
        patient = result.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")

        # Remove the saved doctor
        await session.execute(
            select(SavedDoctor).where(
                SavedDoctor.patient_id == patient.id,
                SavedDoctor.doctor_id == doctor_id
            ).delete()
        )
        await session.commit()

    return {"message": f"Doctor {doctor_id} unsaved", "status": "unsaved"}
