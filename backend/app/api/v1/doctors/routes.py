"""Doctor management routes."""

import json
import uuid
from datetime import UTC, datetime
from datetime import date as _date_type
from datetime import time as _time_type

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, text

from app.core.dependencies import get_current_user
from app.db.session import get_session_factory
from app.models.appointment import Appointment, AppointmentStatus
from app.models.user import DoctorProfile, User, UserRole
from app.schemas.base import BaseResponse
from app.services.appointment_service import (
    HOURS_PER_DAY,
    MINUTES_PER_HOUR,
    AppointmentServiceError,
    AppointmentTimezoneError,
    _parse_unavailable_dates,
    _utc_starts_ends,
    validate_slot_minutes,
)
from app.services.auth_service import (
    get_doctor as get_doctor_service,
)
from app.services.auth_service import (
    list_doctors as list_doctors_service,
)

router = APIRouter(prefix="/doctors", tags=["Doctors"])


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


def _parse_uuid(value: str, label: str = "ID") -> uuid.UUID:
    """Parse a UUID string cleanly, raising 400 on malformed values."""
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"Invalid {label}") from None


async def _get_doctor_profile_for_user(session, user_id: uuid.UUID) -> DoctorProfile:
    """Resolve the DoctorProfile belonging to the authenticated doctor user."""
    result = await session.execute(select(DoctorProfile).where(DoctorProfile.user_id == user_id))
    profile = result.scalar_one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Doctor profile not found")
    return profile


async def _get_doctor_appointment(
    session,
    doctor_id: uuid.UUID,
    appt_uuid: uuid.UUID,
) -> Appointment:
    """Fetch an appointment and verify it belongs to the specified doctor."""
    result = await session.execute(select(Appointment).where(Appointment.id == appt_uuid))
    apt = result.scalar_one_or_none()
    if not apt:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if apt.doctor_id != doctor_id:
        raise HTTPException(status_code=403, detail="Not your appointment")
    return apt


def _validate_availability_windows(availability: list[dict], slot_minutes: int) -> None:
    """Ensure every enabled availability window is ordered and fits at least one slot."""
    for day in availability:
        if not day.get("enabled", True):
            continue
        start_str = day.get("start", "00:00")
        end_str = day.get("end", "23:59")
        start_h, start_m = map(int, start_str.split(":"))
        end_h, end_m = map(int, end_str.split(":"))
        start_min = start_h * MINUTES_PER_HOUR + start_m
        end_min = end_h * MINUTES_PER_HOUR + end_m
        if end_min <= start_min:
            raise HTTPException(status_code=400, detail="End time must be after start time")
        if end_min - start_min < slot_minutes:
            raise HTTPException(
                status_code=400,
                detail=f"Each working window must fit at least one {slot_minutes}-minute slot",
            )


def _parse_reschedule_datetime(body: dict) -> tuple[str, str, _date_type, _time_type]:
    """Extract and validate reschedule date and HH:MM time from request payload."""
    new_date = body.get("date")
    new_time_str = body.get("time")

    if not new_date or not new_time_str:
        raise HTTPException(status_code=400, detail="Missing date or time")

    try:
        target_date = _date_type.fromisoformat(new_date)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="Invalid date format; expected YYYY-MM-DD"
        ) from None

    try:
        hour, minute = map(int, new_time_str.split(":"))
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid time format; expected HH:MM") from None

    if not (0 <= hour < HOURS_PER_DAY and 0 <= minute < MINUTES_PER_HOUR):
        raise HTTPException(status_code=400, detail="Invalid time format; expected HH:MM")

    return new_date, new_time_str, target_date, _time_type(hour=hour, minute=minute)


def _validate_doctor_reschedule_window(
    doctor: DoctorProfile,
    target_date: _date_type,
    new_date: str,
    new_time: _time_type,
    slot_minutes: int,
) -> None:
    """Validate that target_date and new_time fall inside an active working window."""
    js_day = (target_date.weekday() + 1) % 7
    availability = (
        json.loads(doctor.availability)
        if isinstance(doctor.availability, str)
        else doctor.availability
    )
    day_config = next(
        (d for d in availability if d.get("day") == js_day and d.get("enabled", True)),
        None,
    )
    if not day_config:
        raise HTTPException(status_code=400, detail="Doctor not working on this date")

    if new_date in _parse_unavailable_dates(doctor.unavailable_dates):
        raise HTTPException(status_code=400, detail="Doctor unavailable on this date")

    sh, sm = map(int, day_config["start"].split(":"))
    eh, em = map(int, day_config["end"].split(":"))
    new_local_min = new_time.hour * MINUTES_PER_HOUR + new_time.minute
    if (
        new_local_min < sh * MINUTES_PER_HOUR + sm
        or new_local_min + slot_minutes > eh * MINUTES_PER_HOUR + em
    ):
        raise HTTPException(status_code=400, detail="Outside working hours")


