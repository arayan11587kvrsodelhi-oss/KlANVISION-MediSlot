"""Doctor profile model.

Re-exports DoctorProfile from user module for import compatibility.
"""

from app.models.user import DoctorProfile

__all__ = ["DoctorProfile"]
