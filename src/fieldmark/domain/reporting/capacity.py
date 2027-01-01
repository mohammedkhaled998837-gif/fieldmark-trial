"""How much of the team's working time the book actually filled.

The crew page says how many hours each technician put on the book, and the
scorecard says what share of them could be billed. Neither answers the question
a hiring decision starts from: how much of the time the team was paid for was
filled at all. An hour nobody booked is not a cheap hour, it is the hour that
pays for the van, the tools and the wage.

The room is the working days in the window times each technician's own daily
capacity, so a part-timer and a full-timer are not measured as if they were the
same. The hours come from the labour entries, because the rota is a promise.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds, instants
from fieldmark.domain.terms import in_force
from fieldmark.domain.workorder_clock import WORKING_DAYS


@dataclass(frozen=True)
class CapacityRow:
    """One technician's room in the window and how much of it was used."""

    code: str
    name: str
    days: int
    room_minutes: int
    booked_minutes: int
    billable_minutes: int
    used_bp: int = field(init=False)
    billable_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the two shares as fields, so the JSON carries them."""
        object.__setattr__(
            self,
            "used_bp",
            0
            if self.room_minutes == 0
            else round(10_000 * self.booked_minutes / self.room_minutes),
        )
        object.__setattr__(
            self,
            "billable_bp",
            0
            if self.room_minutes == 0
            else round(10_000 * self.billable_minutes / self.room_minutes),
        )


@dataclass(frozen=True)
class CapacityReport:
    """Every technician on the rota, the emptiest first."""

    since: str
    until: str
    days: int
    rows: list[CapacityRow] = field(default_factory=list)

    @property
    def room_minutes(self) -> int:
        """The team's working minutes in the window."""
        return sum(row.room_minutes for row in self.rows)

    @property
    def booked_minutes(self) -> int:
        """What was booked against that room."""
        return sum(row.booked_minutes for row in self.rows)


def working_days_between(start: date, end: date) -> int:
    """The days in a run that the trade works, both ends included."""
    if end < start:
        return 0
    count = 0
    day = start
    while day <= end:
        if day.weekday() in WORKING_DAYS:
            count += 1
        day += timedelta(days=1)
    return count


def capacity_report(store: Store, *, days: int = 90, until: date | None = None) -> CapacityReport:
    """Read the room each technician had and what was booked into it."""
    start, end = bounds(store, days=days, until=until)
    worked = working_days_between(start, end)
    rows = store.query_all(
        "SELECT t.id,t.status,t.code AS code, t.name AS name, t.daily_capacity_minutes AS capacity,"
        " coalesce(sum(l.minutes), 0) AS booked,"
        " coalesce(sum(CASE WHEN l.billable = 1 THEN l.minutes ELSE 0 END), 0) AS billable"
        " FROM technicians t LEFT JOIN work_order_labour l"
        " ON l.technician_id = t.id AND l.started_at >= ? AND l.started_at < ?"
        " GROUP BY t.id, t.code, t.name, t.daily_capacity_minutes"
        " ORDER BY t.code",
        instants(store, start, end),
    )
    found = [
        CapacityRow(
            code=row.text("code"),
            name=row.text("name"),
            days=worked,
            room_minutes=worked * row.integer("capacity"),
            booked_minutes=row.integer("booked"),
            billable_minutes=row.integer("billable"),
        )
        for row in rows
        if in_force(store, row.text("id"), end, row.text("status")) or row.integer("booked")
    ]
    found.sort(key=lambda row: (row.used_bp, row.code))
    return CapacityReport(since=start.isoformat(), until=end.isoformat(), days=worked, rows=found)
