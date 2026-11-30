"""Seed script to populate the development database with fictional doctors.

This script creates 8 fictional doctor accounts with varied specializations
and realistic future availability slots for testing the booking workflow.

Usage:
    cd backend
    python -m scripts.seed_doctors

Environment protection: This script refuses to run against production
environments (ENVIRONMENT=production). It only executes when
ENVIRONMENT=development (the default) or explicitly set to a non-production
value.
"""

import asyncio
import json
import sys
from datetime import UTC, date, timedelta
from typing import Iterable

sys.path.insert(0, ".")

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.models.user import User, UserRole, DoctorProfile


def _get_fictional_doctors():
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


def _build_availability(timezone_name: str, slot_minutes: int) -> list[dict]:
    """Build a week's worth of availability slots for a doctor.

    Returns a list of day configs with start/end times in HH:MM format.
    Each day gets 1-2 working windows to simulate a realistic schedule.
    """
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        tz = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        tz = UTC

    # Monday=1 through Sunday=7
    days = [
        {"day": 1, "start": "09:00", "end": "12:00"},  # Mon morning
        {"day": 1, "start": "14:00", "end": "17:00"},  # Mon afternoon
        {"day": 2, "start": "09:00", "end": "12:00"},  # Tue morning
        {"day": 2, "start": "14:00", "end": "17:00"},  # Tue afternoon
        {"day": 3, "start": "09:00", "end": "12:00"},  # Wed morning
        {"day": 4, "start": "09:00", "end": "12:00"},  # Thu morning
        {"day": 4, "start": "14:00", "end": "16:00"},  # Thu early afternoon
        {"day": 5, "start": "09:00", "end": "13:00"},  # Fri morning
    ]
    return days


async def seed_doctors() -> dict[str, int]:
    """Seed the database with fictional doctors.

    Returns a summary dict with counts of created/skipped doctors.
    Idempotent: existing doctors are skipped, not overwritten.
    """
    settings = get_settings()

    # Environment guard: refuse to run against production
    if settings.ENVIRONMENT.lower() == "production":
        raise RuntimeError(
            "Refusing to seed data: this script must not run against production. "
            "Set ENVIRONMENT=development before running."
        )

    sf = get_session_factory()
    created_count = 0
    skipped_count = 0

    async with sf() as session:
        # Fetch all existing doctors' emails for idempotency check
        result = await session.execute(select(User).where(User.role == UserRole.DOCTOR))
        existing_doctors = result.scalars().all()
        existing_emails = {d.email for d in existing_doctors}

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
                availability=json.dumps(_build_availability(
                    doc_data["timezone_name"],
                    doc_data["slot_minutes"],
                )),
                unavailable_dates="[]",
            )
            session.add(doctor)
            created_count += 1

        await session.commit()

    return {"created": created_count, "skipped": skipped_count}


if __name__ == "__main__":
    summary = asyncio.run(seed_doctors())
    print(f"Seeded {summary['created']} new doctors, skipped {summary['skipped']}.")
