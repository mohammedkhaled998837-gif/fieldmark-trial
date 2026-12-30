"""One page per technician: the work, the hours, and what the hours were worth.

The crew report counts time and the fix report counts jobs that had to come
back, and each on its own answers half a question. A manager deciding who to put
on the difficult jobs wants both at once, with the billable share and the value
per hour beside them, because a technician who books forty hours and gives half
of them away does not look the same as one who books twenty and charges for all
of them.

Nothing is recomputed here: the hours come from ``crew_report`` and the closing
record from ``fix_report``, so the scorecard cannot disagree with the two
reports it is built from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.reporting.crew import crew_report
from fieldmark.domain.reporting.fixes import fix_report


@dataclass(frozen=True)
class ScorecardRow:
    """One technician's window: the hours, the value, and how the work held."""

    technician_id: str
    code: str
    name: str
    visits: int
    jobs: int
    minutes: int
    billable_minutes: int
    value_cents: int
    closed: int
    reopened: int
    billable_bp: int = field(init=False)
    stuck_bp: int = field(init=False)
    per_hour_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Work out the three ratios once, as fields the JSON can carry.

        The per-hour figure is the labour's value over the hours booked, billable
        or not, so a technician who gives time away shows a lower hour rather than
        the same hour with a smaller total.
        """
        object.__setattr__(
            self,
            "billable_bp",
            0 if self.minutes == 0 else round(10_000 * self.billable_minutes / self.minutes),
        )
        object.__setattr__(
            self,
            "stuck_bp",
            0 if self.closed == 0 else round(10_000 * (self.closed - self.reopened) / self.closed),
        )
        object.__setattr__(
            self,
            "per_hour_cents",
            0 if self.minutes == 0 else round(self.value_cents * 60 / self.minutes),
        )

    @property
    def hours(self) -> str:
        """The booked time as hours and minutes, which is how a person reads it."""
        return f"{self.minutes // 60}:{self.minutes % 60:02d}"


@dataclass(frozen=True)
class BillableBand:
    """One band of billable share, the people in it and the hours they booked."""

    band: str
    people: int
    minutes: int
    billable_minutes: int
    value_cents: int


BILLABLE_BANDS = (
    ("under half", 0, 4999),
    ("half to three quarters", 5000, 7499),
    ("three quarters up", 7500, 8999),
    ("almost all", 9000, 10000),
)


def _band_of(billable_bp: int) -> str:
    """Which band a billable share falls in."""
    for name, low, high in BILLABLE_BANDS:
        if low <= billable_bp <= high:
            return name
    return "almost all"


def scorecard_by_band(report: ScorecardReport) -> list[BillableBand]:
    """Gather the technicians by the share of their hours that could be billed.

    One page per person is what a supervisor reads. Counted by band it is the
    question the owner asks, which is whether the day is being written down as
    it is worked, or whether the paperwork is losing hours nobody billed.
    """
    order = {name: index for index, (name, _, _) in enumerate(BILLABLE_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _band_of(row.billable_bp)
        seen = gathered.setdefault(band, {"people": 0, "minutes": 0, "billable": 0, "value": 0})
        seen["people"] += 1
        seen["minutes"] += row.minutes
        seen["billable"] += row.billable_minutes
        seen["value"] += row.value_cents
    bands = [
        BillableBand(
            band=name,
            people=counts["people"],
            minutes=counts["minutes"],
            billable_minutes=counts["billable"],
            value_cents=counts["value"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class ScorecardReport:
    """Every technician the window touched, the most valuable hour first."""

    since: str
    until: str
    rows: list[ScorecardRow] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        """All the time the team booked."""
        return sum(row.minutes for row in self.rows)

    @property
    def billable_minutes(self) -> int:
        """The part of that time the book could charge for."""
        return sum(row.billable_minutes for row in self.rows)

    @property
    def value_cents(self) -> int:
        """What the labour was worth at the rates it was booked at."""
        return sum(row.value_cents for row in self.rows)

    @property
    def closures(self) -> int:
        """Closures across the page, counted per technician as ``report fixes`` does.

        A job two technicians closed is two closures, which is the same count the
        fix report makes, so the two pages agree on the number they share.
        """
        return sum(row.closed for row in self.rows)

    @property
    def billable_bp(self) -> int:
        """The team's billable share, in basis points."""
        if self.minutes == 0:
            return 0
        return round(10_000 * self.billable_minutes / self.minutes)


