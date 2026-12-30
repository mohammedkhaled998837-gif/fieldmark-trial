"""What the business buys, and from whom.

Purchasing is the other half of the money: every part on a shelf was bought from
somebody, and the question a manager asks is which suppliers the money goes to,
what is still on order, and whether anything has been ordered and never arrived.
The figures come off the orders and their lines, so a cancelled order counts for
nothing and a received one counts at what it cost.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, narrow


@dataclass(frozen=True)
class SupplierSpend:
    """One supplier's business in the window, and what is still open with them.

    The outstanding figure is a field rather than a property, so a JSON reader
    sees it: a property is not in the record a command prints.
    """

    code: str
    name: str
    orders: int
    parts: int
    ordered_cents: int
    received_cents: int
    outstanding_cents: int
    open_orders: int


@dataclass(frozen=True)
class SupplierReport:
    """Every supplier that saw business in the window, the biggest first."""

    since: str
    until: str
    rows: list[SupplierSpend] = field(default_factory=list)

    @property
    def ordered_cents(self) -> int:
        """What was ordered in the window."""
        return sum(row.ordered_cents for row in self.rows)

    @property
    def received_cents(self) -> int:
        """What arrived and was booked onto a shelf."""
        return sum(row.received_cents for row in self.rows)

    @property
    def open_orders(self) -> int:
        """Orders still waiting for parts, whatever their date."""
        return sum(row.open_orders for row in self.rows)


def supplier_spend(store: Store, *, window: Window | None = None) -> SupplierReport:
    """What each supplier was asked for, what arrived, and what is still open."""
    statement = (
        "SELECT s.code AS code, s.name AS name,"
        " count(DISTINCT o.id) AS orders, count(DISTINCT l.part_id) AS parts,"
        " coalesce(sum(l.quantity * l.unit_cost_cents), 0) AS ordered,"
        " coalesce(sum(CASE WHEN o.status = 'received'"
        " THEN l.quantity * l.unit_cost_cents ELSE 0 END), 0) AS received"
        " FROM purchase_orders o"
        " JOIN suppliers s ON s.id = o.supplier_id"
        " LEFT JOIN purchase_order_lines l ON l.purchase_order_id = o.id"
        " WHERE o.status <> 'cancelled'"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="coalesce(o.ordered_on, substr(o.created_at, 1, 10))",
    )
    statement += " GROUP BY s.id, s.code, s.name ORDER BY ordered DESC, s.code"
    open_rows = store.query_all(
        "SELECT s.code AS code, count(*) AS open_orders FROM purchase_orders o"
        " JOIN suppliers s ON s.id = o.supplier_id"
        " WHERE o.status IN ('draft', 'ordered') GROUP BY s.id, s.code"
    )
    open_by_code = {row.text("code"): row.integer("open_orders") for row in open_rows}
    rows = [
        SupplierSpend(
            code=row.text("code"),
            name=row.text("name"),
            orders=row.integer("orders"),
            parts=row.integer("parts"),
            ordered_cents=row.integer("ordered"),
            received_cents=row.integer("received"),
            outstanding_cents=max(0, row.integer("ordered") - row.integer("received")),
            open_orders=open_by_code.get(row.text("code"), 0),
        )
        for row in store.query_all(statement, parameters)
    ]
    return SupplierReport(
        since="" if window is None else window.since,
        until="" if window is None else window.until,
        rows=rows,
    )


@dataclass(frozen=True)
class SpendBand:
    """One band of what is still owed a supplier, and the suppliers in it."""

    band: str
    suppliers: int
    ordered_cents: int
    outstanding_cents: int


SPEND_BANDS = (
    ("nothing outstanding", 0, 0),
    ("under a quarter", 1, 2499),
    ("a quarter to a half", 2500, 4999),
    ("half and over", 5000, 10_000),
)


def _spend_band(outstanding_share_bp: int) -> str:
    """Which band a supplier's outstanding share falls in."""
    for name, low, high in SPEND_BANDS:
        if low <= outstanding_share_bp <= high:
            return name
    return "half and over"


