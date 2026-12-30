"""Time that was worked and never billed, and what it was worth.

`report crew` keeps the billable minutes apart from the rest and the scorecard
turns the billable share into a percentage. Neither puts a price on the
difference. A technician who gave away ten hours is not a percentage, they are a
number of pounds the business paid out and did not recover, and that number is
what a manager can actually decide about.

The rate is the rate the hours were booked at, which is the rate the customer
would have been charged, so the figure is what the time would have earned rather
than what it cost to employ somebody.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants, narrow
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class GivenAway:
    """One technician's unbillable time in the window, and what it was worth."""

    code: str
    name: str
    visits: int
    minutes: int
    given_minutes: int
    given_cents: int
    share_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the share of time given away as a field, so the JSON carries it."""
        object.__setattr__(
            self,
            "share_bp",
            0 if self.minutes == 0 else divide_rounded(10_000 * self.given_minutes, self.minutes),
        )


@dataclass(frozen=True)
class GivenBand:
    """One band of unbilled time, the people in it and what the time was worth."""

    band: str
    people: int
    minutes: int
    given_minutes: int
    given_cents: int


GIVEN_BANDS = (
    ("under a tenth", 0, 999),
    ("a tenth to a quarter", 1000, 2499),
    ("a quarter to a half", 2500, 4999),
    ("half or more", 5000, 10000),
)


def _given_band(share_bp: int) -> str:
    """Which band a share of time given away falls in."""
    for name, low, high in GIVEN_BANDS:
        if low <= share_bp <= high:
            return name
    return "half or more"


def given_away_by_band(report: GivenAwayReport) -> list[GivenBand]:
    """Gather the technicians by the share of their time they gave away.

    A name per row is a conversation about one person's week. The bands say how
    much of the day is being given away in the trade, which is a pricing
    decision rather than a discipline one.
    """
    order = {name: index for index, (name, _, _) in enumerate(GIVEN_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _given_band(row.share_bp)
        seen = gathered.setdefault(band, {"people": 0, "minutes": 0, "given": 0, "cents": 0})
        seen["people"] += 1
        seen["minutes"] += row.minutes
        seen["given"] += row.given_minutes
        seen["cents"] += row.given_cents
    bands = [
        GivenBand(
            band=name,
            people=counts["people"],
            minutes=counts["minutes"],
            given_minutes=counts["given"],
            given_cents=counts["cents"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class GivenAwayReport:
    """Every technician who gave time away, the most expensive first."""

    since: str
    until: str
    rows: list[GivenAway] = field(default_factory=list)

    @property
    def given_minutes(self) -> int:
        """Hours the team worked and did not bill."""
        return sum(row.given_minutes for row in self.rows)

    @property
    def given_cents(self) -> int:
        """What that time would have earned at the rates it was booked at."""
        return sum(row.given_cents for row in self.rows)

    @property
    def minutes(self) -> int:
        """All the time the same people booked."""
        return sum(row.minutes for row in self.rows)

    @property
    def share_bp(self) -> int:
        """The team's share of unbillable time, in basis points."""
        if self.minutes == 0:
            return 0
        return divide_rounded(10_000 * self.given_minutes, self.minutes)


