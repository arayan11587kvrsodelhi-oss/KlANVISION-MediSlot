"""Appointment models with overlap prevention."""

import uuid
from datetime import date as _date_type
from datetime import datetime
from datetime import time as _time_type
from enum import Enum as PyEnum
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import validates
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import TimestampMixin, UUIDModel

if TYPE_CHECKING:
    from app.models.user import DoctorProfile, PatientProfile


class AppointmentStatus(str, PyEnum):
    """Appointment status values."""

    SCHEDULED = "Scheduled"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"
    RESCHEDULED = "Rescheduled"


class Appointment(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Appointment model with overlap prevention."""

    __tablename__ = "appointments"
    __table_args__ = (
        Index("ix_appointments_doctor_id", "doctor_id"),
        Index("ix_appointments_patient_id", "patient_id"),
        Index("ix_appointments_date", "date"),
        Index("ix_appointments_status", "status"),
        Index("ix_appointments_doctor_date_status", "doctor_id", "date", "status"),
        Index("ix_appointments_patient_date_status", "patient_id", "date", "status"),
        Index(
            "ix_appointments_active_slots",
            "doctor_id",
            "date",
            "appointment_time",
            postgresql_where=text("status IN ('Scheduled', 'Rescheduled')"),
            sqlite_where=text("status IN ('Scheduled', 'Rescheduled')"),
        ),
        UniqueConstraint(
            "doctor_id",
            "date",
            "appointment_time",
            "slot_minutes",
            name="uq_appointment_doctor_date_time_slot",
        ),
        CheckConstraint("ends_at > starts_at", name="appointments_ends_after_starts"),
        CheckConstraint(
            "status IN ('Scheduled', 'Completed', 'Cancelled', 'Rescheduled')",
            name="ck_appointments_status",
        ),
        CheckConstraint(
            "slot_minutes >= 5 AND slot_minutes <= 120",
            name="ck_appointments_slot_minutes",
        ),
    )

    doctor_id: uuid.UUID = Field(foreign_key="doctor_profiles.id", ondelete="CASCADE")
    patient_id: uuid.UUID = Field(foreign_key="patient_profiles.id", ondelete="CASCADE")
    date: _date_type = Field(sa_column=Column(Date(), nullable=False))
    appointment_time: _time_type = Field(default=None)
    slot_minutes: int = Field(default=30, ge=5, le=120)
    status: str = Field(default="Scheduled", sa_column=Column(String(20), nullable=False))
    reason: str = Field(default="", sa_column=Column(String(1000), nullable=False))
    history: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    previous_slot_date: _date_type | None = Field(
        default=None, sa_column=Column(Date(), nullable=True)
    )
    previous_slot_time: _time_type | None = Field(default=None)

    @validates("slot_minutes")
    def _validate_slot_minutes(self, _key: str, value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 5 <= value <= 120:
            raise ValueError("slot_minutes must be an integer between 5 and 120")
        return value

    # UTC instants used by the GiST exclusion constraint.
    # Populated by the application layer from the clinic's IANA timezone;
    # never interpret naive datetimes as UTC without explicit conversion.
    starts_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    ends_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))

    doctor: "DoctorProfile" = Relationship(back_populates="appointments")
    patient: "PatientProfile" = Relationship(back_populates="appointments")


class StatusEvent(SQLModel):
    """Status change event for appointment history."""

    status: AppointmentStatus
    at: datetime
    note: str
    changed_by: str | None = None
