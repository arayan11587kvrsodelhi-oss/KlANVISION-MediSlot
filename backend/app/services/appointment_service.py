
"""Appointment service with overlap prevention and timezone handling."""

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlmodel import select

from app.models.appointment import Appointment, AppointmentStatus
from app.models.user import DoctorProfile, PatientProfile


# Cancellation window: 2 hours before appointment.
CANCEL_WINDOW_HOURS = 2


class AppointmentServiceError(Exception):
    """Base exception for appointment service errors."""


class AppointmentOverlapError(AppointmentServiceError):
    """Raised when an appointment overlaps an existing appointment."""


class AppointmentCancellationWindowClosedError(AppointmentServiceError):
    """Raised when an appointment is too close to cancel."""


class AppointmentNotFoundError(AppointmentServiceError):
    """Raised when a doctor or patient cannot be found."""


class AppointmentTimezoneError(AppointmentServiceError):
    """Raised when a local time cannot be mapped unambiguously to UTC."""


def _is_bookable_doctor(doctor) -> bool:
    """Return True only for active doctors with administrator-verified credentials.

    Account activation (``is_active``) is intentionally insufficient on its own:
    the audit finding is that activation used to make a doctor bookable without
    any check of their medical registration evidence.
    """
    return bool(
        getattr(doctor, "is_active", False)
        and getattr(doctor, "credentials_verified", False)
    )


def _parse_unavailable_dates(raw_dates) -> list[str]:
    """Return unavailable_dates as a list of ISO date strings."""
    if isinstance(raw_dates, str):
        try:
            parsed = json.loads(raw_dates)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return list(raw_dates) if isinstance(raw_dates, list) else []


def _parse_availability(availability):
    """Return availability as a list of dictionaries."""
    if isinstance(availability, str):
        try:
            availability = json.loads(availability)
        except json.JSONDecodeError as exc:
            raise AppointmentServiceError(
                "Invalid doctor availability configuration."
            ) from exc

    if not isinstance(availability, list):
        raise AppointmentServiceError(
            "Doctor availability must be a list."
        )

    return availability


def validate_availability_time_slot(start_str, end_str, slot_minutes):
    """Validate that a working window can fit at least one appointment slot."""
    if slot_minutes <= 0:
        raise AppointmentServiceError("Slot duration must be positive.")

    try:
        start_h, start_m = map(int, start_str.split(":"))
        end_h, end_m = map(int, end_str.split(":"))
    except (ValueError, AttributeError) as exc:
        raise AppointmentServiceError(
            "Invalid availability time format. Expected HH:MM."
        ) from exc

    if not (0 <= start_h < 24 and 0 <= start_m < 60):
        raise AppointmentServiceError("Invalid availability start time.")

    if not (0 <= end_h < 24 and 0 <= end_m < 60):
        raise AppointmentServiceError("Invalid availability end time.")

    start_total = start_h * 60 + start_m
    end_total = end_h * 60 + end_m
    span = end_total - start_total

    if span <= 0:
        raise AppointmentServiceError(
            "End time must be after start time."
        )

    if span < slot_minutes:
        raise AppointmentServiceError(
            f"Each working window must fit at least one "
            f"{slot_minutes}-minute slot."
        )



def calculate_end_time(date_str, time_str, slot_minutes, tz_name="UTC"):
    """Calculate an appointment's end date and UTC end time.

    Kept for backward compatibility. New code should use
    :func:`_utc_starts_ends`.
    """
    if slot_minutes < 0:
        raise AppointmentServiceError(
            "Slot duration cannot be negative."
        )

    year, month, day = map(int, date_str.split("-"))
    hour, minute = map(int, time_str.split(":"))

    if tz_name and tz_name != "UTC":
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, TypeError):
            tz = timezone.utc

        start_local = datetime(
            year, month, day, hour, minute, tzinfo=tz
        )
        utc_start = start_local.astimezone(timezone.utc)
    else:
        utc_start = datetime(
            year, month, day, hour, minute,
            tzinfo=timezone.utc
        )

    utc_end = utc_start + timedelta(minutes=slot_minutes)
    return utc_start.date(), utc_end.time()


