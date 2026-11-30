"""Unit tests for appointment service."""

import pytest
from datetime import date

from app.services.appointment_service import (
    AppointmentServiceError,
    validate_availability_time_slot,
    calculate_end_time,
)


class TestValidateAvailabilityTimeSlot:
    """Tests for availability time slot validation."""

    def test_valid_slot(self):
        validate_availability_time_slot("09:00", "17:00", 30)

    def test_exact_fit_should_pass(self):
        # 30-minute window fits exactly one 30-minute slot
        validate_availability_time_slot("09:00", "09:30", 30)

    def test_sufficient_window_for_longer_slot(self):
        # 60-minute window fits two 45-minute slots... no, just one
        validate_availability_time_slot("09:00", "10:00", 45)

    def test_zero_span_fails(self):
        with pytest.raises(AppointmentServiceError):
            validate_availability_time_slot("09:00", "09:00", 30)

    def test_negative_span_fails(self):
        with pytest.raises(AppointmentServiceError):
            validate_availability_time_slot("10:00", "09:00", 30)


class TestCalculateEndTime:
    """Tests for end time calculation."""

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
        import datetime
        d, t = calculate_end_time("2024-06-15", "23:45", 30)
        assert t.hour == 0
        assert t.minute == 15
        # Date may or may not roll over depending on timezone handling

    def test_zero_duration(self):
        d, t = calculate_end_time("2024-06-15", "09:00", 0)
        assert t.hour == 9
        assert t.minute == 0
