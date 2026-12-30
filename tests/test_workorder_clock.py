"""Attendance-time arithmetic: weekends, closing time and zone changes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fieldmark.domain.workorder_clock import (
    add_business_minutes,
    business_minutes_between,
    due_at,
    lateness_minutes,
    parse_clock_time,
)
from fieldmark.errors import ValidationError

UTC = timezone.utc
WINDOW = {"opens": "08:00", "closes": "18:00", "timezone": "UTC"}


def test_a_promise_inside_the_window_is_simple_arithmetic() -> None:
    start = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)  # a Monday
    assert add_business_minutes(start, 240, **WINDOW) == datetime(2026, 3, 2, 13, 0, tzinfo=UTC)


def test_a_fault_reported_before_opening_starts_the_clock_at_opening() -> None:
    start = datetime(2026, 3, 2, 6, 30, tzinfo=UTC)
    assert add_business_minutes(start, 60, **WINDOW) == datetime(2026, 3, 2, 9, 0, tzinfo=UTC)


def test_a_fault_reported_after_closing_starts_the_next_morning() -> None:
    start = datetime(2026, 3, 2, 19, 0, tzinfo=UTC)
    assert add_business_minutes(start, 120, **WINDOW) == datetime(2026, 3, 3, 10, 0, tzinfo=UTC)


def test_a_promise_that_runs_past_closing_continues_next_morning() -> None:
    start = datetime(2026, 3, 2, 17, 0, tzinfo=UTC)
    assert add_business_minutes(start, 120, **WINDOW) == datetime(2026, 3, 3, 9, 0, tzinfo=UTC)


def test_sunday_is_not_worked_by_default() -> None:
    saturday_evening = datetime(2026, 3, 7, 17, 30, tzinfo=UTC)
    assert add_business_minutes(saturday_evening, 60, **WINDOW) == datetime(
        2026, 3, 9, 8, 30, tzinfo=UTC
    )


def test_a_working_day_set_can_include_sunday() -> None:
    saturday_evening = datetime(2026, 3, 7, 17, 30, tzinfo=UTC)
    result = add_business_minutes(
        saturday_evening, 60, working_days=frozenset({0, 1, 2, 3, 4, 5, 6}), **WINDOW
    )
    assert result == datetime(2026, 3, 8, 8, 30, tzinfo=UTC)


def test_the_site_zone_decides_what_morning_means() -> None:
    start = datetime(2026, 3, 2, 5, 0, tzinfo=UTC)  # 07:00 in Cairo
    result = add_business_minutes(
        start, 120, opens="08:00", closes="18:00", timezone="Africa/Cairo"
    )
    assert result == datetime(2026, 3, 2, 8, 0, tzinfo=UTC)  # 10:00 Cairo


def test_minutes_are_counted_only_inside_the_window() -> None:
    start = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    end = datetime(2026, 3, 3, 10, 0, tzinfo=UTC)
    assert business_minutes_between(start, end, **WINDOW) == 540 + 120


def test_counting_refuses_a_backwards_range() -> None:
    start = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    with pytest.raises(ValidationError):
        business_minutes_between(start, start - timedelta(minutes=1), **WINDOW)


def test_lateness_is_zero_when_the_promise_was_met() -> None:
    due = datetime(2026, 3, 2, 12, 0, tzinfo=UTC)
    assert lateness_minutes(due, due - timedelta(minutes=30), **WINDOW) == 0
    assert lateness_minutes(due, datetime(2026, 3, 2, 13, 0, tzinfo=UTC), **WINDOW) == 60


def test_due_at_is_the_same_promise_stated_differently() -> None:
    start = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    assert due_at(start, 480, **WINDOW) == datetime(2026, 3, 2, 17, 0, tzinfo=UTC)


@pytest.mark.parametrize("value", ["", "8:00", "24:00", "0800", "18:60"])
def test_a_window_time_must_be_readable(value: str) -> None:
    with pytest.raises(ValidationError):
        parse_clock_time(value, field="opens")


def test_a_window_that_closes_before_it_opens_is_refused() -> None:
    with pytest.raises(ValidationError):
        add_business_minutes(
            datetime(2026, 3, 2, 9, 0, tzinfo=UTC),
            30,
            opens="18:00",
            closes="08:00",
            timezone="UTC",
        )


def test_a_promise_needs_a_positive_duration() -> None:
    with pytest.raises(ValidationError):
        add_business_minutes(datetime(2026, 3, 2, 9, 0, tzinfo=UTC), 0, **WINDOW)