def _utc_starts_ends(local_date, local_time, slot_minutes, tz_name):
    """Convert a local appointment time into UTC start and end datetimes.

    Nonexistent and ambiguous daylight-saving times are rejected rather
    than silently assigning an incorrect UTC offset.
    """
    if slot_minutes <= 0:
        raise AppointmentServiceError("Slot duration must be positive.")

    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, TypeError):
        raise AppointmentTimezoneError(
            f"Unknown IANA timezone: {tz_name!r}"
        ) from None

    local_dt = datetime.combine(local_date, local_time)

    dt_fold0 = local_dt.replace(tzinfo=tz, fold=0)
    dt_fold1 = local_dt.replace(tzinfo=tz, fold=1)

    utc_fold0 = dt_fold0.astimezone(timezone.utc)
    utc_fold1 = dt_fold1.astimezone(timezone.utc)

    rt0 = utc_fold0.astimezone(tz).replace(tzinfo=None)
    rt1 = utc_fold1.astimezone(tz).replace(tzinfo=None)

    non_existent = rt0 != local_dt and rt1 != local_dt
    ambiguous = (
        rt0 == local_dt
        and rt1 == local_dt
        and utc_fold0 != utc_fold1
    )

    if non_existent:
        raise AppointmentTimezoneError(
            f"Local time {local_dt.isoformat()} does not exist "
            f"during the spring-forward transition in timezone "
            f"{tz_name}."
        )

    if ambiguous:
        raise AppointmentTimezoneError(
            f"Local time {local_dt.isoformat()} is ambiguous "
            f"in timezone {tz_name}. Choose a time with an "
            f"unambiguous UTC offset."
        )

    utc_start = utc_fold0 if rt0 == local_dt else utc_fold1
    utc_end = utc_start + timedelta(minutes=slot_minutes)

    return utc_start, utc_end


async def check_overlap_in_db(session, doctor_id, utc_start, utc_end):
    """Check whether an active appointment overlaps a UTC interval."""
    result = await session.execute(
        text(
            """
            SELECT 1
            FROM appointments
            WHERE doctor_id = :doc_id
              AND status IN ('Scheduled', 'Rescheduled')
              AND starts_at < :end_utc
              AND ends_at > :start_utc
            LIMIT 1
            """
        ),
        {
            "doc_id": str(doctor_id),
            "start_utc": utc_start,
            "end_utc": utc_end,
        },
    )

    return result.fetchone() is not None


def _get_enabled_windows(availability, weekday):
    """Return all enabled working windows for a weekday."""
    return [
        window
        for window in availability
        if isinstance(window, dict)
        and window.get("day") == weekday
        and window.get("enabled", True)
    ]


def _time_to_minutes(value):
    """Convert an HH:MM string to minutes after midnight."""
    hour, minute = map(int, value.split(":"))

    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("Invalid time")

    return hour * 60 + minute


async def get_available_slots(
    session,
    doctor_id,
    target_date,
    slot_minutes=30,
    clinic_tz_name=None,
):
    """Get available appointment slots across all working windows."""
    if slot_minutes <= 0:
        return []

    result = await session.execute(
        select(DoctorProfile).where(
            DoctorProfile.id == doctor_id
        )
    )
    doctor = result.scalar_one_or_none()

    if not doctor or not _is_bookable_doctor(doctor):
        return []

    try:
        availability = _parse_availability(doctor.availability)
    except AppointmentServiceError:
        return []

    if isinstance(target_date, datetime):
        target = target_date.date()
    elif isinstance(target_date, date):
        target = target_date
    else:
        try:
            target = date.fromisoformat(target_date)
        except (ValueError, TypeError):
            return []

    unavailable_dates = _parse_unavailable_dates(doctor.unavailable_dates)

    if target.isoformat() in unavailable_dates:
        return []

    weekday = (target.weekday() + 1) % 7
    day_windows = _get_enabled_windows(availability, weekday)

    if not day_windows:
        return []

    # Booking records store the appointment's local calendar date
    # separately from the UTC starts_at and ends_at timestamps.
    target_dt = datetime.combine(target, time.min)

    result = await session.execute(
        select(Appointment).where(
            Appointment.doctor_id == doctor_id,
            Appointment.date == target_dt,
            Appointment.status.in_(
                {"Scheduled", "Rescheduled"}
            ),
        )
    )

    existing_appointments = result.scalars().all()

    # Store actual occupied intervals, not artificial slot-sized blocks.
    occupied_intervals = []

    for appointment in existing_appointments:
        if appointment.appointment_time is None:
            continue

        appointment_start = (
            appointment.appointment_time.hour * 60
            + appointment.appointment_time.minute
        )
        appointment_duration = appointment.slot_minutes or slot_minutes

        occupied_intervals.append(
            (
                appointment_start,
                appointment_start + appointment_duration,
            )
        )

    slots_by_start = {}

    for window in day_windows:
        try:
            window_start = _time_to_minutes(window["start"])
            window_end = _time_to_minutes(window["end"])

            validate_availability_time_slot(
                window["start"],
                window["end"],
                slot_minutes,
            )
        except (KeyError, ValueError, AppointmentServiceError):
            continue

        current = window_start

        while current + slot_minutes <= window_end:
            slot_start = current
            slot_end = current + slot_minutes

            overlaps = any(
                occupied_start < slot_end
                and occupied_end > slot_start
                for occupied_start, occupied_end in occupied_intervals
            )

            if not overlaps:
                start_time = time(
                    hour=slot_start // 60,
                    minute=slot_start % 60,
                )
                end_time = time(
                    hour=slot_end // 60,
                    minute=slot_end % 60,
                )

                slots_by_start[slot_start] = {
                    "start": start_time,
                    "end": end_time,
                    "label": (
                        f"{start_time.strftime('%H:%M')}-"
                        f"{end_time.strftime('%H:%M')}"
                    ),
                }

            current += slot_minutes

    return [
        slots_by_start[key]
        for key in sorted(slots_by_start)
    ]


