"""Schemas package."""

from app.schemas.base import BaseResponse, ErrorResponse
from app.schemas.user import (
    UserLogin,
    SessionResponse,
    PatientProfileCreate,
    DoctorProfileCreate,
)
from app.schemas.appointment import AppointmentCreate, AppointmentUpdate, AppointmentListFilter

__all__ = [
    "BaseResponse",
    "ErrorResponse",
    "UserLogin",
    "SessionResponse",
    "PatientProfileCreate",
    "DoctorProfileCreate",
    "AppointmentCreate",
    "AppointmentUpdate",
    "AppointmentListFilter",
]