def scorecards(store: Store, *, days: int = 90, until: date | None = None) -> ScorecardReport:
    """Join the crew and fix reports on the technician, and rank by value per hour.

    A technician who appears in only one of the two is still on the page: someone
    who closed jobs without booking time, or booked time on nothing closed, is a
    record worth looking at rather than a row worth dropping.
    """
    crew = crew_report(store, days=days, until=until)
    fixes = fix_report(store, days=days, until=until)
    hours = {row.technician_id: row for row in crew.rows}
    closed = {row.technician_id: row for row in fixes.rows}
    rows: list[ScorecardRow] = []
    for technician_id in sorted(set(hours) | set(closed)):
        time = hours.get(technician_id)
        work = closed.get(technician_id)
        rows.append(
            ScorecardRow(
                technician_id=technician_id,
                code=time.code if time else work.code if work else "",
                name=time.name if time else work.name if work else "",
                visits=time.visits if time else 0,
                jobs=time.jobs if time else 0,
                minutes=time.minutes if time else 0,
                billable_minutes=time.billable_minutes if time else 0,
                value_cents=time.value_cents if time else 0,
                closed=work.closed if work else 0,
                reopened=work.reopened if work else 0,
            )
        )
    rows.sort(key=lambda row: (-row.per_hour_cents, row.code))
    return ScorecardReport(since=crew.since, until=crew.until, rows=rows)


@dataclass(frozen=True)
class MonthScorecard:
    """One month of the team: the hours, the value and how the work held."""

    month: str
    visits: int
    jobs: int
    minutes: int
    billable_minutes: int
    value_cents: int
    closed: int
    reopened: int
    billable_bp: int = field(init=False)
    stuck_bp: int = field(init=False)
    per_hour_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Work out the three ratios once, as fields the JSON can carry."""
        object.__setattr__(
            self,
            "billable_bp",
            0 if self.minutes == 0 else round(10_000 * self.billable_minutes / self.minutes),
        )
        object.__setattr__(
            self,
            "stuck_bp",
            0 if self.closed == 0 else round(10_000 * (self.closed - self.reopened) / self.closed),
        )
        object.__setattr__(
            self,
            "per_hour_cents",
            0 if self.minutes == 0 else round(self.value_cents * 60 / self.minutes),
        )


def scorecards_by_month(
    store: Store, *, days: int = 180, until: date | None = None
) -> list[MonthScorecard]:
    """Gather the team's month under the month it was worked, newest month first.

    The technician page is a conversation about a person and the band page about
    the trade. The month page is the trend: a month whose hours held up while the
    billable share fell is a month the work changed shape, and a month whose
    closures started coming back is a month of new people or bad parts. The
    hours and the closures are the same two readings the technician page uses,
    taken month by month, so the months add back up to the window.
    """
    from fieldmark.domain.reporting.crew import crew_by_month
    from fieldmark.domain.reporting.fixes import fixes_by_month

    labour = {row.month: row for row in crew_by_month(store, days=days, until=until)}
    closures = {row.month: row for row in fixes_by_month(store, days=days, until=until)}
    months = sorted(set(labour) | set(closures), reverse=True)
    found = []
    for month in months:
        hours = labour.get(month)
        work = closures.get(month)
        found.append(
            MonthScorecard(
                month=month,
                visits=0 if hours is None else hours.visits,
                jobs=0 if hours is None else hours.jobs,
                minutes=0 if hours is None else hours.minutes,
                billable_minutes=0 if hours is None else hours.billable_minutes,
                value_cents=0 if hours is None else hours.value_cents,
                closed=0 if work is None else work.closed,
                reopened=0 if work is None else work.reopened,
            )
        )
    return found
