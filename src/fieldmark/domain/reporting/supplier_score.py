"""What each supplier costs, and whether they keep the days they promise.

The spend report answers where the money goes and the lead-time report answers
who is slow, and a buyer deciding between two suppliers needs both on one line:
the one that is cheap and late costs more in stock cover than the one that is
dearer and on time, and neither report says so on its own.

Nothing is counted twice here. The money comes from ``supplier_spend`` and the
days from ``lead_times``; the one new figure is the share of deliveries that
arrived inside the promised days, which neither of those reports carries.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.lead_times import lead_times
from fieldmark.domain.reporting.suppliers import supplier_spend
from fieldmark.domain.reporting.window import Window


@dataclass(frozen=True)
class SupplierScore:
    """One supplier: the money, the deliveries, and the days they took."""

    code: str
    name: str
    orders: int
    ordered_cents: int
    received_cents: int
    open_orders: int
    arrived: int
    promised_days: int
    average_days: int
    over_days: int
    on_time: int
    on_time_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the on-time share as a field, so the JSON carries what the table shows."""
        object.__setattr__(
            self,
            "on_time_bp",
            0 if self.arrived == 0 else round(10_000 * self.on_time / self.arrived),
        )

    @property
    def late(self) -> int:
        """Deliveries that arrived after the promised days."""
        return self.arrived - self.on_time


@dataclass(frozen=True)
class OnTimeBand:
    """One band of on-time delivery, the suppliers in it and the money behind them."""

    band: str
    suppliers: int
    orders: int
    ordered_cents: int
    worst_days: int


ON_TIME_BANDS = (
    ("under half", 0, 4999),
    ("half to three quarters", 5000, 7499),
    ("three quarters up", 7500, 8999),
    ("nine in ten and up", 9000, 10000),
)


def _on_time_band(on_time_bp: int) -> str:
    """Which band a supplier's on-time share falls in."""
    for name, low, high in ON_TIME_BANDS:
        if low <= on_time_bp <= high:
            return name
    return "nine in ten and up"


