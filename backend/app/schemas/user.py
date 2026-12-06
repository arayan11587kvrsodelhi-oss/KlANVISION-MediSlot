"""User-related schemas."""

import re
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field

# ---------------------------------------------------------------------------
# Patient schemas
# ---------------------------------------------------------------------------


class PatientProfileCreate(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=255)]
    email: Annotated[
        EmailStr,
        Field(description="Unique email for login"),
    ]
    phone: Annotated[
        str,
        Field(
            min_length=7,
            pattern=r"^\+?[\d\s()-]{7,}$",
            description="Phone number with country code",
        ),
    ]
    date_of_birth: Annotated[
        date,
        Field(
            le=date.today(),
            description="Date of birth must not be in the future",
        ),
    ]


class PatientRegisterRequest(BaseModel):
    """Request body for public patient registration."""

    email: EmailStr
    password: Annotated[
        str,
        Field(min_length=8, max_length=128),
    ]
    full_name: Annotated[
        str,
        Field(min_length=2, max_length=255),
    ]
    phone: Annotated[
        str,
        Field(
            min_length=8,
            pattern=r"^\+?[\d\s()-]{7,}$",
            description="Phone number with country code",
        ),
    ]
    age: Annotated[int, Field(ge=1, le=120)]
    gender: Literal["Male", "Female", "Other"]
    date_of_birth: Annotated[
        date,
        Field(
            description="Date of birth in YYYY-MM-DD format",
        ),
    ]


# ---------------------------------------------------------------------------
# Doctor schemas
# ---------------------------------------------------------------------------


class DoctorProfileCreate(BaseModel):
    name: Annotated[str, Field(min_length=2, max_length=255)]
    email: Annotated[
        EmailStr,
        Field(description="Unique work email"),
    ]
    phone: Annotated[
        str,
        Field(
            min_length=7,
            pattern=r"^\+?[\d\s()-]{7,}$",
        ),
    ]
    specialization: Annotated[
        str,
        Field(
            min_length=2,
            max_length=100,
            pattern=r"^[A-Za-z][A-Za-z\s'-]*$",
            description="Specialization from allowed list",
        ),
    ]
    experience_years: Annotated[int, Field(ge=0, le=60)]
    location: Annotated[str, Field(min_length=3, max_length=500)]


# ---------------------------------------------------------------------------
# Authentication schemas
# ---------------------------------------------------------------------------


class UserLogin(BaseModel):
    email: Annotated[
        EmailStr,
        Field(description="Registered email address"),
    ]
    password: Annotated[
        str,
        Field(
            min_length=8,
            description="Password must be at least 8 characters",
        ),
    ]


class SessionResponse(BaseModel):
    session_id: str
    csrf_token: str
    expires_at: datetime
    user: dict


# ---------------------------------------------------------------------------
# Validation patterns
# ---------------------------------------------------------------------------

EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
PHONE_RE = re.compile(r"^\+?[\d\s()-]{7,}$")
