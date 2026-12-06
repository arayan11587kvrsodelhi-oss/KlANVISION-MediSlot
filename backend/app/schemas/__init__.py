"""Schemas package."""

from app.schemas.appointment import AppointmentCreate, AppointmentListFilter, AppointmentUpdate
from app.schemas.base import BaseResponse, ErrorResponse
from app.schemas.user import (
    DoctorProfileCreate,
    PatientProfileCreate,
    SessionResponse,
    UserLogin,
)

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
