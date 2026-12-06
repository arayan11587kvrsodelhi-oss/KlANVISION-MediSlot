"""Unit tests for _doctor_to_dict — pure converter extracted from auth_service."""

import json
from unittest.mock import MagicMock

import pytest


class FakeDoctor:
    """Minimal fake DoctorProfile matching the real model shape."""

    def __init__(self, user_email, name, specialization, tone="blue", slot_minutes=30):
        import uuid as _uuid

        self.id = _uuid.uuid4()
        self.user = MagicMock(email=user_email)
        self.name = name
        self.phone = "+1-555-0000"
        self.specialization = specialization
        self.experience_years = 5
        self.location = "Test Clinic"
        self.languages = '["English"]'
        self.bio = ""
        self.rating = 4.5
        self.review_count = 12
        self.is_active = True
        self.slot_minutes = slot_minutes
        self.tone = tone
        self.timezone_name = "America/New_York"
        self.availability = json.dumps([{"day": 1, "start": "09:00", "end": "17:00"}])
        self.unavailable_dates = "[]"


def test_list_returns_all_required_keys():
    """Response must include every field the frontend Doctor interface expects."""
    from app.services.auth_service import _doctor_to_dict

    fake = FakeDoctor("doc@test.com", "Dr. Test", "Cardiology")
    doc = _doctor_to_dict(fake)

    expected_keys = {
        "id",
        "name",
        "email",
        "phone",
        "specialization",
        "experienceYears",
        "location",
        "languages",
        "bio",
        "rating",
        "reviewCount",
        "active",
        "slotMinutes",
        "availability",
        "unavailableDates",
        "tone",
    }
    assert set(doc.keys()) == expected_keys
    assert doc["name"] == "Dr. Test"
    assert doc["email"] == "doc@test.com"
    assert doc["specialization"] == "Cardiology"
    assert doc["experienceYears"] == 5
    assert doc["active"] is True
    assert doc["tone"] == "blue"
    assert isinstance(doc["availability"], list)
    assert doc["availability"][0]["day"] == 1
    assert doc["languages"] == ["English"]
    assert doc["unavailableDates"] == []


def test_null_user_falls_back_gracefully():
    """When user relationship is None, email should be None not crash."""
    from app.services.auth_service import _doctor_to_dict

    fake = FakeDoctor("doc@test.com", "Dr. NoUser", "Dermatology")
    fake.user = None
    doc = _doctor_to_dict(fake)
    assert doc["email"] is None


def test_json_fields_handle_corrupt_data():
    """Availability / languages / unavailable_dates handle bad JSON gracefully."""
    from app.services.auth_service import _doctor_to_dict

    fake = FakeDoctor("a@b.com", "Dr. Broken", "Pediatrics")
    fake.availability = "{not valid json"
    fake.languages = None
    fake.unavailable_dates = None
    doc = _doctor_to_dict(fake)
    assert doc["availability"] == []
    assert doc["languages"] == []
    assert doc["unavailableDates"] == []


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