async def book_appointment(
    session,
    doctor_id,
    patient_id,
    date_val,
    time_val,
    reason,
    slot_minutes,
    clinic_tz_name: Optional[str] = None,
):
    """Book an appointment after validating availability and overlaps.

    The database exclusion constraint on appointment time intervals
    must remain enabled. It is the final protection against concurrent
    booking requests; SELECT FOR UPDATE alone cannot lock an empty range.
    """
    if slot_minutes <= 0:
        raise AppointmentServiceError(
            "Appointment duration must be positive."
        )

    result = await session.execute(
        select(DoctorProfile).where(
            DoctorProfile.id == doctor_id
        )
    )
    doctor = result.scalar_one_or_none()

    if not doctor:
        raise AppointmentNotFoundError("Doctor not found")

    if not _is_bookable_doctor(doctor):
        # Covers unverified credentials as well as administrative deactivation.
        raise AppointmentServiceError(
            "This doctor is not accepting bookings."
        )

    result = await session.execute(
        select(PatientProfile).where(
            PatientProfile.id == patient_id
        )
    )
    patient = result.scalar_one_or_none()

    if not patient:
        raise AppointmentNotFoundError("Patient not found")

    if not isinstance(date_val, date) or isinstance(date_val, datetime):
        raise AppointmentServiceError("Invalid appointment date.")

    if not isinstance(time_val, time):
        raise AppointmentServiceError("Invalid appointment time.")

    try:
        availability = _parse_availability(doctor.availability)
    except AppointmentServiceError:
        raise

    weekday = (date_val.weekday() + 1) % 7
    day_windows = _get_enabled_windows(availability, weekday)

    if not day_windows:
        raise AppointmentServiceError(
            "The doctor is not working on this day."
        )

    unavailable_dates = _parse_unavailable_dates(doctor.unavailable_dates)

    if date_val.isoformat() in unavailable_dates:
        raise AppointmentServiceError(
            "The doctor is unavailable on this date."
        )

    appointment_start = time_val.hour * 60 + time_val.minute
    appointment_end = appointment_start + slot_minutes

    # The requested appointment must fit entirely inside at least
    # one enabled working window and align with that window's slots.
    valid_window = False

    for window in day_windows:
        try:
            window_start = _time_to_minutes(window["start"])
            window_end = _time_to_minutes(window["end"])
        except (KeyError, ValueError, AttributeError):
            continue

        if (
            window_start <= appointment_start
            and appointment_end <= window_end
            and (appointment_start - window_start) % slot_minutes == 0
        ):
            valid_window = True
            break

    if not valid_window:
        raise AppointmentServiceError(
            "Selected time is outside the doctor's available working slots."
        )

    tz_name = (
        clinic_tz_name
        or getattr(doctor, "timezone_name", None)
        or "UTC"
    )

    try:
        utc_start, utc_end = _utc_starts_ends(
            date_val,
            time_val,
            slot_minutes,
            tz_name,
        )
    except AppointmentTimezoneError as exc:
        raise AppointmentTimezoneError(str(exc)) from exc

    # Lock matching existing rows. This helps coordinate updates to
    # existing appointments, but cannot protect an empty time range.
    # The database exclusion constraint is required for race safety.
    result = await session.execute(
        select(Appointment)
        .where(
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_(
                {"Scheduled", "Rescheduled"}
            ),
            Appointment.starts_at < utc_end,
            Appointment.ends_at > utc_start,
        )
        .with_for_update()
    )

    overlapping = result.scalars().all()

    if overlapping:
        raise AppointmentOverlapError(
            "This appointment time is already booked."
        )

    if await check_overlap_in_db(
        session,
        doctor_id,
        utc_start,
        utc_end,
    ):
        raise AppointmentOverlapError(
            "This appointment time is already booked."
        )

    appointment = Appointment(
        doctor_id=doctor_id,
        patient_id=patient_id,
        date=datetime.combine(date_val, time.min),
        appointment_time=time_val,
        slot_minutes=slot_minutes,
        status=AppointmentStatus.SCHEDULED,
        reason=(reason or "").strip(),
        history=json.dumps([
            {
                "status": "Scheduled",
                "at": datetime.now(timezone.utc).isoformat(),
                "note": "Booked online",
            }
        ]),
        starts_at=utc_start,
        ends_at=utc_end,
    )

    try:
        session.add(appointment)
        await session.flush()
        await session.commit()
        await session.refresh(appointment)
        return appointment

    except Exception as exc:
        await session.rollback()
        error_message = str(exc).lower()

        if (
            "exclusion constraint" in error_message
            or "appointments_no_overlap" in error_message
            or "overlap" in error_message
        ):
            raise AppointmentOverlapError(
                "This appointment time was just booked. Please select another slot."
            ) from exc

        if "deadlock" in error_message:
            raise AppointmentServiceError(
                "Another appointment was just booked. Please try again."
            ) from exc

        raise