def given_away(store: Store, *, window: Window) -> GivenAwayReport:
    """Read the unbillable labour per technician and price it at the booked rate.

    Time on a cancelled job counts as given away: the day was used and nothing can
    be charged for it. That is the same reading ``report crew`` takes of what is
    billable, so the two pages cannot disagree about which hours were paid for.
    """
    statement = (
        "SELECT t.code AS code, t.name AS name, count(*) AS visits,"
        " coalesce(sum(l.minutes), 0) AS minutes,"
        " coalesce(sum(CASE WHEN l.billable = 0 OR w.status = 'cancelled'"
        " THEN l.minutes ELSE 0 END), 0) AS given_minutes,"
        " coalesce(sum(CASE WHEN l.billable = 0 OR w.status = 'cancelled'"
        " THEN l.minutes * l.rate_cents / 60 ELSE 0 END), 0) AS given_cents"
        " FROM work_order_labour l"
        " JOIN technicians t ON t.id = l.technician_id"
        " JOIN work_orders w ON w.id = l.work_order_id"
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
    statement += " GROUP BY t.id, t.code, t.name"
    rows = [
        GivenAway(
            code=row.text("code"),
            name=row.text("name"),
            visits=row.integer("visits"),
            minutes=row.integer("minutes"),
            given_minutes=row.integer("given_minutes"),
            given_cents=row.integer("given_cents"),
        )
        for row in store.query_all(statement, parameters)
    ]
    rows = [row for row in rows if row.given_minutes > 0]
    rows.sort(key=lambda row: (-row.given_cents, row.code))
    return GivenAwayReport(since=window.since, until=window.until, rows=rows)


@dataclass(frozen=True)
class MonthGiven:
    """One month of unbillable time, and what it would have earned."""

    month: str
    minutes: int
    given_minutes: int
    given_cents: int


def given_away_by_month(store: Store, *, window: Window) -> list[MonthGiven]:
    """Time worked and not billed, gathered under the month it was worked.

    The technician view is a conversation about a week and the account view is a
    pricing one. The month says whether the giving away is a habit or an
    accident: a month that stands out is a job somebody decided not to bill, and
    an even spread is a rate card that never covered the work.
    """
    statement = (
        "SELECT l.started_at AS started_at, l.minutes AS minutes,"
        " CASE WHEN l.billable = 0 OR w.status = 'cancelled'"
        " THEN l.minutes ELSE 0 END AS given_minutes,"
        " CASE WHEN l.billable = 0 OR w.status = 'cancelled'"
        " THEN l.minutes * l.rate_cents / 60 ELSE 0 END AS given_cents"
        " FROM work_order_labour l"
        " JOIN work_orders w ON w.id = l.work_order_id"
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
    gathered: dict[str, list[int]] = {}
    for row in store.query_all(statement, parameters):
        # The month is the month where the hour was worked: read from the stored
        # instant in the operator's zone, so an hour after midnight on the first
        # of the month is that month's and not the last one's.
        worked_on = local_day(parse_instant(row.text("started_at")), store.zone)
        counted = gathered.setdefault(worked_on.strftime("%Y-%m"), [0, 0, 0])
        counted[0] += row.integer("minutes")
        counted[1] += row.integer("given_minutes")
        counted[2] += row.integer("given_cents")
    rows = [
        MonthGiven(
            month=month,
            minutes=counted[0],
            given_minutes=counted[1],
            given_cents=counted[2],
        )
        for month, counted in sorted(gathered.items(), reverse=True)
    ]
    return [row for row in rows if row.given_minutes > 0]


@dataclass(frozen=True)
class CustomerGiven:
    """One account, the time given away on its work and what it was worth."""

    customer_code: str
    minutes: int
    given_minutes: int
    given_cents: int


def given_away_by_customer(store: Store, *, window: Window) -> list[CustomerGiven]:
    """Time the team worked and did not bill, gathered under the account it served.

    The technician view is a conversation about a week. The account view is a
    pricing one: work quietly given away is either a relationship worth keeping
    or a contract sold too cheap, and the difference matters at renewal. The
    minutes come off the same labour entries the technician view reads, on the
    same rule, so the two pages add up to each other.
    """
    statement = (
        "SELECT c.code AS code, coalesce(sum(l.minutes), 0) AS minutes,"
        " coalesce(sum(CASE WHEN l.billable = 0 OR w.status = 'cancelled'"
        " THEN l.minutes ELSE 0 END), 0) AS given_minutes,"
        " coalesce(sum(CASE WHEN l.billable = 0 OR w.status = 'cancelled'"
        " THEN l.minutes * l.rate_cents / 60 ELSE 0 END), 0) AS given_cents"
        " FROM work_order_labour l"
        " JOIN work_orders w ON w.id = l.work_order_id"
        " JOIN customers c ON c.id = w.customer_id"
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
    statement += " GROUP BY c.id, c.code ORDER BY given_cents DESC, c.code"
    rows = [
        CustomerGiven(
            customer_code=row.text("code"),
            minutes=row.integer("minutes"),
            given_minutes=row.integer("given_minutes"),
            given_cents=row.integer("given_cents"),
        )
        for row in store.query_all(statement, parameters)
    ]
    return [row for row in rows if row.given_minutes > 0]
