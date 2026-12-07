"""Appointment service with overlap prevention and timezone handling."""

import json
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlmodel import select

from app.models.appointment import Appointment, AppointmentStatus
from app.models.user import DoctorProfile, PatientProfile

HOURS_PER_DAY = 24
MINUTES_PER_HOUR = 60
CANCEL_WINDOW_HOURS = 2
MIN_SLOT_MINUTES = 5
MAX_SLOT_MINUTES = 120


def validate_slot_minutes(slot_minutes: object) -> int:
    """Validate that slot_minutes is an integer within [5, 120]."""
    if (
        isinstance(slot_minutes, bool)
        or not isinstance(slot_minutes, int)
        or not MIN_SLOT_MINUTES <= slot_minutes <= MAX_SLOT_MINUTES
    ):
        raise AppointmentServiceError(
            f"Slot duration must be between {MIN_SLOT_MINUTES} and {MAX_SLOT_MINUTES} minutes."
        )
    return slot_minutes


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
    """Return True only for active doctors with verified credentials."""
    return bool(
        getattr(doctor, "is_active", False) and getattr(doctor, "credentials_verified", False)
    )


def _parse_unavailable_dates(raw_dates) -> list[str]:
    """Return unavailable_dates as a list of ISO date strings."""
    if isinstance(raw_dates, str):
        try:
            parsed = json.loads(raw_dates)
        except json.JSONDecodeError:
            return []
        return parsed if isinstance(parsed, list) else []

    return list(raw_dates) if isinstance(raw_dates, list) else []


def _parse_availability(availability):
    """Return availability as a list of dictionaries."""
    if isinstance(availability, str):
        try:
            availability = json.loads(availability)
        except json.JSONDecodeError as exc:
            raise AppointmentServiceError("Invalid doctor availability configuration.") from exc

    if not isinstance(availability, list):
        raise AppointmentServiceError("Doctor availability must be a list.")

    return availability


def validate_availability_time_slot(start_str, end_str, slot_minutes):
    """Validate that a working window can fit at least one appointment slot."""
    validate_slot_minutes(slot_minutes)

    try:
        start_h, start_m = map(int, start_str.split(":"))
        end_h, end_m = map(int, end_str.split(":"))
    except (ValueError, AttributeError) as exc:
        raise AppointmentServiceError("Invalid availability time format. Expected HH:MM.") from exc

    if not (0 <= start_h < HOURS_PER_DAY and 0 <= start_m < MINUTES_PER_HOUR):
        raise AppointmentServiceError("Invalid availability start time.")

    if not (0 <= end_h < HOURS_PER_DAY and 0 <= end_m < MINUTES_PER_HOUR):
        raise AppointmentServiceError("Invalid availability end time.")

    start_total = start_h * MINUTES_PER_HOUR + start_m
    end_total = end_h * MINUTES_PER_HOUR + end_m
    span = end_total - start_total

    if span <= 0:
        raise AppointmentServiceError("End time must be after start time.")

    if span < slot_minutes:
        raise AppointmentServiceError(
            f"Each working window must fit at least one {slot_minutes}-minute slot."
        )


def calculate_end_time(date_str, time_str, slot_minutes, tz_name="UTC"):
    """Calculate an appointment's end date and UTC end time.

    Kept for backward compatibility. New code should use
    :func:`_utc_starts_ends`.
    """
    if slot_minutes < 0:
        raise AppointmentServiceError("Slot duration cannot be negative.")

    year, month, day = map(int, date_str.split("-"))
    hour, minute = map(int, time_str.split(":"))

    if tz_name and tz_name != "UTC":
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, TypeError):
            tz = UTC

        start_local = datetime(year, month, day, hour, minute, tzinfo=tz)
        utc_start = start_local.astimezone(UTC)
    else:
        utc_start = datetime(year, month, day, hour, minute, tzinfo=UTC)

    utc_end = utc_start + timedelta(minutes=slot_minutes)
    return utc_end.date(), utc_end.time()


