"""Request schemas for doctor applications and activation."""

from typing import Annotated

from pydantic import BaseModel, EmailStr, Field

ApplicationName = Annotated[str, Field(min_length=2, max_length=255)]
ApplicationPhone = Annotated[
    str,
    Field(min_length=7, max_length=50, pattern=r"^\+?[\d\s()-]{7,}$"),
]


class DoctorApplicationSubmission(BaseModel):
    email: EmailStr
    full_name: ApplicationName
    phone: ApplicationPhone
    specialization: Annotated[str, Field(min_length=2, max_length=100)]
    medical_degree: Annotated[str, Field(min_length=2, max_length=255)]
    medical_registration_number: Annotated[str, Field(min_length=2, max_length=100)]
    state_medical_council: Annotated[str, Field(min_length=2, max_length=255)]
    experience_years: Annotated[int, Field(ge=0, le=60)]
    current_clinic: Annotated[str, Field(min_length=2, max_length=500)]
    clinic_address: Annotated[str, Field(min_length=2, max_length=500)]
    languages_spoken: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=50)]],
        Field(min_length=1, max_length=20),
    ]
    bio: Annotated[str, Field(max_length=2000)] = ""


class DoctorApplicationUpdate(BaseModel):
    full_name: ApplicationName | None = None
    phone: ApplicationPhone | None = None
    specialization: Annotated[str, Field(min_length=2, max_length=100)] | None = None
    medical_degree: Annotated[str, Field(min_length=2, max_length=255)] | None = None
    medical_registration_number: Annotated[str, Field(min_length=2, max_length=100)] | None = None
    state_medical_council: Annotated[str, Field(min_length=2, max_length=255)] | None = None
    experience_years: Annotated[int, Field(ge=0, le=60)] | None = None
    current_clinic: Annotated[str, Field(min_length=2, max_length=500)] | None = None
    clinic_address: Annotated[str, Field(min_length=2, max_length=500)] | None = None
    languages_spoken: (
        Annotated[
            list[Annotated[str, Field(min_length=1, max_length=50)]],
            Field(min_length=1, max_length=20),
        ]
        | None
    ) = None
    bio: Annotated[str, Field(max_length=2000)] | None = None


class DoctorApplicationActivation(BaseModel):
    activation_token: Annotated[str, Field(min_length=32, max_length=128)]
    password: Annotated[str, Field(min_length=8, max_length=128)]


class ApplicationMessage(BaseModel):
    message: Annotated[str, Field(min_length=5, max_length=2000)]


class ApplicationRejection(BaseModel):
    reason: Annotated[str, Field(min_length=5, max_length=2000)]


class CredentialVerification(BaseModel):
    verified: bool