def spend_by_band(report: SupplierReport) -> list[SpendBand]:
    """Gather the suppliers by how much of the window's buying is still owed to them.

    A supplier per row says who to pay. The bands say how much of the month's
    buying has not been delivered against, which is the money a buyer is
    carrying on a promise rather than on a shelf.
    """
    order = {name: index for index, (name, _, _) in enumerate(SPEND_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        share = (
            0
            if row.ordered_cents == 0
            else round(10_000 * row.outstanding_cents / row.ordered_cents)
        )
        band = _spend_band(share)
        seen = gathered.setdefault(band, {"suppliers": 0, "ordered": 0, "outstanding": 0})
        seen["suppliers"] += 1
        seen["ordered"] += row.ordered_cents
        seen["outstanding"] += row.outstanding_cents
    bands = [
        SpendBand(
            band=name,
            suppliers=counts["suppliers"],
            ordered_cents=counts["ordered"],
            outstanding_cents=counts["outstanding"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class OpenOrder:
    """One order that has not arrived, and how late the supplier is with it."""

    number: str
    supplier_code: str
    supplier_name: str
    status: str
    ordered_on: str | None
    expected_on: str | None
    days_late: int
    value_cents: int


@dataclass(frozen=True)
class SupplierOrders:
    """One supplier, what is still on order with them and how late they are."""

    supplier_code: str
    supplier_name: str
    orders: int
    late: int
    worst_days_late: int
    value_cents: int


def orders_by_supplier(listing: OpenOrders) -> list[SupplierOrders]:
    """Gather what is on order under the supplier who owes it, the latest first.

    The list is a chasing sheet, one order at a time. By supplier it is a
    conversation: one supplier with four late orders is a call, and the money
    waiting on them is the weight to put behind it.
    """
    gathered: dict[str, SupplierOrders] = {}
    for row in listing.rows:
        seen = gathered.get(row.supplier_code)
        gathered[row.supplier_code] = SupplierOrders(
            supplier_code=row.supplier_code,
            supplier_name=row.supplier_name,
            orders=1 if seen is None else seen.orders + 1,
            late=(1 if row.days_late > 0 else 0) + (0 if seen is None else seen.late),
            worst_days_late=max(row.days_late, 0 if seen is None else seen.worst_days_late),
            value_cents=row.value_cents + (0 if seen is None else seen.value_cents),
        )
    return sorted(
        gathered.values(),
        key=lambda item: (-item.worst_days_late, -item.value_cents, item.supplier_code),
    )


@dataclass(frozen=True)
class OpenOrders:
    """Everything still on order, the latest first."""

    as_of: str
    rows: list[OpenOrder] = field(default_factory=list)

    @property
    def value_cents(self) -> int:
        """What the open orders are worth at cost."""
        return sum(row.value_cents for row in self.rows)

    @property
    def late(self) -> int:
        """Orders past the lead time the supplier promised."""
        return sum(1 for row in self.rows if row.days_late > 0)


def open_orders(store: Store, *, as_of: date | None = None) -> OpenOrders:
    """Orders that have not arrived, with the day they were due and how late.

    The expected day is the day the order went out plus the lead time the
    supplier promises, which is the only promise the book records. A draft has
    no day, so it is listed with nothing expected rather than as late.
    """
    today = as_of or local_day(store.clock.now(), store.zone)
    rows = store.query_all(
        "SELECT o.number AS number, o.status AS status, o.ordered_on AS ordered_on,"
        " s.code AS supplier_code, s.name AS supplier_name, s.lead_days AS lead_days,"
        " coalesce((SELECT sum(l.quantity * l.unit_cost_cents)"
        " FROM purchase_order_lines l WHERE l.purchase_order_id = o.id), 0) AS value"
        " FROM purchase_orders o JOIN suppliers s ON s.id = o.supplier_id"
        " WHERE o.status IN ('draft', 'ordered')"
        " ORDER BY o.ordered_on, o.number"
    )
    found = []
    for row in rows:
        ordered_on = row.optional_text("ordered_on")
        expected = None
        days_late = 0
        if ordered_on is not None:
            expected = (
                date.fromisoformat(ordered_on) + timedelta(days=row.integer("lead_days"))
            ).isoformat()
            days_late = max(0, (today - date.fromisoformat(expected)).days)
        found.append(
            OpenOrder(
                number=row.text("number"),
                supplier_code=row.text("supplier_code"),
                supplier_name=row.text("supplier_name"),
                status=row.text("status"),
                ordered_on=ordered_on,
                expected_on=expected,
                days_late=days_late,
                value_cents=row.integer("value"),
            )
        )
    found.sort(key=lambda row: (-row.days_late, row.number))
    return OpenOrders(as_of=today.isoformat(), rows=found)
