"""Unit tests for appointment timezone conversion logic."""

import pytest
from datetime import date, time, datetime, timezone, timedelta
from zoneinfo import ZoneInfo

from app.services.appointment_service import (
    _utc_starts_ends,
    AppointmentTimezoneError,
    calculate_end_time,
)


class TestUtcStartsEnds:
    """Tests for _utc_starts_ends — local -> UTC conversion with DST handling."""

    def test_normal_conversion_america_new_york_summer(self):
        """2025-06-16 14:00 EDT (= 18:00 UTC), 30-min slot."""
        start, end = _utc_starts_ends(date(2025, 6, 16), time(14, 0), 30, "America/New_York")
        assert start == datetime(2025, 6, 16, 18, 0, tzinfo=timezone.utc)
        assert end == datetime(2025, 6, 16, 18, 30, tzinfo=timezone.utc)

    def test_normal_conversion_america_new_york_winter(self):
        """2025-01-15 14:00 EST (= 19:00 UTC), 30-min slot."""
        start, end = _utc_starts_ends(date(2025, 1, 15), time(14, 0), 30, "America/New_York")
        assert start == datetime(2025, 1, 15, 19, 0, tzinfo=timezone.utc)
        assert end == datetime(2025, 1, 15, 19, 30, tzinfo=timezone.utc)

    def test_normal_conversion_europe_london_summer(self):
        """2025-06-16 14:00 BST (= 13:00 UTC), 30-min slot."""
        start, end = _utc_starts_ends(date(2025, 6, 16), time(14, 0), 30, "Europe/London")
        assert start == datetime(2025, 6, 16, 13, 0, tzinfo=timezone.utc)
        assert end == datetime(2025, 6, 16, 13, 30, tzinfo=timezone.utc)

    def test_utc_timezone_no_offset(self):
        """UTC input should produce identical UTC output."""
        start, end = _utc_starts_ends(date(2025, 6, 16), time(14, 0), 30, "UTC")
        assert start == datetime(2025, 6, 16, 14, 0, tzinfo=timezone.utc)
        assert end == datetime(2025, 6, 16, 14, 30, tzinfo=timezone.utc)

    def test_different_slot_duration(self):
        """60-minute slot produces correct end time."""
        start, end = _utc_starts_ends(date(2025, 6, 16), time(10, 0), 60, "America/Los_Angeles")
        # 10:00 PDT = 17:00 UTC
        assert start == datetime(2025, 6, 16, 17, 0, tzinfo=timezone.utc)
        assert end == datetime(2025, 6, 16, 18, 0, tzinfo=timezone.utc)

    def test_crosses_hour_boundary(self):
        """Slot crossing hour boundary works correctly."""
        start, end = _utc_starts_ends(date(2025, 6, 16), time(14, 45), 30, "UTC")
        assert start == datetime(2025, 6, 16, 14, 45, tzinfo=timezone.utc)
        assert end == datetime(2025, 6, 16, 15, 15, tzinfo=timezone.utc)

    def test_crosses_day_boundary(self):
        """Slot crossing midnight wraps date correctly."""
        start, end = _utc_starts_ends(date(2025, 6, 16), time(23, 45), 30, "UTC")
        assert start == datetime(2025, 6, 16, 23, 45, tzinfo=timezone.utc)
        assert end == datetime(2025, 6, 17, 0, 15, tzinfo=timezone.utc)

    def test_spring_forward_gap_rejected(self):
        """Nonexistent time during spring-forward raises AppointmentTimezoneError."""
        with pytest.raises(AppointmentTimezoneError, match="spring-forward"):
            _utc_starts_ends(date(2025, 3, 9), time(2, 30), 30, "America/New_York")

    def test_fall_back_ambiguous_raises_error(self):
        """Ambiguous time during fall-back raises AppointmentTimezoneError.

        No default policy is applied — both valid UTC interpretations are reported
        so the caller can prompt the user for disambiguation.
        """
        with pytest.raises(AppointmentTimezoneError, match="ambiguous"):
            _utc_starts_ends(date(2025, 11, 2), time(1, 30), 30, "America/New_York")

    def test_unknown_timezone_raises_error(self):
        """Invalid IANA timezone name raises AppointmentTimezoneError."""
        with pytest.raises(AppointmentTimezoneError, match="Unknown IANA timezone"):
            _utc_starts_ends(date(2025, 6, 16), time(14, 0), 30, "Invalid/Zone")

    def test_adjacent_slots_not_overlapping(self):
        """Two adjacent slots produce non-overlapping UTC intervals."""
        start1, end1 = _utc_starts_ends(date(2025, 6, 16), time(14, 0), 30, "UTC")
        start2, end2 = _utc_starts_ends(date(2025, 6, 16), time(14, 30), 30, "UTC")
        # Adjacent: end1 == start2
        assert end1 == start2


class TestCalculateEndTimeBackwardCompat:
    """Tests for legacy calculate_end_time (kept for backward compat)."""

    def test_basic_calculation(self):
        d, t = calculate_end_time("2024-06-15", "09:00", 30)
        assert d == date(2024, 6, 15)
        assert t.hour == 9
        assert t.minute == 30

    def test_crosses_hour_boundary(self):
        d, t = calculate_end_time("2024-06-15", "08:45", 30)
        assert t.hour == 9
        assert t.minute == 15

    def test_crosses_day_boundary(self):
        d, t = calculate_end_time("2024-06-15", "23:45", 30)
        assert t.hour == 0
        assert t.minute == 15

    def test_zero_duration(self):
        d, t = calculate_end_time("2024-06-15", "09:00", 0)
        assert t.hour == 9
        assert t.minute == 0
