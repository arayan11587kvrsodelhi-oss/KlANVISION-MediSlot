"""Appointment management routes."""

import json
import uuid
from datetime import UTC, datetime, timedelta
from datetime import date as _date_type
from datetime import time as _time_type

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from app.core.dependencies import get_current_user
from app.db.session import get_session_factory
from app.models.appointment import Appointment, AppointmentStatus
from app.models.user import DoctorProfile, PatientProfile, User, UserRole
from app.services.appointment_service import (
    CANCEL_WINDOW_HOURS,
    HOURS_PER_DAY,
    MINUTES_PER_HOUR,
    AppointmentNotFoundError,
    AppointmentOverlapError,
    AppointmentServiceError,
    AppointmentTimezoneError,
    _parse_availability,
    _parse_unavailable_dates,
    _utc_starts_ends,
    book_appointment,
    get_available_slots,
)

router = APIRouter(prefix="/appointments", tags=["Appointments"])


def _parse_history(raw_history: object) -> list[dict]:
    """Normalize Appointment.history from JSON string or list to list of dicts."""
    if isinstance(raw_history, list):
        return raw_history
    if isinstance(raw_history, str):
        try:
            parsed = json.loads(raw_history)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def _serialize_appointment(a: Appointment) -> dict:
    """Serialize an Appointment ORM model for both API and frontend consumers."""
    date_str = (
        a.date.date().isoformat()
        if isinstance(a.date, datetime)
        else (a.date.isoformat() if hasattr(a.date, "isoformat") else str(a.date))
    )
    time_str = (
        a.appointment_time.strftime("%H:%M")
        if hasattr(a.appointment_time, "strftime")
        else (str(a.appointment_time)[:5] if a.appointment_time else "unknown")
    )
    status_str = a.status.value if hasattr(a.status, "value") else str(a.status)
    return {
        "id": str(a.id),
        "doctorId": str(a.doctor_id),
        "patientId": str(a.patient_id),
        "doctor_id": str(a.doctor_id),
        "patient_id": str(a.patient_id),
        "date": date_str,
        "time": time_str,
        "status": status_str,
        "reason": a.reason or "",
        "createdAt": a.created_at.isoformat() if a.created_at else "",
        "history": _parse_history(a.history),
        "startsAt": a.starts_at.isoformat() if a.starts_at else None,
        "endsAt": a.ends_at.isoformat() if a.ends_at else None,
    }


def _parse_uuid(value: str, label: str = "ID") -> uuid.UUID:
    """Parse a UUID string cleanly, raising 400 on malformed values."""
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"Invalid {label}") from None


def _parse_iso_date(date_str: str) -> _date_type:
    """Parse a YYYY-MM-DD date string or raise HTTP 400."""
    try:
        return _date_type.fromisoformat(date_str)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="Invalid date format; expected YYYY-MM-DD"
        ) from None


def _parse_hhmm_time(time_str: str) -> _time_type:
    """Parse an HH:MM 24-hour time string or raise HTTP 400."""
    try:
        hour, minute = map(int, time_str.split(":"))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid time format; expected HH:MM") from None

    if not (0 <= hour < HOURS_PER_DAY and 0 <= minute < MINUTES_PER_HOUR):
        raise HTTPException(status_code=400, detail="Invalid time format; expected HH:MM")

    return _time_type(hour=hour, minute=minute)


def _validate_doctor_reschedule_slot(
    doctor: DoctorProfile,
    target_date: _date_type,
    target_time: _time_type,
    slot_minutes: int,
) -> tuple[datetime, datetime]:
    """Compute UTC bounds and verify the doctor is available on the target date."""
    tz_name = getattr(doctor, "timezone_name", None) or "UTC"
    try:
        utc_start, utc_end = _utc_starts_ends(target_date, target_time, slot_minutes, tz_name)
    except AppointmentTimezoneError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    if target_date.isoformat() in _parse_unavailable_dates(doctor.unavailable_dates):
        raise HTTPException(status_code=400, detail="Doctor unavailable on this date")

    availability = _parse_availability(doctor.availability)
    weekday = (target_date.weekday() + 1) % 7
    if not any(
        isinstance(w, dict) and w.get("day") == weekday and w.get("enabled", True)
        for w in availability
    ):
        raise HTTPException(status_code=400, detail="Doctor not working on this date")

    return utc_start, utc_end