async def _ensure_no_overlap(
    session,
    apt: Appointment,
    new_utc: datetime,
    new_ends_at: datetime,
) -> None:
    """Reject reschedule if another active appointment overlaps the new UTC window."""
    result2 = await session.execute(
        select(Appointment)
        .where(Appointment.doctor_id == apt.doctor_id)
        .where(
            Appointment.status.in_(
                [AppointmentStatus.SCHEDULED.value, AppointmentStatus.RESCHEDULED.value]
            )
        )
        .where(Appointment.id != apt.id)  # Exclude the appointment being rescheduled
        .where(Appointment.starts_at < new_ends_at)
        .where(Appointment.ends_at > new_utc)
    )
    if result2.scalars().first() is not None:
        raise HTTPException(status_code=409, detail="Time slot overlaps with existing appointment")


@router.get("", summary="List doctors (public)")
async def list_doctors(search_query: str = "", specialization: str = ""):
    """List all bookable doctors (public) with optional search and filtering."""
    doctors = await list_doctors_service(
        search_query=search_query, specialization_filter=specialization
    )
    return {"doctors": doctors}


@router.get("/me/availability", summary="Get my availability")
async def get_my_availability(user: User = Depends(get_current_user)):
    """Get the current user's availability as a doctor."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.DOCTOR.value:
        raise HTTPException(status_code=403, detail="Doctor role required")

    sf = get_session_factory()
    async with sf() as session:
        profile = await _get_doctor_profile_for_user(session, user.id)

    doctor = await get_doctor_service(str(profile.id), require_bookable=False)
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor profile not found")

    return {"availability": doctor}


@router.put("/me/availability", summary="Update my availability")
async def update_my_availability(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Update the current doctor's availability."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.DOCTOR.value:
        raise HTTPException(status_code=403, detail="Doctor role required")

    body = await request.json()
    availability = body.get("availability", [])
    slot_minutes = body.get("slot_minutes", 30)

    try:
        validate_slot_minutes(slot_minutes)
    except AppointmentServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    try:
        sf = get_session_factory()
        async with sf() as session:
            doctor = await _get_doctor_profile_for_user(session, user.id)

            if availability:
                _validate_availability_windows(availability, slot_minutes)

            doctor.availability = (
                json.dumps(availability) if not isinstance(availability, str) else availability
            )
            doctor.slot_minutes = slot_minutes
            if "unavailableDates" in body or "unavailable_dates" in body:
                raw_unavail = body.get("unavailableDates", body.get("unavailable_dates", []))
                doctor.unavailable_dates = (
                    json.dumps(raw_unavail) if not isinstance(raw_unavail, str) else raw_unavail
                )
            await session.commit()

    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Internal server error") from exc

    return {"availability": availability, "slot_minutes": slot_minutes}


@router.get("/me/appointments", summary="My appointments")
async def get_my_appointments(user: User = Depends(get_current_user)):
    """Get the current doctor's appointments."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.DOCTOR.value:
        raise HTTPException(status_code=403, detail="Doctor role required")

    sf = get_session_factory()
    async with sf() as session:
        result = await session.execute(
            select(DoctorProfile).where(DoctorProfile.user_id == user.id)
        )
        profile = result.scalar_one_or_none()
        if not profile:
            return {"appointments": []}

        appoint_result = await session.execute(
            select(Appointment)
            .where(Appointment.doctor_id == profile.id)
            .order_by(Appointment.date.desc(), Appointment.created_at.desc())
        )
        appointments = appoint_result.scalars().all()

    return {
        "appointments": [
            {
                "id": str(a.id),
                "doctorId": str(a.doctor_id),
                "patientId": str(a.patient_id),
                "date": (
                    a.date.date().isoformat()
                    if isinstance(a.date, datetime)
                    else a.date.isoformat()
                ),
                "time": (
                    a.appointment_time.strftime("%H:%M")
                    if hasattr(a.appointment_time, "strftime")
                    else str(a.appointment_time)[:5]
                ),
                "status": a.status.value if hasattr(a.status, "value") else str(a.status),
                "reason": a.reason or "",
                "createdAt": a.created_at.isoformat() if a.created_at else "",
                "history": _parse_history(a.history),
            }
            for a in appointments
        ]
    }


