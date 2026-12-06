"""Appointment models with overlap prevention."""

import uuid
from datetime import datetime
from datetime import time as _time_type
from enum import Enum as PyEnum
from typing import TYPE_CHECKING

from sqlalchemy import Column, DateTime, Index, String, UniqueConstraint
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
        UniqueConstraint(
            "doctor_id",
            "date",
            "appointment_time",
            "slot_minutes",
            name="uq_appointment_doctor_date_time_slot",
        ),
    )

    doctor_id: uuid.UUID = Field(foreign_key="doctor_profiles.id", ondelete="CASCADE")
    patient_id: uuid.UUID = Field(foreign_key="patient_profiles.id", ondelete="CASCADE")
    date: datetime = Field(sa_column=Column(DateTime(timezone=False), nullable=False))
    appointment_time: _time_type = Field(default=None)
    slot_minutes: int = Field(default=30, ge=5, le=240)
    status: str = Field(sa_column=String(20), default="Scheduled")
    reason: str = Field(sa_column=String(1000))
    history: str = Field(default="[]")
    previous_slot_date: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=False), nullable=True)
    )
    previous_slot_time: _time_type | None = Field(default=None)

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
