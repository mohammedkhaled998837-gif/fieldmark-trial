"""How fast the team actually answers, against the promise each job carries.

A promise is only worth what the answering record says. This groups the work
order book by priority and compares the minutes it really took to reply with
the minutes the contract allowed, so a priority that keeps missing shows up as
a number rather than an anecdote.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds, instants


@dataclass(frozen=True)
class ResponseRow:
    """One priority's answering record over the window."""

    priority: str
    jobs: int
    answered: int
    average_minutes: int
    promised_minutes: int
    late: int


@dataclass(frozen=True)
class LateBand:
    """One band of how often the promise was missed, and the work behind it."""

    band: str
    priorities: int
    jobs: int
    answered: int
    late: int


LATE_BANDS = (
    ("never late", 0, 0),
    ("up to a tenth", 1, 999),
    ("a tenth to a quarter", 1000, 2499),
    ("over a quarter", 2500, 10_000),
)


def _late_band(late_bp: int) -> str:
    """Which band a share of missed promises falls in."""
    for name, low, high in LATE_BANDS:
        if low <= late_bp <= high:
            return name
    return "over a quarter"


def response_by_band(report: ResponseReport) -> list[LateBand]:
    """Gather the priorities by how often their promise was missed, worst first.

    A priority per row says where the promise stands. The bands say how much of
    the work is being answered outside the promise at all, which is what a
    contract's penalty clause reads.
    """
    order = {name: index for index, (name, _, _) in enumerate(LATE_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        share = 0 if row.jobs == 0 else round(10_000 * row.late / row.jobs)
        band = _late_band(share)
        seen = gathered.setdefault(band, {"priorities": 0, "jobs": 0, "answered": 0, "late": 0})
        seen["priorities"] += 1
        seen["jobs"] += row.jobs
        seen["answered"] += row.answered
        seen["late"] += row.late
    bands = [
        LateBand(
            band=name,
            priorities=counts["priorities"],
            jobs=counts["jobs"],
            answered=counts["answered"],
            late=counts["late"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class ResponseReport:
    """Every priority that took work in the window, worst promise first."""

    since: str
    until: str
    rows: list[ResponseRow] = field(default_factory=list)

    @property
    def late(self) -> int:
        """Jobs that missed their response promise, answered or not."""
        return sum(row.late for row in self.rows)


def response_report(store: Store, *, days: int = 30, until: date | None = None) -> ResponseReport:
    """Answering speed per priority inside the window."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT priority, count(*) AS jobs,"
        " sum(CASE WHEN responded_at IS NOT NULL THEN 1 ELSE 0 END) AS answered,"
        " CAST(sum(CASE WHEN responded_at IS NOT NULL THEN"
        " (julianday(responded_at) - julianday(reported_at)) * 1440 ELSE 0 END)"
        " AS INTEGER) AS minutes,"
        " sum(CASE WHEN response_due_at IS NOT NULL AND response_due_at <"
        " coalesce(responded_at, ?) THEN 1 ELSE 0 END) AS late,"
        " coalesce(CAST(min(CASE WHEN response_due_at IS NOT NULL THEN"
        " (julianday(response_due_at) - julianday(reported_at)) * 1440 END)"
        " AS INTEGER), 0) AS promised"
        " FROM work_orders WHERE reported_at >= ? AND reported_at < ?"
        " GROUP BY priority ORDER BY late DESC, priority",
        (instants(store, start, end)[1], *instants(store, start, end)),
    )
    return ResponseReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            ResponseRow(
                priority=row.text("priority"),
                jobs=row.integer("jobs"),
                answered=row.integer("answered"),
                average_minutes=_average(row.integer("minutes"), row.integer("answered")),
                promised_minutes=row.integer("promised"),
                late=row.integer("late"),
            )
            for row in rows
        ],
    )


def _average(total_minutes: int, answered: int) -> int:
    """The mean answering time, or zero when nothing was answered yet."""
    if answered == 0:
        return 0
    return round(total_minutes / answered)


@dataclass(frozen=True)
class CustomerResponse:
    """One account's answering record: how fast, against the promise it carried."""

    customer_code: str
    jobs: int
    answered: int
    average_minutes: int
    promised_minutes: int
    late: int


def response_by_customer(
    store: Store, *, days: int = 30, until: date | None = None
) -> list[CustomerResponse]:
    """Gather the answering speed under the account that rang, latest answers last.

    The priority view says whether the promise level is realistic. The account
    view says who waits: an account answered after its promise twice as often as
    the rest is a phone number nobody is watching, and a penalty clause reads
    exactly that. A job never answered counts as late, as in the priority page.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT c.code AS customer_code, count(*) AS jobs,"
        " sum(CASE WHEN w.responded_at IS NOT NULL THEN 1 ELSE 0 END) AS answered,"
        " CAST(sum(CASE WHEN w.responded_at IS NOT NULL THEN"
        " (julianday(w.responded_at) - julianday(w.reported_at)) * 1440 ELSE 0 END)"
        " AS INTEGER) AS minutes,"
        " sum(CASE WHEN w.response_due_at IS NOT NULL AND w.response_due_at <"
        " coalesce(w.responded_at, ?) THEN 1 ELSE 0 END) AS late,"
        " coalesce(CAST(min(CASE WHEN w.response_due_at IS NOT NULL THEN"
        " (julianday(w.response_due_at) - julianday(w.reported_at)) * 1440 END)"
        " AS INTEGER), 0) AS promised"
        " FROM work_orders w JOIN customers c ON c.id = w.customer_id"
        " WHERE w.reported_at >= ? AND w.reported_at < ?"
        " GROUP BY c.code ORDER BY late DESC, c.code",
        (instants(store, start, end)[1], *instants(store, start, end)),
    )
    return [
        CustomerResponse(
            customer_code=row.text("customer_code"),
            jobs=row.integer("jobs"),
            answered=row.integer("answered"),
            average_minutes=_average(row.integer("minutes"), row.integer("answered")),
            promised_minutes=row.integer("promised"),
            late=row.integer("late"),
        )
        for row in rows
    ]
