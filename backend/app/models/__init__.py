"""Models package - exports all SQLModel models."""

from app.models.appointment import (
    Appointment,
    AppointmentStatus,
    StatusEvent,
)
from app.models.base import SoftDeleteMixin, TimestampMixin, UUIDModel, uuid_pk
from app.models.user import (
    AdminProfile,
    DoctorApplication,
    DoctorApplicationDocument,
    DoctorApplicationStatus,
    DoctorInvitation,
    DoctorProfile,
    PatientProfile,
    SavedDoctor,
    User,
    UserRole,
    UserSession,
)

__all__ = [
    # Base
    "UUIDModel",
    "TimestampMixin",
    "SoftDeleteMixin",
    "uuid_pk",
    # User
    "User",
    "UserRole",
    "PatientProfile",
    "DoctorProfile",
    "AdminProfile",
    "SavedDoctor",
    "UserSession",
    "DoctorInvitation",
    "DoctorApplication",
    "DoctorApplicationStatus",
    "DoctorApplicationDocument",
    # Appointment
    "Appointment",
    "AppointmentStatus",
    "StatusEvent",
]