def supplier_scores_by_band(report: SupplierScoreReport) -> list[OnTimeBand]:
    """Gather the suppliers by how often they deliver inside their own promise.

    A name per row is a call to one supplier. The bands say how much of the
    buying is done on a promise that holds, which is what decides whether the
    lead times in the system are worth planning a van round against.
    """
    order = {name: index for index, (name, _, _) in enumerate(ON_TIME_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _on_time_band(row.on_time_bp)
        seen = gathered.setdefault(band, {"suppliers": 0, "orders": 0, "cents": 0, "worst": 0})
        seen["suppliers"] += 1
        seen["orders"] += row.orders
        seen["cents"] += row.ordered_cents
        seen["worst"] = max(seen["worst"], row.over_days)
    bands = [
        OnTimeBand(
            band=name,
            suppliers=counts["suppliers"],
            orders=counts["orders"],
            ordered_cents=counts["cents"],
            worst_days=counts["worst"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class SupplierScoreReport:
    """Every supplier with business in the window, the least reliable first."""

    since: str
    until: str
    rows: list[SupplierScore] = field(default_factory=list)

    @property
    def ordered_cents(self) -> int:
        """What was ordered from these suppliers."""
        return sum(row.ordered_cents for row in self.rows)

    @property
    def arrived(self) -> int:
        """Deliveries that arrived."""
        return sum(row.arrived for row in self.rows)

    @property
    def on_time(self) -> int:
        """Deliveries that arrived inside the promised days."""
        return sum(row.on_time for row in self.rows)

    @property
    def on_time_bp(self) -> int:
        """The share of deliveries that arrived on time, in basis points."""
        if self.arrived == 0:
            return 0
        return round(10_000 * self.on_time / self.arrived)


def supplier_scores(store: Store, *, window: Window) -> SupplierScoreReport:
    """Join the spend and the lead times per supplier, and add the on-time share.

    A supplier who was ordered from but never delivered still appears, with no
    deliveries and no average: a supplier who has taken the money and sent
    nothing is the one a buyer most needs to see, and dropping the row because
    there is no average to show would hide them.
    """
    spend = supplier_spend(store, window=window)
    days = {row.code: row for row in lead_times(store, window=window).rows}
    counts = {
        row.text("code"): (row.integer("arrived"), row.integer("on_time"))
        for row in store.query_all(
            "SELECT s.code AS code, count(*) AS arrived,"
            " sum(CASE WHEN julianday(substr(o.received_on, 1, 10))"
            " - julianday(o.ordered_on) <= s.lead_days THEN 1 ELSE 0 END) AS on_time"
            " FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id"
            " WHERE o.status = 'received' AND o.ordered_on IS NOT NULL"
            " AND o.received_on IS NOT NULL"
            " AND substr(o.received_on, 1, 10) BETWEEN ? AND ?"
            " GROUP BY s.id, s.code",
            (window.since, window.until),
        )
    }
    rows = []
    for supplier in spend.rows:
        timing = days.get(supplier.code)
        arrived, on_time = counts.get(supplier.code, (0, 0))
        rows.append(
            SupplierScore(
                code=supplier.code,
                name=supplier.name,
                orders=supplier.orders,
                ordered_cents=supplier.ordered_cents,
                received_cents=supplier.received_cents,
                open_orders=supplier.open_orders,
                arrived=arrived,
                promised_days=timing.promised_days if timing else 0,
                average_days=timing.average_days if timing else 0,
                over_days=timing.over_days if timing else 0,
                on_time=on_time,
            )
        )
    rows.sort(key=lambda row: (row.on_time_bp, -row.ordered_cents, row.code))
    return SupplierScoreReport(since=window.since, until=window.until, rows=rows)


@dataclass(frozen=True)
class MonthScore:
    """One month of buying: what was ordered, what arrived and how late it ran."""

    month: str
    orders: int
    ordered_cents: int
    arrived: int
    average_days: int
    on_time_bp: int


def supplier_scores_by_month(store: Store, *, window: Window) -> list[MonthScore]:
    """Gather the buying under the month it was ordered, newest month first.

    A supplier's score is a judgement about a supplier. The month view is the
    judgement about the book: a month where half the deliveries ran late is a
    promise that did not hold that month, and the supplier average over a year
    is the wrong place to see it. Cancelled orders count for nothing, as in the
    supplier page.
    """
    rows = store.query_all(
        "SELECT substr(coalesce(o.ordered_on, substr(o.created_at, 1, 10)), 1, 7) AS month,"
        " count(DISTINCT o.id) AS orders,"
        " coalesce(sum(l.quantity * l.unit_cost_cents), 0) AS ordered,"
        " count(DISTINCT CASE WHEN o.status = 'received' THEN o.id END) AS arrived,"
        " cast(round(avg(CASE WHEN o.received_on IS NOT NULL THEN"
        " julianday(substr(o.received_on, 1, 10)) - julianday(o.ordered_on) END)) AS INTEGER)"
        " AS average,"
        " sum(CASE WHEN o.status = 'received' AND o.received_on IS NOT NULL"
        " AND julianday(substr(o.received_on, 1, 10)) - julianday(o.ordered_on) <= s.lead_days"
        " THEN 1 ELSE 0 END) AS on_time,"
        " count(DISTINCT CASE WHEN o.status = 'received' AND o.received_on IS NOT NULL"
        " THEN o.id END) AS timed"
        " FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id"
        " LEFT JOIN purchase_order_lines l ON l.purchase_order_id = o.id"
        " WHERE o.status <> 'cancelled'"
        " AND coalesce(o.ordered_on, substr(o.created_at, 1, 10)) BETWEEN ? AND ?"
        " GROUP BY month ORDER BY month DESC",
        (window.since, window.until),
    )
    return [
        MonthScore(
            month=row.text("month"),
            orders=row.integer("orders"),
            ordered_cents=row.integer("ordered"),
            arrived=row.integer("arrived"),
            average_days=row.integer("average") or 0,
            on_time_bp=(
                0
                if row.integer("timed") == 0
                else round(10_000 * row.integer("on_time") / row.integer("timed"))
            ),
        )
        for row in rows
    ]