@router.get("", summary="List appointments")
async def list_appointments(
    request: Request,
    user: User = Depends(get_current_user),
):
    """List appointments for the authenticated patient."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.PATIENT.value:
        raise HTTPException(status_code=403, detail="Patient role required")

    sf = get_session_factory()
    async with sf() as session:
        result = await session.execute(
            select(PatientProfile).where(PatientProfile.user_id == user.id)
        )
        patient = result.scalar_one_or_none()
        if not patient:
            return {"appointments": []}

        appoint_result = await session.execute(
            select(Appointment)
            .where(Appointment.patient_id == patient.id)
            .order_by(Appointment.date.desc(), Appointment.created_at.desc())
        )
        appointments = appoint_result.scalars().all()

    return {"appointments": [_serialize_appointment(a) for a in appointments]}


@router.post("", summary="Create appointment")
async def create_appointment(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Create a new appointment using the appointment service."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.PATIENT.value:
        raise HTTPException(status_code=403, detail="Patient role required")

    body = await request.json()
    date_str = body.get("date") or body.get("date_val")
    time_str = body.get("time") or body.get("time_val")
    reason = body.get("reason", "")
    doctor_id_raw = body.get("doctor_id")

    if not date_str or not time_str:
        raise HTTPException(status_code=400, detail="Missing date or time")
    if not doctor_id_raw:
        raise HTTPException(status_code=400, detail="Missing doctor_id")

    doctor_uuid = _parse_uuid(doctor_id_raw, "doctor_id")

    target_date = _parse_iso_date(date_str)
    target_time = _parse_hhmm_time(time_str)

    sf = get_session_factory()
    async with sf() as session:
        result = await session.execute(
            select(PatientProfile).where(PatientProfile.user_id == user.id)
        )
        patient = result.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")

        doc_result = await session.execute(
            select(DoctorProfile).where(DoctorProfile.id == doctor_uuid)
        )
        doctor = doc_result.scalar_one_or_none()
        slot_minutes = doctor.slot_minutes if doctor and doctor.slot_minutes else 30

        try:
            appointment = await book_appointment(
                session=session,
                doctor_id=doctor_uuid,
                patient_id=patient.id,
                date_val=target_date,
                time_val=target_time,
                reason=reason,
                slot_minutes=slot_minutes,
            )
        except AppointmentNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        except AppointmentOverlapError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        except AppointmentTimezoneError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except AppointmentServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

    return {"appointment": _serialize_appointment(appointment)}


@router.patch("/{appointment_id}/cancel", summary="Cancel appointment")
async def cancel_patient_appointment(
    appointment_id: str,
    request: Request,
    user: User = Depends(get_current_user),
):
    """Cancel an appointment belonging to the authenticated patient (enforcing 2-hour window)."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.PATIENT.value:
        raise HTTPException(status_code=403, detail="Patient role required")

    appt_uuid = _parse_uuid(appointment_id, "appointment_id")
    note = ""
    if await request.body():
        try:
            body = await request.json()
            if isinstance(body, dict) and body.get("note"):
                note = str(body["note"]).strip()
        except ValueError:
            pass

    sf = get_session_factory()
    async with sf() as session:
        patient_res = await session.execute(
            select(PatientProfile).where(PatientProfile.user_id == user.id)
        )
        patient = patient_res.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")

        appt_res = await session.execute(select(Appointment).where(Appointment.id == appt_uuid))
        apt = appt_res.scalar_one_or_none()
        if not apt:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if apt.patient_id != patient.id:
            raise HTTPException(status_code=403, detail="Not your appointment")
        if apt.status in (AppointmentStatus.CANCELLED.value, AppointmentStatus.COMPLETED.value):
            raise HTTPException(status_code=409, detail="Appointment cannot be cancelled")

        now = datetime.now(UTC)
        starts_at = apt.starts_at
        if starts_at.tzinfo is None:
            starts_at = starts_at.replace(tzinfo=UTC)
        if starts_at - now < timedelta(hours=CANCEL_WINDOW_HOURS):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot cancel within {CANCEL_WINDOW_HOURS} hours of the appointment",
            )

        history = _parse_history(apt.history)
        history.append(
            {
                "status": "Cancelled",
                "at": now.isoformat(),
                "note": note or "Cancelled by patient",
            }
        )
        apt.status = AppointmentStatus.CANCELLED.value
        apt.history = json.dumps(history)
        session.add(apt)
        await session.commit()
        await session.refresh(apt)

    return {"status": "Cancelled", "appointment": _serialize_appointment(apt)}


