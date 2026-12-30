"""How many days each technician was actually on the tools.

The crew report counts the hours and the scorecard puts a value on them. Neither
says how the days were shaped: a technician with forty hours in four long days
and one with forty hours across fifteen short visits are the same number on the
crew page and a different week in the diary. Days worked is also the figure a
manager checks a timesheet against, because a person cannot be on site more days
than the month holds.

Days are counted from the labour entries, so a day is a day somebody wrote work
against, not a day the rota meant them to.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants, narrow


@dataclass(frozen=True)
class TechnicianDays:
    """One technician's window: the days worked, and what each day carried."""

    code: str
    name: str
    days: int
    visits: int
    jobs: int
    minutes: int
    minutes_per_day: int = field(init=False)
    visits_per_day: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the two averages as fields, so the JSON carries what the table shows."""
        object.__setattr__(
            self, "minutes_per_day", 0 if self.days == 0 else round(self.minutes / self.days)
        )
        object.__setattr__(
            self, "visits_per_day", 0 if self.days == 0 else round(10 * self.visits / self.days)
        )


@dataclass(frozen=True)
class DayBand:
    """One band of how full a working day was, and the days that fell in it."""

    band: str
    technicians: int
    days: int
    minutes: int
    visits: int


DAY_BANDS = (
    ("under four hours", 0, 239),
    ("four to six hours", 240, 359),
    ("six to seven and a half", 360, 449),
    ("a full day and over", 450, 100_000),
)


def _day_band(minutes_per_day: int) -> str:
    """Which band an average day falls in."""
    for name, low, high in DAY_BANDS:
        if low <= minutes_per_day <= high:
            return name
    return "a full day and over"


def days_by_band(report: DaysReport) -> list[DayBand]:
    """Gather the technicians by how full their average working day was, thinnest first.

    A name per row says whose diary is thin. The bands say how much of the
    capacity the book is using at all, which is the question behind hiring and
    behind a round of visits that could be packed tighter.
    """
    order = {name: index for index, (name, _, _) in enumerate(DAY_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _day_band(row.minutes_per_day)
        seen = gathered.setdefault(band, {"technicians": 0, "days": 0, "minutes": 0, "visits": 0})
        seen["technicians"] += 1
        seen["days"] += row.days
        seen["minutes"] += row.minutes
        seen["visits"] += row.visits
    bands = [
        DayBand(
            band=name,
            technicians=counts["technicians"],
            days=counts["days"],
            minutes=counts["minutes"],
            visits=counts["visits"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class DaysReport:
    """Every technician who worked in the window, the most days first."""

    since: str
    until: str
    days: int
    rows: list[TechnicianDays] = field(default_factory=list)

    @property
    def worked_days(self) -> int:
        """Days worked across the team, counting a shared day once per person."""
        return sum(row.days for row in self.rows)

    @property
    def minutes(self) -> int:
        """All the time the team booked."""
        return sum(row.minutes for row in self.rows)

    @property
    def busiest(self) -> int:
        """The most days any one technician worked."""
        return max((row.days for row in self.rows), default=0)


def technician_days(store: Store, *, window: Window) -> DaysReport:
    """Count the distinct days each technician booked time on, and what they carried.

    A technician with no labour in the window is left out: this page is about the
    shape of the days that were worked, and a person who worked none has no shape
    to describe. ``report utilisation`` is the page that names them.
    """
    statement = (
        "SELECT t.code AS code, t.name AS name,"
        " count(DISTINCT substr(l.started_at, 1, 10)) AS days,"
        " count(*) AS visits, count(DISTINCT l.work_order_id) AS jobs,"
        " coalesce(sum(l.minutes), 0) AS minutes"
        " FROM work_order_labour l JOIN technicians t ON t.id = l.technician_id"
        " WHERE 1 = 1"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="l.started_at",
        moments=None if window is None else instants(store, window.start, window.end),
    )
    statement += " GROUP BY t.id, t.code, t.name ORDER BY days DESC, t.code"
    rows = [
        TechnicianDays(
            code=row.text("code"),
            name=row.text("name"),
            days=row.integer("days"),
            visits=row.integer("visits"),
            jobs=row.integer("jobs"),
            minutes=row.integer("minutes"),
        )
        for row in store.query_all(statement, parameters)
    ]
    return DaysReport(
        since=window.since, until=window.until, days=(window.end - window.start).days + 1, rows=rows
    )


@dataclass(frozen=True)
class MonthDays:
    """One month of working days: how many were worked and what each carried."""

    month: str
    days: int
    visits: int
    jobs: int
    minutes: int


def days_by_month(store: Store, *, window: Window) -> list[MonthDays]:
    """Gather the working days under the month they fell in, newest month first.

    The technician view says how full one person's days were. The month view
    says how much of the month the trade worked at all: a month with half the
    usual days is a month of holidays or a month nobody wrote the day down, and
    a timesheet is checked against exactly that. A day worked by two people is
    counted once, because it is one day of the month.
    """
    statement = (
        "SELECT substr(l.started_at, 1, 7) AS month,"
        " count(DISTINCT substr(l.started_at, 1, 10)) AS days,"
        " count(*) AS visits, count(DISTINCT l.work_order_id) AS jobs,"
        " coalesce(sum(l.minutes), 0) AS minutes"
        " FROM work_order_labour l WHERE 1 = 1"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="l.started_at",
        moments=None if window is None else instants(store, window.start, window.end),
    )
    statement += " GROUP BY month ORDER BY month DESC"
    return [
        MonthDays(
            month=row.text("month"),
            days=row.integer("days"),
            visits=row.integer("visits"),
            jobs=row.integer("jobs"),
            minutes=row.integer("minutes"),
        )
        for row in store.query_all(statement, parameters)
    ]
