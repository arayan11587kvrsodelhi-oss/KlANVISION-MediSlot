"""User and authentication models."""

import uuid
from datetime import UTC, datetime
from enum import Enum as PyEnum
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.orm import validates
from sqlmodel import Field, Relationship, SQLModel

from app.models.base import TimestampMixin, UUIDModel

if TYPE_CHECKING:
    from app.models.appointment import Appointment


class UserRole(str, PyEnum):
    """User roles in the system."""

    PATIENT = "PATIENT"
    DOCTOR = "DOCTOR"
    ADMIN = "ADMIN"


class User(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Base user model - unified for all roles."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        Index("ix_users_email_lower", text("lower(email)")),
        Index("ix_users_role", "role"),
        Index("ix_users_active", "is_active"),
    )

    email: str = Field(sa_column=Column(String(255), nullable=False))
    password_hash: str = Field(sa_column=Column(String(255), nullable=False))
    role: UserRole = Field(
        sa_column=Column(
            SAEnum(
                UserRole,
                name="userrole",
                native_enum=False,
                values_callable=lambda enum_cls: [member.value for member in enum_cls],
            ),
            nullable=False,
        )
    )

    is_active: bool = Field(default=True)
    last_login_at: datetime | None = Field(default=None)

    patient_profile: Optional["PatientProfile"] = Relationship(
        back_populates="user", sa_relationship_kwargs={"uselist": False}
    )
    doctor_profile: Optional["DoctorProfile"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={
            "uselist": False,
            # DoctorProfile has two FKs to users (user_id and credentials_verified_by).
            "foreign_keys": "[DoctorProfile.user_id]",
        },
    )
    doctor_application: Optional["DoctorApplication"] = Relationship(
        back_populates="user",
        sa_relationship_kwargs={
            "uselist": False,
            "foreign_keys": "[DoctorApplication.user_id]",
        },
    )
    admin_profile: Optional["AdminProfile"] = Relationship(
        back_populates="user", sa_relationship_kwargs={"uselist": False}
    )
    sessions: list["UserSession"] = Relationship(
        back_populates="user", sa_relationship_kwargs={"cascade": "all, delete-orphan"}
    )


