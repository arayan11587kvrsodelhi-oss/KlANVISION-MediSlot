"""Appointment-related schemas."""

from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator


class SlotInfo(BaseModel):
    time: str
    available: bool
    reason: Literal["booked", "past"] | None = None


class NextSlot(BaseModel):
    date: str
    time: str


class DoctorListItem(BaseModel):
    doctor_id: str
    name: str
    specialization: str
    location: str
    slot_minutes: int
    next_available: NextSlot | None = None
    rating: float
    review_count: int


class AppointmentCreate(BaseModel):
    doctor_id: Annotated[str, Field(description="UUID of the doctor")]
    date: Annotated[date, Field(description="YYYY-MM-DD format in UTC")]
    time: Annotated[time, Field(description="HH:MM format")]
    reason: Annotated[str, Field(min_length=3, max_length=500, description="Reason for visit")]

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, v: str) -> str:
        return v.strip()


class AppointmentUpdate(BaseModel):
    status: Literal["Completed", "Cancelled", "Rescheduled"]
    note: Annotated[str | None, Field(description="Optional note for the status change")]


class AppointmentListFilter(BaseModel):
    status: Literal["Scheduled", "Rescheduled", "Completed", "Cancelled"] | None = None
    patient_name: str | None = None
    doctor_name: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    page: Annotated[int, Field(ge=1, default=1)]
    page_size: Annotated[int, Field(ge=1, le=100, default=20)]


class AvailabilityDay(BaseModel):
    day: Annotated[int, Field(ge=0, le=6, description="Sunday=0 ... Saturday=6")]
    enabled: bool
    start: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM format")]
    end: Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM format")]


class AvailabilityInput(BaseModel):
    availability: Annotated[
        list[AvailabilityDay], Field(min_length=1, description="At least one working day required")
    ]
    slot_minutes: Annotated[int, Field(ge=5, le=240, default=30)]
    unavailable_dates: Annotated[
        list[str], Field(default_factory=list, description="Dates in YYYY-MM-DD format")
    ]


class StatusEventSchema(BaseModel):
    status: Literal["Scheduled", "Rescheduled", "Completed", "Cancelled"]
    at: datetime
    note: str
