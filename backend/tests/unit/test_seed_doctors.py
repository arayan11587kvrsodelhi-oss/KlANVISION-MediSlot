"""Tests for the doctor seeding script."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


class TestFictionalDoctorsData:
    """Verify the fictional doctor data meets requirements."""

    def test_get_fictional_doctors_returns_8_records(self):
        from scripts.seed_doctors import _get_fictional_doctors

        doctors = _get_fictional_doctors()
        assert len(doctors) == 8

    def test_specializations_distribution(self):
        from scripts.seed_doctors import _get_fictional_doctors

        doctors = _get_fictional_doctors()
        specs = [d["specialization"] for d in doctors]

        # Required distribution
        assert specs.count("Cardiology") == 2
        assert specs.count("Dermatology") == 2
        assert specs.count("General Practice") == 2
        assert specs.count("Pediatrics") == 1
        assert specs.count("Orthopedics") == 1

    def test_all_emails_are_fictional_demo_local(self):
        from scripts.seed_doctors import _get_fictional_doctors

        doctors = _get_fictional_doctors()
        for doc in doctors:
            assert doc["email"].endswith("@medislot-demo.local"), (
                f"Email {doc['email']} should use demo domain"
            )

    def test_all_have_required_fields(self):
        from scripts.seed_doctors import _get_fictional_doctors

        doctors = _get_fictional_doctors()
        required_keys = [
            "email",
            "password",
            "name",
            "phone",
            "specialization",
            "experience_years",
            "location",
            "tone",
            "slot_minutes",
            "timezone_name",
        ]
        for doc in doctors:
            for key in required_keys:
                assert key in doc, f"Missing key '{key}' in doctor {doc.get('name', '?')}"

    def test_passwords_are_not_empty(self):
        from scripts.seed_doctors import _get_fictional_doctors

        doctors = _get_fictional_doctors()
        for doc in doctors:
            assert len(doc["password"]) >= 8, f"Password too short for {doc['email']}"

    def test_slot_minutes_within_range(self):
        from scripts.seed_doctors import _get_fictional_doctors

        doctors = _get_fictional_doctors()
        for doc in doctors:
            assert 5 <= doc["slot_minutes"] <= 120, (
                f"Slot minutes {doc['slot_minutes']} out of range for {doc['name']}"
            )

    def test_tone_values_are_valid(self):
        from scripts.seed_doctors import _get_fictional_doctors

        valid_tones = {"blue", "teal", "violet", "amber", "rose"}
        doctors = _get_fictional_doctors()
        for doc in doctors:
            assert doc["tone"] in valid_tones, f"Invalid tone {doc['tone']} for {doc['name']}"


class TestAvailabilityBuilder:
    """Verify the availability slot builder."""

    def test_build_availability_returns_list_of_dicts(self):
        from scripts.seed_doctors import _build_availability

        avail = _build_availability("America/New_York", 30)
        assert isinstance(avail, list)
        assert len(avail) > 0

    def test_availability_has_correct_structure(self):
        from scripts.seed_doctors import _build_availability

        avail = _build_availability("America/New_York", 30)
        for day in avail:
            assert "day" in day
            assert "start" in day
            assert "end" in day
            assert 1 <= day["day"] <= 7  # ISO weekday: Mon=1 ... Sun=7

    def test_availability_times_in_hhmm_format(self):
        from scripts.seed_doctors import _build_availability

        avail = _build_availability("America/New_York", 30)
        for day in avail:
            start_parts = day["start"].split(":")
            end_parts = day["end"].split(":")
            assert len(start_parts) == 2, f"Bad start format: {day['start']}"
            assert len(end_parts) == 2, f"Bad end format: {day['end']}"
            start_h = int(start_parts[0])
            start_m = int(start_parts[1])
            end_h = int(end_parts[0])
            end_m = int(end_parts[1])
            assert 0 <= start_h <= 23
            assert 0 <= start_m <= 59
            assert 0 <= end_h <= 23
            assert 0 <= end_m <= 59
            assert end_h * 60 + end_m > start_h * 60 + start_m, (
                f"End time must be after start time for day {day['day']}"
            )

    def test_availability_excludes_weekends(self):
        from scripts.seed_doctors import _build_availability

        avail = _build_availability("America/New_York", 30)
        days = {d["day"] for d in avail}
        # Saturday=6, Sunday=7 should not have slots
        assert 6 not in days, "Weekends should not have availability"
        assert 7 not in days, "Weekends should not have availability"


class TestIdempotency:
    """Verify the seed script is idempotent."""

    @pytest.mark.asyncio
    async def test_skips_existing_emails(self):
        """Running twice should skip existing emails, not create duplicates."""
        from scripts.seed_doctors import _get_fictional_doctors, seed_doctors

        mock_session_factory = MagicMock()
        mock_session = MagicMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_factory.return_value = mock_session

        # Simulate all existing doctors so all are skipped
        existing_users = []
        for doc_data in _get_fictional_doctors():
            user = MagicMock()
            user.email = doc_data["email"]
            existing_users.append(user)

        mock_result = MagicMock()
        mock_result.scalars().all.return_value = existing_users
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.commit = AsyncMock()
        mock_session.flush = AsyncMock()
        mock_session.add = MagicMock()

        with (
            patch("scripts.seed_doctors.get_settings") as mock_settings,
            patch("scripts.seed_doctors.get_session_factory", return_value=mock_session_factory),
        ):
            mock_settings.return_value = MagicMock(ENVIRONMENT="development")
            summary = await seed_doctors()

        assert summary["created"] == 0, "Should skip all when all emails exist"
        assert summary["skipped"] == 8, "All 8 should be skipped"

    @pytest.mark.asyncio
    async def test_no_duplicate_creations(self):
        """Ensure each doctor is created exactly once per run."""
        from scripts.seed_doctors import seed_doctors

        mock_session_factory = MagicMock()
        mock_session = MagicMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_factory.return_value = mock_session

        # No existing doctors
        mock_result = MagicMock()
        mock_result.scalars().all.return_value = []
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.add = MagicMock()
        mock_session.flush = AsyncMock()
        mock_session.commit = AsyncMock()

        with (
            patch("scripts.seed_doctors.get_settings") as mock_settings,
            patch("scripts.seed_doctors.get_session_factory", return_value=mock_session_factory),
        ):
            mock_settings.return_value = MagicMock(ENVIRONMENT="development")
            summary = await seed_doctors()

        assert summary["created"] == 8, "All 8 should be created when none exist"
        assert summary["skipped"] == 0, "None should be skipped"
        # Verify add was called 16 times (8 Users + 8 DoctorProfiles)
        assert mock_session.add.call_count == 16


class TestEnvironmentProtection:
    """Verify the script refuses to run against production."""

    @pytest.mark.asyncio
    async def test_refuses_production_environment(self):
        """Must raise RuntimeError when ENVIRONMENT=production."""
        from scripts.seed_doctors import seed_doctors

        with patch("scripts.seed_doctors.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(ENVIRONMENT="production")
            with pytest.raises(RuntimeError, match="Refusing to seed"):
                await seed_doctors()

    @pytest.mark.asyncio
    async def test_allows_development_environment(self):
        """Should work fine when ENVIRONMENT=development."""
        from scripts.seed_doctors import seed_doctors

        mock_session_factory = MagicMock()
        mock_session = MagicMock()
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_session_factory.return_value = mock_session

        mock_result = MagicMock()
        mock_result.scalars().all.return_value = []
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.add = MagicMock()
        mock_session.flush = AsyncMock()
        mock_session.commit = AsyncMock()

        with (
            patch("scripts.seed_doctors.get_settings") as mock_settings,
            patch("scripts.seed_doctors.get_session_factory", return_value=mock_session_factory),
        ):
            mock_settings.return_value = MagicMock(ENVIRONMENT="development")
            summary = await seed_doctors()

        assert summary["created"] == 8


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
