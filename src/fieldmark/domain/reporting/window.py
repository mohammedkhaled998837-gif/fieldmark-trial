"""The date window every time-boxed report is measured over.

Each report asks the same question first: which days am I counting? Writing it
once keeps the answers consistent, so "the last thirty days" means the same
thing in every table a manager reads side by side.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.clock import day_bounds, local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.errors import ValidationError


@dataclass(frozen=True)
class Window:
    """A run of whole days, both ends included."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValidationError("Use --since on or before --until", field="since")

    @property
    def since(self) -> str:
        """The first day, as it is written in a report."""
        return self.start.isoformat()

    @property
    def until(self) -> str:
        """The last day, as it is written in a report."""
        return self.end.isoformat()

    @property
    def opens_at(self) -> str:
        """The instant the window opens, for a comparison against stored times."""
        return f"{self.start.isoformat()}T00:00:00"

    @property
    def closes_before(self) -> str:
        """The instant just past the window, so a half-open range can use it."""
        return f"{(self.end + timedelta(days=1)).isoformat()}T00:00:00"


def window(store: Store, *, days: int, until: date | None = None) -> Window:
    """The last ``days`` days ending on ``until``, or on the operator's today."""
    if days <= 0:
        raise ValueError("the window has to be some days")
    end = until or local_day(store.clock.now(), store.zone)
    return Window(start=end - timedelta(days=days - 1), end=end)


def bounds(store: Store, *, days: int, until: date | None = None) -> tuple[date, date]:
    """The first and last day of the window, which is what most callers want."""
    span = window(store, days=days, until=until)
    return span.start, span.end


def instants(store: Store, start: date, end: date) -> tuple[str, str]:
    """The two instants a run of local days runs between, as stored timestamps.

    A report counts the days the manager means, so its edges are midnights where
    the work happens rather than midnights in UTC: a job reported at half past
    midnight in Athens belongs to the day the manager just read.
    """
    opens = "" if start == date.min else day_bounds(start, store.zone)[0]
    closes = day_bounds(end + timedelta(days=1), store.zone)[0]
    return opens, closes


def day_of(store: Store, moment: str | None) -> str | None:
    """The day an instant falls on where the work happens, or nothing.

    A row that says when a job was closed is read by a manager comparing it with
    the days they named, so the day has to be the day there rather than the day
    part of the stored UTC text.
    """
    if moment is None or not moment.strip():
        return None
    return local_day(parse_instant(moment), store.zone).isoformat()


def day_text(store: Store, moment: str | None) -> str:
    """The day an instant falls on where the work happens, empty when there is none."""
    return day_of(store, moment) or ""


def edge_days(span: Window | None) -> tuple[str, str]:
    """The first and last day a report prints, both empty when it reads the whole book."""
    return ("", "") if span is None else (span.since, span.until)


def optional_instants(
    store: Store, span: Window | None
) -> tuple[str, str, str] | tuple[None, None, None]:
    """What ``? IS NULL OR (column >= ? AND column < ?)`` binds, all empty for no window.

    The first value only says whether there is a window. The other two are the
    midnights from :func:`instants`.
    """
    if span is None:
        return None, None, None
    return (span.since, *instants(store, span.start, span.end))


def narrow(
    statement: str,
    parameters: tuple[str, ...],
    span: Window | None,
    *,
    column: str,
    moments: tuple[str, str] | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Add a window to a statement that filters on ``column``, if there is one.

    ``column`` names a date column in the query and comes from this codebase,
    never from a caller; the two days are bound. Every time-boxed report narrows
    its query the same way, so "the last thirty days" means one thing. A column
    that holds an instant rather than a day passes ``moments`` - the two
    midnights it runs between where the work happens - and the column is then
    compared as it is stored rather than by its day part in UTC.
    """
    if span is None:
        return statement, parameters
    if moments is not None:
        return (
            statement + f" AND {column} >= ? AND {column} < ?",
            (*parameters, *moments),
        )
    return (
        statement + f" AND {column} BETWEEN ? AND ?",
        (*parameters, span.since, span.until),
    )
