"""Business-hours arithmetic behind a response or resolution promise.

A promise of four hours means four hours during which someone could attend, not
four hours on the wall clock: a fault reported at five in the afternoon on
Saturday, at a site that opens at eight on Monday, is not late at nine on
Saturday evening. Everything here therefore counts minutes inside the site's
attendance window on working days, and rolls forward over the rest.

The arithmetic works in the site's own local time. On the two days a year a
zone changes its clocks, a promise is measured in wall-clock minutes, so a
four-hour promise that spans a spring-forward counts one hour of real time less;
that is the reading an operations manager expects from a printed rota, and it is
recorded here rather than hidden.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fieldmark.clock import UTC, to_utc
from fieldmark.errors import ValidationError

WORKING_DAYS = frozenset({0, 1, 2, 3, 4, 5})
MAX_SEARCH_DAYS = 400


def parse_clock_time(value: str, *, field: str) -> time:
    """Read a stored ``HH:MM`` into a time of day."""
    parts = value.split(":") if isinstance(value, str) else []
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
        raise ValidationError(f"{field} must be a time written as HH:MM", field=field)
    try:
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except ValueError as error:
        raise ValidationError(f"{field} must be a time written as HH:MM", field=field) from error


def _window_on(day: date, opens: time, closes: time, zone: ZoneInfo) -> tuple[datetime, datetime]:
    return (
        datetime.combine(day, opens, tzinfo=zone),
        datetime.combine(day, closes, tzinfo=zone),
    )


def _next_midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day + timedelta(days=1), time(0, 0), tzinfo=zone)


def add_business_minutes(
    start: datetime,
    minutes: int,
    *,
    opens: str,
    closes: str,
    timezone: str,
    working_days: frozenset[int] = WORKING_DAYS,
) -> datetime:
    """The instant ``minutes`` of attendance time after ``start``."""
    if minutes <= 0:
        raise ValidationError("a promise must allow at least one minute", field="minutes")
    zone = ZoneInfo(timezone)
    opening = parse_clock_time(opens, field="opens")
    closing = parse_clock_time(closes, field="closes")
    if opening >= closing:
        raise ValidationError("the attendance window must open before it closes", field="opens")
    remaining = minutes
    cursor = to_utc(start).astimezone(zone)
    for _ in range(MAX_SEARCH_DAYS):
        open_at, close_at = _window_on(cursor.date(), opening, closing, zone)
        if cursor.date().weekday() in working_days:
            if cursor < open_at:
                cursor = open_at
            if cursor < close_at:
                available = int((close_at - cursor).total_seconds() // 60)
                if remaining <= available:
                    return (cursor + timedelta(minutes=remaining)).astimezone(UTC)
                remaining -= available
        cursor = _next_midnight(cursor.date(), zone)
    raise ValidationError(
        "the promise cannot be met within a year of working days", field="minutes"
    )


def business_minutes_between(
    start: datetime,
    end: datetime,
    *,
    opens: str,
    closes: str,
    timezone: str,
    working_days: frozenset[int] = WORKING_DAYS,
) -> int:
    """How many attendance minutes fall between two instants."""
    zone = ZoneInfo(timezone)
    opening = parse_clock_time(opens, field="opens")
    closing = parse_clock_time(closes, field="closes")
    first = to_utc(start).astimezone(zone)
    last = to_utc(end).astimezone(zone)
    if last <= first:
        raise ValidationError("the later instant must come after the earlier one", field="end")
    total = 0
    cursor = first
    for _ in range(MAX_SEARCH_DAYS):
        open_at, close_at = _window_on(cursor.date(), opening, closing, zone)
        if cursor.date().weekday() in working_days:
            begin = max(cursor, open_at)
            finish = min(last, close_at)
            if finish > begin:
                total += int((finish - begin).total_seconds() // 60)
        if last <= _next_midnight(cursor.date(), zone):
            return total
        cursor = _next_midnight(cursor.date(), zone)
    raise ValidationError("the range is longer than a year of working days", field="end")


def due_at(
    start: datetime,
    minutes: int,
    *,
    opens: str,
    closes: str,
    timezone: str,
    working_days: frozenset[int] = WORKING_DAYS,
) -> datetime:
    """When a promise made at ``start`` falls due, in attendance time."""
    return add_business_minutes(
        start,
        minutes,
        opens=opens,
        closes=closes,
        timezone=timezone,
        working_days=working_days,
    )


def lateness_minutes(
    due: datetime,
    reached: datetime,
    *,
    opens: str,
    closes: str,
    timezone: str,
    working_days: frozenset[int] = WORKING_DAYS,
) -> int:
    """Attendance minutes by which ``reached`` misses ``due``; zero when early."""
    if to_utc(reached) <= to_utc(due):
        return 0
    return business_minutes_between(
        due, reached, opens=opens, closes=closes, timezone=timezone, working_days=working_days
    )
