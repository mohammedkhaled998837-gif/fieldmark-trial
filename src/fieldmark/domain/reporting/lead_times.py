"""How long a supplier takes, and how late it runs.

The spend page says where the money goes. This one says whether the orders come
back on time: the days a supplier takes from order to receipt, the orders that
ran past the day they were promised, and the lead time month by month, so a
supplier that is getting slower shows before it has cost a job.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.suppliers import OpenOrder, OpenOrders
from fieldmark.domain.reporting.window import Window


@dataclass(frozen=True)
class LeadTime:
    """How long one supplier actually took, against the lead time it promises."""

    code: str
    name: str
    promised_days: int
    orders: int
    average_days: int
    worst_days: int
    over_days: int


@dataclass(frozen=True)
class LeadTimeBand:
    """One band of slippage, the suppliers in it and the orders they carried."""

    band: str
    suppliers: int
    orders: int
    worst_days: int


LEAD_BANDS = (
    ("on time", -100_000, 0),
    ("up to a week late", 1, 7),
    ("one to two weeks", 8, 14),
    ("over two weeks", 15, 100_000),
)


def _lead_band(over_days: int) -> str:
    """Which band a supplier's slippage falls in."""
    for name, low, high in LEAD_BANDS:
        if low <= over_days <= high:
            return name
    return "over two weeks"