def _utc_starts_ends(local_date, local_time, slot_minutes, tz_name):
    """Convert local appointment time into UTC start and end datetimes.

    Nonexistent and ambiguous daylight-saving times are rejected.
    """
    if slot_minutes <= 0:
        raise AppointmentServiceError("Slot duration must be positive.")

    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, TypeError):
        raise AppointmentTimezoneError(f"Unknown IANA timezone: {tz_name!r}") from None

    local_dt = datetime.combine(local_date, local_time)

    dt_fold0 = local_dt.replace(tzinfo=tz, fold=0)
    dt_fold1 = local_dt.replace(tzinfo=tz, fold=1)

    utc_fold0 = dt_fold0.astimezone(UTC)
    utc_fold1 = dt_fold1.astimezone(UTC)

    rt0 = utc_fold0.astimezone(tz).replace(tzinfo=None)
    rt1 = utc_fold1.astimezone(tz).replace(tzinfo=None)

    non_existent = local_dt not in (rt0, rt1)
    ambiguous = rt0 == local_dt and rt1 == local_dt and utc_fold0 != utc_fold1

    if non_existent:
        raise AppointmentTimezoneError(
            f"Local time {local_dt.isoformat()} does not exist "
            f"during the spring-forward transition in timezone {tz_name}."
        )

    if ambiguous:
        raise AppointmentTimezoneError(
            f"Local time {local_dt.isoformat()} is ambiguous in timezone "
            f"{tz_name}. Choose a time with an unambiguous UTC offset."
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
        if isinstance(window, dict) and window.get("day") == weekday and window.get("enabled", True)
    ]


def _time_to_minutes(value):
    """Convert an HH:MM string to minutes after midnight."""
    hour, minute = map(int, value.split(":"))

    if not (0 <= hour < HOURS_PER_DAY and 0 <= minute < MINUTES_PER_HOUR):
        raise ValueError("Invalid time")

    return hour * MINUTES_PER_HOUR + minute


def _coerce_target_date(target_date) -> date | None:
    """Normalize a datetime, date, or ISO string to a date object, or None."""
    if isinstance(target_date, datetime):
        return target_date.date()
    if isinstance(target_date, date):
        return target_date
    try:
        return date.fromisoformat(target_date)
    except (ValueError, TypeError):
        return None


def _load_bookable_day_windows(
    doctor: DoctorProfile, target_date
) -> tuple[date, list[dict]] | None:
    """Resolve target date and enabled working windows for a doctor, or return None."""
    try:
        availability = _parse_availability(doctor.availability)
    except AppointmentServiceError:
        return None

    target = _coerce_target_date(target_date)
    if target is None:
        return None

    if target.isoformat() in _parse_unavailable_dates(doctor.unavailable_dates):
        return None

    weekday = (target.weekday() + 1) % 7
    day_windows = _get_enabled_windows(availability, weekday)
    if not day_windows:
        return None

    return target, day_windows


def _collect_occupied_intervals(
    existing_appointments,
    default_slot_minutes: int,
) -> list[tuple[int, int]]:
    """Convert existing appointments into [start, end) minute intervals."""
    occupied_intervals = []
    for appointment in existing_appointments:
        if appointment.appointment_time is None:
            continue

        appointment_start = (
            appointment.appointment_time.hour * MINUTES_PER_HOUR
            + appointment.appointment_time.minute
        )
        appointment_duration = appointment.slot_minutes or default_slot_minutes
        occupied_intervals.append((appointment_start, appointment_start + appointment_duration))
    return occupied_intervals


def _add_window_slots(
    window: dict,
    slot_minutes: int,
    occupied_intervals: list[tuple[int, int]],
    slots_by_start: dict[int, dict],
) -> None:
    """Populate available slots from a single working window into slots_by_start."""
    try:
        window_start = _time_to_minutes(window["start"])
        window_end = _time_to_minutes(window["end"])
        validate_availability_time_slot(window["start"], window["end"], slot_minutes)
    except (KeyError, ValueError, AppointmentServiceError):
        return

    current = window_start
    while current + slot_minutes <= window_end:
        slot_start = current
        slot_end = current + slot_minutes
        overlaps = any(
            occupied_start < slot_end and occupied_end > slot_start
            for occupied_start, occupied_end in occupied_intervals
        )
        if not overlaps:
            start_time = time(
                hour=slot_start // MINUTES_PER_HOUR,
                minute=slot_start % MINUTES_PER_HOUR,
            )
            end_time = time(
                hour=slot_end // MINUTES_PER_HOUR,
                minute=slot_end % MINUTES_PER_HOUR,
            )
            slots_by_start[slot_start] = {
                "start": start_time,
                "end": end_time,
                "label": f"{start_time.strftime('%H:%M')}-{end_time.strftime('%H:%M')}",
            }
        current += slot_minutes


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

    result = await session.execute(select(DoctorProfile).where(DoctorProfile.id == doctor_id))
    doctor = result.scalar_one_or_none()

    if not doctor or not _is_bookable_doctor(doctor):
        return []

    day_context = _load_bookable_day_windows(doctor, target_date)
    if day_context is None:
        return []
    target, day_windows = day_context

    result = await session.execute(
        select(Appointment).where(
            Appointment.doctor_id == doctor_id,
            Appointment.date == target,
            Appointment.status.in_({"Scheduled", "Rescheduled"}),
        )
    )

    occupied_intervals = _collect_occupied_intervals(result.scalars().all(), slot_minutes)
    slots_by_start: dict[int, dict] = {}
    for window in day_windows:
        _add_window_slots(window, slot_minutes, occupied_intervals, slots_by_start)

    return [slots_by_start[key] for key in sorted(slots_by_start)]


