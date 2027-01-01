"""Time handling.

Every component that needs the current instant takes a :class:`Clock` instead
of calling :func:`datetime.now`, which keeps date-dependent rules testable and
stops import-time values leaking into the domain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo

UTC = timezone.utc


class Clock(Protocol):
    """A source of the current instant, always timezone aware."""

    def now(self) -> datetime:
        """Return the current instant in UTC."""


class SystemClock:
    """The wall clock of the machine running the command."""

    def now(self) -> datetime:
        return datetime.now(tz=UTC)


@dataclass
class FrozenClock:
    """A clock that only moves when a test moves it."""

    instant: datetime
    moves: list[timedelta] = field(default_factory=list)

    def now(self) -> datetime:
        if self.instant.tzinfo is None:
            raise ValueError("FrozenClock needs a timezone-aware instant")
        return self.instant

    def advance(self, delta: timedelta) -> datetime:
        if delta < timedelta(0):
            raise ValueError("time cannot move backwards")
        self.instant = self.instant + delta
        self.moves.append(delta)
        return self.instant


def to_utc(moment: datetime) -> datetime:
    """Normalise an aware instant to UTC, refusing naive ones."""
    if moment.tzinfo is None:
        raise ValueError("naive datetimes have no place in stored records")
    return moment.astimezone(UTC)


def format_instant(moment: datetime) -> str:
    """Render an instant the way every stored timestamp is written."""
    return to_utc(moment).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_instant(text: str) -> datetime:
    """Read a stored timestamp back into an aware UTC instant."""
    candidate = text.strip()
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    return to_utc(datetime.fromisoformat(candidate))


def local_day(moment: datetime, zone: str) -> date:
    """The calendar day an instant falls on where the work happens.

    A stored timestamp is UTC, and the day part of it is the day in London: a
    job reported at half past ten at night in Athens is written down as the day
    before. Comparing that day with a contract's start or a quote's last day
    answers the wrong question for everybody east or west of UTC, so every
    "which day was that" goes through here with the place's own zone.
    """
    return to_utc(moment).astimezone(ZoneInfo(zone)).date()


def day_bounds(day: date, zone: str) -> tuple[str, str]:
    """The two instants a local day runs between, as stored timestamps.

    A day is not a slice of UTC. A visit booked for half past midnight in Athens
    is stored under the evening before, so asking which day a visit belongs to
    by its stored text puts it on the wrong day for everybody east or west of
    London. The bounds are half open: the first instant is inside the day and
    the second is already the next one.
    """
    where = ZoneInfo(zone)
    opens = datetime.combine(day, datetime.min.time(), tzinfo=where)
    closes = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=where)
    return format_instant(opens), format_instant(closes)