def lead_times_by_band(report: LeadTimeReport) -> list[LeadTimeBand]:
    """Gather the suppliers by how far past their promise they delivered, worst first.

    The list names who slipped. The bands say how much of the buying depends on
    a promise the supplier keeps, which is the number that decides whether the
    lead times in the system are worth planning against.
    """
    order = {name: index for index, (name, _, _) in enumerate(LEAD_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _lead_band(row.over_days)
        seen = gathered.setdefault(band, {"suppliers": 0, "orders": 0, "worst": 0})
        seen["suppliers"] += 1
        seen["orders"] += row.orders
        seen["worst"] = max(seen["worst"], row.over_days)
    bands = [
        LeadTimeBand(
            band=name,
            suppliers=counts["suppliers"],
            orders=counts["orders"],
            worst_days=counts["worst"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class LeadTimeReport:
    """Every supplier that delivered in the window, the worst slippage first."""

    since: str
    until: str
    rows: list[LeadTime] = field(default_factory=list)

    @property
    def orders(self) -> int:
        """Orders that arrived in the window."""
        return sum(row.orders for row in self.rows)

    @property
    def late(self) -> int:
        """Suppliers that on average take longer than they promise."""
        return sum(1 for row in self.rows if row.over_days > 0)


def lead_times(store: Store, *, window: Window) -> LeadTimeReport:
    """The days each supplier actually took, against the days it promises.

    Only orders that arrived count: an order still on the road is the other
    report's business. The average is rounded to whole days, because a buyer
    chases a supplier in days and not in fractions of one. The arrival is stored
    as an instant, so the comparison takes its day: a delivery that arrived today
    is today's, whatever hour it was booked in.
    """
    rows = store.query_all(
        "SELECT s.code AS code, s.name AS name, s.lead_days AS promised,"
        " count(*) AS orders,"
        " cast(round(avg(julianday(substr(o.received_on, 1, 10))"
        " - julianday(o.ordered_on))) AS INTEGER) AS average,"
        " cast(round(max(julianday(substr(o.received_on, 1, 10))"
        " - julianday(o.ordered_on))) AS INTEGER) AS worst"
        " FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id"
        " WHERE o.status = 'received' AND o.ordered_on IS NOT NULL"
        " AND o.received_on IS NOT NULL"
        " AND substr(o.received_on, 1, 10) BETWEEN ? AND ?"
        " GROUP BY s.id, s.code, s.name, s.lead_days"
        " ORDER BY s.code",
        (window.since, window.until),
    )
    found = [
        LeadTime(
            code=row.text("code"),
            name=row.text("name"),
            promised_days=row.integer("promised"),
            orders=row.integer("orders"),
            average_days=row.integer("average"),
            worst_days=row.integer("worst"),
            over_days=row.integer("average") - row.integer("promised"),
        )
        for row in rows
    ]
    found.sort(key=lambda row: (-row.over_days, row.code))
    return LeadTimeReport(since=window.since, until=window.until, rows=found)


#: Where a band of lateness ends, in days past the promised arrival.
LATE_BANDS: tuple[tuple[int, str], ...] = (
    (-100_000, "not due yet"),
    (0, "due today"),
    (7, "up to a week late"),
    (14, "one to two weeks"),
    (100_000, "over two weeks"),
)


def late_band(days_late: int) -> str:
    """The band an order's lateness falls in."""
    for edge, label in LATE_BANDS:
        if days_late <= edge:
            return label
    return LATE_BANDS[-1][1]


@dataclass(frozen=True)
class LateOrderBand:
    """One band of lateness, the orders in it and what is waiting on them."""

    band: str
    orders: int
    value_cents: int
    suppliers: int


def orders_by_band(listing: OpenOrders) -> list[LateOrderBand]:
    """Gather what is on order by how late it is, the latest first.

    By supplier it is who to ring; by lateness it is whether the buying is
    broken or the month was unlucky. One order a fortnight late is a supplier
    having a bad week; a dozen in the same band is a lead time the book has
    stopped believing. Every open order lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(LATE_BANDS)}
    gathered: dict[str, list[OpenOrder]] = {}
    for row in listing.rows:
        gathered.setdefault(late_band(row.days_late), []).append(row)
    bands = [
        LateOrderBand(
            band=band,
            orders=len(rows),
            value_cents=sum(row.value_cents for row in rows),
            suppliers=len({row.supplier_code for row in rows}),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 99), item.band))


@dataclass(frozen=True)
class MonthLead:
    """One month of deliveries: how long they took against the days promised."""

    month: str
    orders: int
    promised_days: int
    average_days: int
    worst_days: int
    on_time_bp: int


def lead_times_by_month(store: Store, *, window: Window) -> list[MonthLead]:
    """Gather the deliveries under the month they arrived, newest month first.

    A supplier's average is the buyer's question about a supplier. The month
    view is the question about the book: a month where every delivery ran long
    is a month the promises were never going to hold, and the same average over
    a year hides it. Only orders that arrived count, as in the supplier page.
    """
    rows = store.query_all(
        "SELECT substr(o.received_on, 1, 7) AS month, count(*) AS orders,"
        " cast(round(avg(s.lead_days)) AS INTEGER) AS promised,"
        " cast(round(avg(julianday(substr(o.received_on, 1, 10))"
        " - julianday(o.ordered_on))) AS INTEGER) AS average,"
        " cast(round(max(julianday(substr(o.received_on, 1, 10))"
        " - julianday(o.ordered_on))) AS INTEGER) AS worst,"
        " sum(CASE WHEN julianday(substr(o.received_on, 1, 10))"
        " - julianday(o.ordered_on) <= s.lead_days THEN 1 ELSE 0 END) AS on_time"
        " FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id"
        " WHERE o.status = 'received' AND o.ordered_on IS NOT NULL"
        " AND o.received_on IS NOT NULL"
        " AND substr(o.received_on, 1, 10) BETWEEN ? AND ?"
        " GROUP BY month ORDER BY month DESC",
        (window.since, window.until),
    )
    return [
        MonthLead(
            month=row.text("month"),
            orders=row.integer("orders"),
            promised_days=row.integer("promised"),
            average_days=row.integer("average"),
            worst_days=row.integer("worst"),
            on_time_bp=(
                0
                if row.integer("orders") == 0
                else round(10_000 * row.integer("on_time") / row.integer("orders"))
            ),
        )
        for row in rows
    ]
