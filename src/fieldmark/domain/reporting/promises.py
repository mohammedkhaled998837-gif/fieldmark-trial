"""Whether the resolution promises on the book were kept, priority by priority.

Every job carries two promises; this reads the second one. A job is kept when it
was finished before the minute it was promised for, missed when it was finished
late, and still at risk while it is open past that minute. Reading them together
is the point: a priority with a hundred kept promises and one missed is a
different story from one with three kept and three missed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds, instants


@dataclass(frozen=True)
class PromiseRow:
    """One priority's record against its resolution promise."""

    priority: str
    promised: int
    kept: int
    missed: int
    at_risk: int

    @property
    def kept_bp(self) -> int:
        """Share of finished promises that were kept, in basis points."""
        decided = self.kept + self.missed
        if decided == 0:
            return 0
        return round(10000 * self.kept / decided)


@dataclass(frozen=True)
class KeptBand:
    """One band of promises kept, the priorities in it and the work behind them."""

    band: str
    priorities: int
    promised: int
    kept: int
    missed: int


KEPT_BANDS = (
    ("under three quarters", 0, 7499),
    ("three quarters to nine in ten", 7500, 8999),
    ("nine in ten and up", 9000, 9999),
    ("every one kept", 10000, 10000),
)


def _kept_band(kept_bp: int) -> str:
    """Which band a share of promises kept falls in."""
    for name, low, high in KEPT_BANDS:
        if low <= kept_bp <= high:
            return name
    return "every one kept"


def promises_by_band(report: PromiseReport) -> list[KeptBand]:
    """Gather the priorities by how many of their promises were kept, worst first.

    A priority per row says where the promise stands. The bands say how much of
    the promise book is being kept at all, which is the number that decides
    whether the resolution times in the contracts are still honest.
    """
    order = {name: index for index, (name, _, _) in enumerate(KEPT_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        share = 0 if row.promised == 0 else round(10_000 * row.kept / row.promised)
        band = _kept_band(share)
        seen = gathered.setdefault(band, {"priorities": 0, "promised": 0, "kept": 0, "missed": 0})
        seen["priorities"] += 1
        seen["promised"] += row.promised
        seen["kept"] += row.kept
        seen["missed"] += row.missed
    bands = [
        KeptBand(
            band=name,
            priorities=counts["priorities"],
            promised=counts["promised"],
            kept=counts["kept"],
            missed=counts["missed"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class PromiseReport:
    """Every priority that carried a resolution promise in the window."""

    since: str
    until: str
    rows: list[PromiseRow] = field(default_factory=list)

    @property
    def promised(self) -> int:
        """Jobs that carried a resolution promise."""
        return sum(row.promised for row in self.rows)

    @property
    def missed(self) -> int:
        """Promises that ran out before the job was finished."""
        return sum(row.missed for row in self.rows)

    @property
    def at_risk(self) -> int:
        """Open jobs already past the minute they were promised for."""
        return sum(row.at_risk for row in self.rows)

    @property
    def kept_bp(self) -> int:
        """Share of decided promises kept across the whole book."""
        kept = sum(row.kept for row in self.rows)
        decided = kept + self.missed
        return 0 if decided == 0 else round(10000 * kept / decided)


def promise_report(store: Store, *, days: int = 30, until: date | None = None) -> PromiseReport:
    """Resolution promises per priority inside the window."""
    start, end = bounds(store, days=days, until=until)
    moment = instants(store, start, end)[1]
    rows = store.query_all(
        "SELECT priority, count(*) AS promised,"
        " sum(CASE WHEN completed_at IS NOT NULL AND completed_at <= resolution_due_at"
        " THEN 1 ELSE 0 END) AS kept,"
        " sum(CASE WHEN completed_at IS NOT NULL AND completed_at > resolution_due_at"
        " THEN 1 ELSE 0 END) AS missed,"
        " sum(CASE WHEN completed_at IS NULL AND status NOT IN ('cancelled')"
        " AND resolution_due_at < ? THEN 1 ELSE 0 END) AS at_risk"
        " FROM work_orders WHERE resolution_due_at IS NOT NULL"
        " AND reported_at >= ? AND reported_at < ?"
        " GROUP BY priority",
        (moment, *instants(store, start, end)),
    )
    report = PromiseReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            PromiseRow(
                priority=row.text("priority"),
                promised=row.integer("promised"),
                kept=row.integer("kept"),
                missed=row.integer("missed"),
                at_risk=row.integer("at_risk"),
            )
            for row in rows
        ],
    )
    report.rows.sort(key=lambda row: (row.kept_bp, -row.missed, row.priority))
    return report


@dataclass(frozen=True)
class CustomerPromise:
    """One account's promises: how many it was given, kept, missed and still holds."""

    customer_code: str
    promised: int
    kept: int
    missed: int
    at_risk: int
    kept_bp: int


def promises_by_customer(
    store: Store, *, days: int = 30, until: date | None = None
) -> list[CustomerPromise]:
    """Gather the promises under the account they were made to, worst record first.

    The priority view says whether the promise levels are realistic. The account
    view says who is being let down: an account whose work is missed twice as
    often as the rest of the book is a conversation, a discount or a contract
    that was sold on a response time nobody can staff. A promise still waiting
    counts as neither kept nor missed, as in the priority page.
    """
    start, end = bounds(store, days=days, until=until)
    moment = instants(store, start, end)[1]
    rows = store.query_all(
        "SELECT c.code AS customer_code, count(*) AS promised,"
        " sum(CASE WHEN w.completed_at IS NOT NULL AND w.completed_at <= w.resolution_due_at"
        " THEN 1 ELSE 0 END) AS kept,"
        " sum(CASE WHEN w.completed_at IS NOT NULL AND w.completed_at > w.resolution_due_at"
        " THEN 1 ELSE 0 END) AS missed,"
        " sum(CASE WHEN w.completed_at IS NULL AND w.status NOT IN ('cancelled')"
        " AND w.resolution_due_at < ? THEN 1 ELSE 0 END) AS at_risk"
        " FROM work_orders w JOIN customers c ON c.id = w.customer_id"
        " WHERE w.resolution_due_at IS NOT NULL"
        " AND w.reported_at >= ? AND w.reported_at < ?"
        " GROUP BY c.code",
        (moment, *instants(store, start, end)),
    )
    found = [
        CustomerPromise(
            customer_code=row.text("customer_code"),
            promised=row.integer("promised"),
            kept=row.integer("kept"),
            missed=row.integer("missed"),
            at_risk=row.integer("at_risk"),
            kept_bp=(
                0
                if row.integer("promised") == 0
                else round(10_000 * row.integer("kept") / row.integer("promised"))
            ),
        )
        for row in rows
    ]
    found.sort(key=lambda row: (row.kept_bp, -row.missed, row.customer_code))
    return found
