"""Seed script to populate the development database with fictional doctors.

This script creates 8 fictional doctor accounts with varied specializations
and realistic availability slots for testing the booking workflow.

Usage:
    cd backend
    python -m scripts.seed_doctors

Environment protection:
    Refuses to run against production environments.
"""

import asyncio
import json
import logging

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models.user import DoctorProfile, User, UserRole

logger = logging.getLogger(__name__)


class ProductionSeedingDisabledError(RuntimeError):
    """Raised when database seeding is attempted in production."""

    def __init__(self) -> None:
        super().__init__("Refusing to seed data: production environments are protected.")


def _get_fictional_doctors() -> list[dict]:
    """Return the list of 8 fictional doctor records to seed."""
    return [
        {
            "email": "cardio.emma@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. Emma Cardio",
            "phone": "+1-555-0101",
            "specialization": "Cardiology",
            "experience_years": 12,
            "location": "Metro General Hospital",
            "tone": "blue",
            "slot_minutes": 30,
            "timezone_name": "America/New_York",
        },
        {
            "email": "cardio.james@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. James Heart",
            "phone": "+1-555-0102",
            "specialization": "Cardiology",
            "experience_years": 8,
            "location": "Heart Care Clinic",
            "tone": "rose",
            "slot_minutes": 30,
            "timezone_name": "America/Los_Angeles",
        },
        {
            "email": "derm.sarah@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. Sarah Skin",
            "phone": "+1-555-0103",
            "specialization": "Dermatology",
            "experience_years": 10,
            "location": "Skin Health Center",
            "tone": "teal",
            "slot_minutes": 30,
            "timezone_name": "America/Chicago",
        },
        {
            "email": "derm.michael@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. Michael Derm",
            "phone": "+1-555-0104",
            "specialization": "Dermatology",
            "experience_years": 15,
            "location": "Pacific Dermatology",
            "tone": "violet",
            "slot_minutes": 30,
            "timezone_name": "America/Denver",
        },
        {
            "email": "gp.rachel@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. Rachel General",
            "phone": "+1-555-0105",
            "specialization": "General Practice",
            "experience_years": 20,
            "location": "Community Health Clinic",
            "tone": "amber",
            "slot_minutes": 30,
            "timezone_name": "America/New_York",
        },
        {
            "email": "gp.david@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. David Family",
            "phone": "+1-555-0106",
            "specialization": "General Practice",
            "experience_years": 7,
            "location": "Family Medicine Associates",
            "tone": "blue",
            "slot_minutes": 30,
            "timezone_name": "America/Los_Angeles",
        },
        {
            "email": "peds.lisa@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. Lisa Pediatrics",
            "phone": "+1-555-0107",
            "specialization": "Pediatrics",
            "experience_years": 9,
            "location": "Children's Wellness Center",
            "tone": "teal",
            "slot_minutes": 20,
            "timezone_name": "America/New_York",
        },
        {
            "email": "ortho.kevin@medislot-demo.local",
            "password": "DemoPassword2024!",
            "name": "Dr. Kevin Ortho",
            "phone": "+1-555-0108",
            "specialization": "Orthopedics",
            "experience_years": 18,
            "location": "Sports Medicine Institute",
            "tone": "violet",
            "slot_minutes": 45,
            "timezone_name": "America/Chicago",
        },
    ]


def _build_availability(
    timezone_name: str,
    slot_minutes: int,
) -> list[dict]:
    """Build weekly availability configurations for a doctor."""
    return [
        {"day": 1, "start": "09:00", "end": "12:00"},
        {"day": 1, "start": "14:00", "end": "17:00"},
        {"day": 2, "start": "09:00", "end": "12:00"},
        {"day": 2, "start": "14:00", "end": "17:00"},
        {"day": 3, "start": "09:00", "end": "12:00"},
        {"day": 4, "start": "09:00", "end": "12:00"},
        {"day": 4, "start": "14:00", "end": "16:00"},
        {"day": 5, "start": "09:00", "end": "13:00"},
    ]


async def seed_doctors() -> dict[str, int]:
    """Seed the database with fictional doctors.

    Existing doctors are skipped, making this operation idempotent.
    Returns the number of created and skipped doctors.
    """
    settings = get_settings()

    if settings.ENVIRONMENT.lower() == "production":
        raise ProductionSeedingDisabledError

    session_factory = get_session_factory()
    created_count = 0
    skipped_count = 0

    async with session_factory() as session:
        result = await session.execute(select(User).where(User.role == UserRole.DOCTOR))
        existing_doctors = result.scalars().all()
        existing_emails = {doctor.email for doctor in existing_doctors}

        for doc_data in _get_fictional_doctors():
            email = doc_data["email"]

            if email in existing_emails:
                skipped_count += 1
                continue

            user = User(
                email=email,
                password_hash=hash_password(doc_data["password"]),
                role=UserRole.DOCTOR,
                is_active=True,
            )
            session.add(user)
            await session.flush()

            doctor = DoctorProfile(
                user_id=user.id,
                name=doc_data["name"],
                phone=doc_data["phone"],
                specialization=doc_data["specialization"],
                experience_years=doc_data["experience_years"],
                location=doc_data["location"],
                tone=doc_data["tone"],
                slot_minutes=doc_data["slot_minutes"],
                timezone_name=doc_data["timezone_name"],
                availability=json.dumps(
                    _build_availability(
                        doc_data["timezone_name"],
                        doc_data["slot_minutes"],
                    )
                ),
                unavailable_dates="[]",
            )
            session.add(doctor)
            created_count += 1

        await session.commit()

    return {
        "created": created_count,
        "skipped": skipped_count,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    summary = asyncio.run(seed_doctors())

    logger.info(
        "Seeded %s new doctors, skipped %s.",
        summary["created"],
        summary["skipped"],
    )
