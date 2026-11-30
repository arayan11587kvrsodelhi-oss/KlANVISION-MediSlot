"""API v1 router package."""

from app.api.v1 import admin, appointments, auth, doctor_applications, doctors, patients

__all__ = [
    "auth",
    "doctors",
    "patients",
    "appointments",
    "admin",
    "doctor_applications",
]