@router.get("/{doctor_id}", summary="Get doctor profile")
async def get_doctor(doctor_id: str):
    """Get doctor profile by ID."""
    doctor = await get_doctor_service(doctor_id)
    if not doctor:
        raise HTTPException(status_code=404, detail="Doctor not found")
    return {"doctor": doctor}


@router.patch("/{appointment_id}/complete", summary="Mark appointment complete")
async def mark_complete(
    appointment_id: str,
    user: User = Depends(get_current_user),
):
    """Mark an appointment as complete (doctor only)."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.DOCTOR.value:
        raise HTTPException(status_code=403, detail="Doctor role required")

    appt_uuid = _parse_uuid(appointment_id, "appointment_id")

    try:
        sf = get_session_factory()
        async with sf() as session:
            profile = await _get_doctor_profile_for_user(session, user.id)
            apt = await _get_doctor_appointment(session, profile.id, appt_uuid)
            history = _parse_history(apt.history)
            history.append(
                {
                    "status": "Completed",
                    "at": datetime.now(UTC).isoformat(),
                    "note": "Appointment marked complete by doctor",
                }
            )
            apt.status = AppointmentStatus.COMPLETED.value
            apt.history = json.dumps(history)
            session.add(apt)
            await session.flush()
            await session.commit()
            await session.refresh(apt)
            return BaseResponse(content={"appointment": {"id": str(apt.id), "status": apt.status}})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Internal server error") from exc


@router.patch("/{appointment_id}/reschedule", summary="Reschedule appointment")
async def reschedule_appointment_endpoint(
    appointment_id: str,
    request: Request,
    user: User = Depends(get_current_user),
):
    """Reschedule an appointment (doctor only)."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.DOCTOR.value:
        raise HTTPException(status_code=403, detail="Doctor role required")

    appt_uuid = _parse_uuid(appointment_id, "appointment_id")

    try:
        sf = get_session_factory()
        async with sf() as session:
            doctor = await _get_doctor_profile_for_user(session, user.id)
            apt = await _get_doctor_appointment(session, doctor.id, appt_uuid)

            body = await request.json()
            new_date, new_time_str, target_date, new_time = _parse_reschedule_datetime(body)

            tz_name = getattr(doctor, "timezone_name", "UTC") or "UTC"
            try:
                new_utc, new_ends_at = _utc_starts_ends(
                    target_date, new_time, apt.slot_minutes, tz_name
                )
            except AppointmentTimezoneError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None

            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:doctor_id))"),
                {"doctor_id": str(apt.doctor_id)},
            )

            _validate_doctor_reschedule_window(
                doctor, target_date, new_date, new_time, apt.slot_minutes
            )
            await _ensure_no_overlap(session, apt, new_utc, new_ends_at)

            history = _parse_history(apt.history)
            history.append(
                {
                    "status": "Rescheduled",
                    "at": datetime.now(UTC).isoformat(),
                    "note": f"Rescheduled to {new_date} at {new_time_str}",
                }
            )
            apt.previous_slot_date = apt.date.date() if isinstance(apt.date, datetime) else apt.date
            apt.previous_slot_time = apt.appointment_time
            apt.date = target_date
            apt.appointment_time = new_time
            apt.starts_at = new_utc
            apt.ends_at = new_ends_at
            apt.status = AppointmentStatus.RESCHEDULED.value
            apt.history = json.dumps(history)

            session.add(apt)
            await session.flush()
            await session.commit()
            await session.refresh(apt)
            return BaseResponse(content={"appointment": {"id": str(apt.id), "status": apt.status}})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Internal server error") from exc


@router.patch("/{appointment_id}/cancel", summary="Cancel appointment")
async def cancel_appointment_endpoint(
    appointment_id: str,
    user: User = Depends(get_current_user),
):
    """Cancel an appointment (doctor only)."""
    role_val = getattr(user.role, "value", str(user.role))
    if role_val != UserRole.DOCTOR.value:
        raise HTTPException(status_code=403, detail="Doctor role required")

    appt_uuid = _parse_uuid(appointment_id, "appointment_id")

    try:
        sf = get_session_factory()
        async with sf() as session:
            profile = await _get_doctor_profile_for_user(session, user.id)
            apt = await _get_doctor_appointment(session, profile.id, appt_uuid)

            history = _parse_history(apt.history)
            history.append(
                {
                    "status": "Cancelled",
                    "at": datetime.now(UTC).isoformat(),
                    "note": "Appointment cancelled by doctor",
                }
            )
            apt.status = AppointmentStatus.CANCELLED.value
            apt.history = json.dumps(history)

            session.add(apt)
            await session.flush()
            await session.commit()
            await session.refresh(apt)
            return BaseResponse(content={"appointment": {"id": str(apt.id), "status": apt.status}})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Internal server error") from exc