@router.patch("/{appointment_id}/reschedule", summary="Reschedule appointment")
async def reschedule_patient_appointment(
    appointment_id: str,
    request: Request,
    user: User = Depends(get_current_user),
):
    """Reschedule a patient's appointment within doctor availability and overlap guards."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.PATIENT.value:
        raise HTTPException(status_code=403, detail="Patient role required")

    appt_uuid = _parse_uuid(appointment_id, "appointment_id")
    body = await request.json()
    new_date_str = body.get("date")
    new_time_str = body.get("time")
    if not new_date_str or not new_time_str:
        raise HTTPException(status_code=400, detail="Missing date or time")

    target_date = _parse_iso_date(new_date_str)
    target_time = _parse_hhmm_time(new_time_str)

    sf = get_session_factory()
    async with sf() as session:
        patient_res = await session.execute(
            select(PatientProfile).where(PatientProfile.user_id == user.id)
        )
        patient = patient_res.scalar_one_or_none()
        if not patient:
            raise HTTPException(status_code=404, detail="Patient profile not found")

        appt_res = await session.execute(
            select(Appointment).where(Appointment.id == appt_uuid).with_for_update()
        )
        apt = appt_res.scalar_one_or_none()
        if not apt:
            raise HTTPException(status_code=404, detail="Appointment not found")
        if apt.patient_id != patient.id:
            raise HTTPException(status_code=403, detail="Not your appointment")
        if apt.status in (AppointmentStatus.CANCELLED.value, AppointmentStatus.COMPLETED.value):
            raise HTTPException(status_code=409, detail="Appointment cannot be rescheduled")

        doc_res = await session.execute(
            select(DoctorProfile).where(DoctorProfile.id == apt.doctor_id)
        )
        doctor = doc_res.scalar_one_or_none()
        if not doctor:
            raise HTTPException(status_code=404, detail="Doctor profile not found")

        utc_start, utc_end = _validate_doctor_reschedule_slot(
            doctor, target_date, target_time, apt.slot_minutes
        )

        overlap_res = await session.execute(
            select(Appointment)
            .where(
                Appointment.doctor_id == apt.doctor_id,
                Appointment.id != apt.id,
                Appointment.status.in_(
                    [AppointmentStatus.SCHEDULED.value, AppointmentStatus.RESCHEDULED.value]
                ),
                Appointment.starts_at < utc_end,
                Appointment.ends_at > utc_start,
            )
            .with_for_update()
        )
        if overlap_res.scalars().first() is not None:
            raise HTTPException(
                status_code=409, detail="Time slot overlaps with existing appointment"
            )

        history = _parse_history(apt.history)
        history.append(
            {
                "status": "Rescheduled",
                "at": datetime.now(UTC).isoformat(),
                "note": f"Rescheduled to {new_date_str} at {new_time_str}",
            }
        )
        apt.previous_slot_date = apt.date.date() if isinstance(apt.date, datetime) else apt.date
        apt.previous_slot_time = apt.appointment_time
        apt.date = target_date
        apt.appointment_time = target_time
        apt.starts_at = utc_start
        apt.ends_at = utc_end
        apt.status = AppointmentStatus.RESCHEDULED.value
        apt.history = json.dumps(history)

        session.add(apt)
        await session.commit()
        await session.refresh(apt)

    return {"status": "Rescheduled", "appointment": _serialize_appointment(apt)}


@router.get("/doctors/{doctor_id}/slots", summary="Get available slots for a doctor on a date")
async def get_doctor_slots(doctor_id: str, target_date: str):
    """Get available time slots for a doctor on a specific date."""
    doctor_uuid = _parse_uuid(doctor_id, "doctor_id")
    sf = get_session_factory()
    async with sf() as session:
        doc_res = await session.execute(
            select(DoctorProfile).where(DoctorProfile.id == doctor_uuid)
        )
        doctor = doc_res.scalar_one_or_none()
        slot_minutes = doctor.slot_minutes if doctor and doctor.slot_minutes else 30
        slots = await get_available_slots(
            session, doctor_uuid, target_date, slot_minutes=slot_minutes
        )
    slot_infos = []
    for s in slots:
        start_str = (
            s["start"].strftime("%H:%M") if hasattr(s["start"], "strftime") else str(s["start"])
        )
        end_str = s["end"].strftime("%H:%M") if hasattr(s["end"], "strftime") else str(s["end"])
        slot_infos.append(
            {
                "time": start_str,
                "available": True,
                "label": s.get("label", f"{start_str}-{end_str}"),
            }
        )
    return {"slots": slot_infos}