def _ensure_slot_within_working_hours(
    doctor: DoctorProfile,
    date_val: date,
    time_val: time,
    slot_minutes: int,
) -> None:
    """Validate that date_val and time_val fall on an enabled, aligned slot."""
    availability = _parse_availability(doctor.availability)
    weekday = (date_val.weekday() + 1) % 7
    day_windows = _get_enabled_windows(availability, weekday)

    if not day_windows:
        raise AppointmentServiceError("The doctor is not working on this day.")

    if date_val.isoformat() in _parse_unavailable_dates(doctor.unavailable_dates):
        raise AppointmentServiceError("The doctor is unavailable on this date.")

    appointment_start = time_val.hour * MINUTES_PER_HOUR + time_val.minute
    appointment_end = appointment_start + slot_minutes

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
            return

    raise AppointmentServiceError("Selected time is outside the doctor's available working slots.")


async def _persist_appointment(session, appointment: Appointment) -> Appointment:
    """Persist an appointment and translate exclusion/deadlock DB errors."""
    try:
        session.add(appointment)
        await session.flush()
        await session.commit()
        await session.refresh(appointment)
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
    else:
        return appointment


async def book_appointment(  # noqa: PLR0913, PLR0917 - public service signature
    session,
    doctor_id,
    patient_id,
    date_val,
    time_val,
    reason,
    slot_minutes,
    clinic_tz_name: str | None = None,
):
    """Book an appointment after validating availability and overlaps.

    The database exclusion constraint is the final protection against
    concurrent booking requests. SELECT FOR UPDATE cannot lock an empty range.
    """
    validate_slot_minutes(slot_minutes)

    result = await session.execute(select(DoctorProfile).where(DoctorProfile.id == doctor_id))
    doctor = result.scalar_one_or_none()

    if not doctor:
        raise AppointmentNotFoundError("Doctor not found")

    if not _is_bookable_doctor(doctor):
        raise AppointmentServiceError("This doctor is not accepting bookings.")

    result = await session.execute(select(PatientProfile).where(PatientProfile.id == patient_id))
    patient = result.scalar_one_or_none()

    if not patient:
        raise AppointmentNotFoundError("Patient not found")

    if not isinstance(date_val, date) or isinstance(date_val, datetime):
        raise AppointmentServiceError("Invalid appointment date.")

    if not isinstance(time_val, time):
        raise AppointmentServiceError("Invalid appointment time.")

    _ensure_slot_within_working_hours(doctor, date_val, time_val, slot_minutes)

    tz_name = clinic_tz_name or getattr(doctor, "timezone_name", None) or "UTC"
    utc_start, utc_end = _utc_starts_ends(date_val, time_val, slot_minutes, tz_name)

    result = await session.execute(
        select(Appointment)
        .where(
            Appointment.doctor_id == doctor_id,
            Appointment.status.in_({"Scheduled", "Rescheduled"}),
            Appointment.starts_at < utc_end,
            Appointment.ends_at > utc_start,
        )
        .with_for_update()
    )

    if result.scalars().all() or await check_overlap_in_db(session, doctor_id, utc_start, utc_end):
        raise AppointmentOverlapError("This appointment time is already booked.")

    appointment = Appointment(
        doctor_id=doctor_id,
        patient_id=patient_id,
        date=date_val,
        appointment_time=time_val,
        slot_minutes=slot_minutes,
        status=AppointmentStatus.SCHEDULED,
        reason=(reason or "").strip(),
        history=json.dumps(
            [
                {
                    "status": "Scheduled",
                    "at": datetime.now(UTC).isoformat(),
                    "note": "Booked online",
                }
            ]
        ),
        starts_at=utc_start,
        ends_at=utc_end,
    )

    return await _persist_appointment(session, appointment)