class PatientProfile(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Patient-specific profile information."""

    __tablename__ = "patient_profiles"

    user_id: uuid.UUID = Field(foreign_key="users.id", unique=True, ondelete="CASCADE")
    name: str = Field(sa_column=Column(String(255), nullable=False))
    phone: str = Field(sa_column=Column(String(50), nullable=False))
    date_of_birth: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    registered_on: datetime = Field(default_factory=lambda: datetime.now(UTC))

    user: User = Relationship(back_populates="patient_profile")
    saved_doctors: list["SavedDoctor"] = Relationship(
        back_populates="patient", sa_relationship_kwargs={"cascade": "all, delete-orphan"}
    )
    appointments: list["Appointment"] = Relationship(back_populates="patient")


class DoctorProfile(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Doctor-specific profile information."""

    __tablename__ = "doctor_profiles"
    __table_args__ = (
        Index("ix_doctor_profiles_specialization", "specialization"),
        Index("ix_doctor_profiles_active", "is_active"),
        CheckConstraint(
            "experience_years >= 0 AND experience_years <= 60",
            name="chk_doctor_exp_years",
        ),
        CheckConstraint(
            "slot_minutes >= 5 AND slot_minutes <= 120",
            name="chk_doctor_slot_minutes",
        ),
        CheckConstraint(
            "rating >= 0 AND rating <= 5",
            name="chk_doctor_rating",
        ),
    )

    user_id: uuid.UUID = Field(foreign_key="users.id", unique=True, ondelete="CASCADE")
    name: str = Field(sa_column=Column(String(255), nullable=False))
    phone: str = Field(sa_column=Column(String(50), nullable=False))
    specialization: str = Field(sa_column=Column(String(100), nullable=False))
    experience_years: int = Field(default=0, ge=0, le=60)
    location: str = Field(sa_column=Column(String(500), nullable=False))
    languages: str = Field(default="English", sa_column=Column(Text, nullable=False))
    bio: str = Field(default="", sa_column=Column(Text, nullable=False))
    rating: float = Field(default=0.0, ge=0.0, le=5.0)
    review_count: int = Field(default=0, ge=0)
    is_active: bool = Field(default=True)
    slot_minutes: int = Field(default=30, ge=5, le=120)
    tone: str = Field(default="blue", sa_column=Column(String(20), nullable=False))
    timezone_name: str = Field(
        default="UTC",
        sa_column=Column(String(50), nullable=False, server_default=text("'UTC'")),
    )
    availability: str = Field(default="[]", sa_column=Column(Text, nullable=False))
    unavailable_dates: str = Field(default="[]", sa_column=Column(Text, nullable=False))

    @validates("slot_minutes")
    def _validate_slot_minutes(self, _key: str, value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 5 <= value <= 120:
            raise ValueError("slot_minutes must be an integer between 5 and 120")
        return value

    # Clinical credential verification is deliberately independent of account
    # activation (is_active). A doctor may sign in with an activated account while
    # remaining unbookable until an administrator verifies medical registration
    # evidence. Listing and booking services require this flag to be true.
    credentials_verified: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    credentials_verified_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    credentials_verified_by: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )

    user: User = Relationship(
        back_populates="doctor_profile",
        sa_relationship_kwargs={"foreign_keys": "[DoctorProfile.user_id]"},
    )
    application: Optional["DoctorApplication"] = Relationship(
        back_populates="doctor",
        sa_relationship_kwargs={
            "primaryjoin": "DoctorProfile.user_id == foreign(DoctorApplication.user_id)",
            "foreign_keys": "[DoctorApplication.user_id]",
            "uselist": False,
            "viewonly": True,
        },
    )
    appointments: list["Appointment"] = Relationship(back_populates="doctor")
    invitations: list["DoctorInvitation"] = Relationship(
        back_populates="doctor", sa_relationship_kwargs={"cascade": "all, delete-orphan"}
    )
    saved_doctors: list["SavedDoctor"] = Relationship(
        back_populates="doctor", sa_relationship_kwargs={"cascade": "all, delete-orphan"}
    )


class AdminProfile(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Admin-specific profile information."""

    __tablename__ = "admin_profiles"

    user_id: uuid.UUID = Field(foreign_key="users.id", unique=True, ondelete="CASCADE")
    name: str = Field(sa_column=Column(String(255), nullable=False))

    user: User = Relationship(back_populates="admin_profile")


class SavedDoctor(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Patient's saved/favorite doctors."""

    __tablename__ = "saved_doctors"
    __table_args__ = (
        UniqueConstraint("patient_id", "doctor_id", name="uq_saved_doctor_patient_doctor"),
        Index("ix_saved_doctors_patient_id", "patient_id"),
        Index("ix_saved_doctors_doctor_id", "doctor_id"),
    )

    patient_id: uuid.UUID = Field(foreign_key="patient_profiles.id", ondelete="CASCADE")
    doctor_id: uuid.UUID = Field(foreign_key="doctor_profiles.id", ondelete="CASCADE")

    patient: PatientProfile = Relationship(back_populates="saved_doctors")
    doctor: DoctorProfile = Relationship(back_populates="saved_doctors")


class UserSession(UUIDModel, TimestampMixin, SQLModel, table=True):
    """User session for authentication."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("ix_user_sessions_user_id", "user_id"),
        Index("ix_user_sessions_active", "is_active"),
    )

    user_id: uuid.UUID = Field(foreign_key="users.id", ondelete="CASCADE")
    token: str = Field(sa_column=Column(String(512), nullable=False, unique=True))
    csrf_token: str = Field(sa_column=Column(String(128), nullable=False))
    expires_at: datetime = Field(index=True)
    is_active: bool = Field(default=True)
    ip_address: str | None = Field(default=None, sa_column=Column(String(45), nullable=True))
    user_agent: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))

    user: User = Relationship(back_populates="sessions")


class DoctorInvitation(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Doctor invitation codes for registration."""

    __tablename__ = "doctor_invitations"
    __table_args__ = (
        Index("ix_doctor_invitations_doctor_id", "doctor_id"),
        Index("ix_doctor_invitations_used", "used"),
    )

    doctor_id: uuid.UUID = Field(foreign_key="doctor_profiles.id", ondelete="CASCADE")
    code: str = Field(sa_column=Column(String(64), nullable=False, unique=True))
    used: bool = Field(default=False)
    used_at: datetime | None = Field(default=None)
    expires_at: datetime

    doctor: DoctorProfile = Relationship(back_populates="invitations")


class DoctorApplicationStatus(str, PyEnum):
    PENDING = "pending"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    MORE_INFORMATION_REQUIRED = "more_information_required"


class DoctorApplication(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Doctor application portal submissions."""

    __tablename__ = "doctor_applications"
    __table_args__ = (
        Index("ix_doctor_applications_email", "email", unique=False),
        Index("ix_doctor_applications_status", "status"),
        Index(
            "uq_doctor_applications_active_email",
            text("lower(email)"),
            unique=True,
            postgresql_where=text(
                "status IN ('pending', 'under_review', 'more_information_required')"
            ),
            sqlite_where=text("status IN ('pending', 'under_review', 'more_information_required')"),
        ),
        Index(
            "uq_doctor_applications_nonrejected_registration",
            text("lower(medical_registration_number)"),
            unique=True,
            postgresql_where=text("status != 'rejected'"),
            sqlite_where=text("status != 'rejected'"),
        ),
        # Authoritative uniqueness guard on the canonical form of the
        # registration number (trimmed, upper-cased, separators removed).
        # Concurrency: two simultaneous submissions can both pass the
        # application-level pre-check, so this partial unique index is what
        # actually serializes them. Created in migration 008.
        Index(
            "uq_doctor_applications_normalized_registration",
            "medical_registration_number_normalized",
            unique=True,
            postgresql_where=text("status != 'rejected'"),
            sqlite_where=text("status != 'rejected'"),
        ),
        Index(
            "uq_doctor_applications_status_token_hash",
            "status_token_hash",
            unique=True,
        ),
        CheckConstraint(
            "status IN ('pending', 'under_review', 'approved', 'rejected', "
            "'more_information_required')",
            name="ck_doctor_applications_status",
        ),
        CheckConstraint(
            "experience_years >= 0 AND experience_years <= 60",
            name="ck_doctor_applications_experience_years",
        ),
    )

    user_id: uuid.UUID | None = Field(
        default=None, foreign_key="users.id", nullable=True, unique=True
    )

    # Link to existing user if approved.
    status: str = Field(
        default=DoctorApplicationStatus.PENDING.value,
        sa_column=Column(
            String(40),
            nullable=False,
            server_default=DoctorApplicationStatus.PENDING.value,
        ),
    )
    full_name: str = Field(sa_column=Column(String(255), nullable=False))
    email: str = Field(sa_column=Column(String(255), nullable=False))
    phone: str = Field(sa_column=Column(String(50), nullable=False))
    specialization: str = Field(sa_column=Column(String(100), nullable=False))
    medical_degree: str = Field(sa_column=Column(String(255), nullable=False))
    medical_registration_number: str = Field(sa_column=Column(String(100), nullable=False))
    state_medical_council: str = Field(sa_column=Column(String(255), nullable=False))
    experience_years: int = Field(default=0, ge=0, le=60)
    current_clinic: str = Field(sa_column=Column(String(500), nullable=False))
    clinic_address: str = Field(sa_column=Column(String(500), nullable=False))
    languages_spoken: str = Field(sa_column=Column(Text, nullable=False))
    bio: str = Field(
        default="",
        sa_column=Column(Text, nullable=False, server_default=text("''")),
    )
    admin_notes: str | None = Field(
        default=None,
        sa_column=Column(Text, nullable=True),
    )
    admin_reviewer_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )
    admin_reviewed_at: datetime | None = Field(default=None, nullable=True)
    admin_rejection_reason: str | None = Field(
        default=None,
        sa_column=Column(String(2000), nullable=True),
    )
    status_token_hash: str = Field(sa_column=Column(String(64), nullable=False))
    status_token_expires_at: datetime = Field(
        sa_column=Column(DateTime(timezone=True), nullable=False)
    )
    credentials_verified: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    credentials_reviewed_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    credentials_reviewer_id: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        nullable=True,
    )
    # Normalized (trimmed, upper-cased, separators removed) registration number.
    # Uniqueness across non-rejected applications is enforced by a partial unique
    # index in migration 008; it is populated by the application layer only.
    medical_registration_number_normalized: str | None = Field(
        default=None,
        sa_column=Column(String(100), nullable=True),
    )
    activated_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )
    created_by: str = Field(
        default="public",
        sa_column=Column(
            String(100),
            nullable=False,
            server_default=text("'public'"),
        ),
    )

    # Relationships.
    user: User | None = Relationship(
        back_populates="doctor_application",
        sa_relationship_kwargs={
            "uselist": False,
            "foreign_keys": "[DoctorApplication.user_id]",
        },
    )
    doctor: DoctorProfile | None = Relationship(
        back_populates="application",
        sa_relationship_kwargs={
            "primaryjoin": "foreign(DoctorApplication.user_id) == DoctorProfile.user_id",
            "foreign_keys": "[DoctorApplication.user_id]",
            "uselist": False,
            "viewonly": True,
        },
    )
    documents: list["DoctorApplicationDocument"] = Relationship(
        back_populates="application",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )


class DoctorApplicationDocument(UUIDModel, TimestampMixin, SQLModel, table=True):
    """Private PDF evidence attached to a doctor application."""

    __tablename__ = "doctor_application_documents"
    __table_args__ = (
        Index("ix_doctor_application_documents_application_id", "application_id"),
        Index(
            "uq_doctor_application_documents_storage_filename",
            "storage_filename",
            unique=True,
        ),
        CheckConstraint(
            "document_type IN ('resume', 'qualification', 'registration')",
            name="ck_doctor_application_documents_type",
        ),
        CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name="ck_doctor_application_documents_size",
        ),
        CheckConstraint(
            "mime_type = 'application/pdf'",
            name="ck_doctor_application_documents_mime_type",
        ),
    )

    application_id: uuid.UUID = Field(
        foreign_key="doctor_applications.id",
        ondelete="CASCADE",
    )
    document_type: str = Field(sa_column=Column(String(32), nullable=False))
    storage_filename: str = Field(sa_column=Column(String(64), nullable=False))
    mime_type: str = Field(sa_column=Column(String(100), nullable=False))
    size_bytes: int = Field(
        ge=1,
        le=10 * 1024 * 1024,
        sa_column=Column(Integer, nullable=False),
    )
    sha256: str = Field(sa_column=Column(String(64), nullable=False))

    application: DoctorApplication = Relationship(back_populates="documents")
