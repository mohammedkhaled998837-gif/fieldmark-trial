"""What to buy next, and how much of it.

A reorder point on its own says a part is low. It does not say how low is worth
buying, and it knows nothing about the part the work is taking out ten a week
that has not reached its point yet but will be gone before a supplier can
deliver. This reads the move ledger for the rate the work actually consumes each
part, and the supplier for the days that part takes to arrive, and turns the two
into one buying list: the quantity that covers the lead time plus a target, the
money it will cost, and the parts that need buying but have nobody to buy from.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants

DEFAULT_TARGET_DAYS = 30


@dataclass(frozen=True)
class ReorderLine:
    """One part the buyer should order, with the quantity the book can justify."""

    sku: str
    name: str
    supplier_code: str
    lead_days: int
    on_hand: int
    reorder_point: int
    consumed: int
    cover_days: int | None
    suggested: int
    unit_cost_cents: int
    value_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the order value as a field, so the JSON carries what the table shows."""
        object.__setattr__(self, "value_cents", self.suggested * self.unit_cost_cents)

    @property
    def below_point(self) -> bool:
        """Whether the part is under its reorder point, rather than merely running out."""
        return self.on_hand <= self.reorder_point


@dataclass(frozen=True)
class ReorderReport:
    """The buying list, the money it comes to, and the parts nobody supplies."""

    since: str
    until: str
    days: int
    target_days: int
    rows: list[ReorderLine] = field(default_factory=list)
    unsupplied: list[str] = field(default_factory=list)

    @property
    def value_cents(self) -> int:
        """What the whole list costs, at the cost the catalogue holds."""
        return sum(row.value_cents for row in self.rows)

    @property
    def below_point(self) -> int:
        """Lines that are under their reorder point rather than short on cover."""
        return sum(1 for row in self.rows if row.below_point)

    def by_supplier(self) -> list[SupplierOrder]:
        """The same list gathered per supplier, so one order can be raised for each."""
        gathered: dict[str, list[ReorderLine]] = {}
        for row in self.rows:
            gathered.setdefault(row.supplier_code, []).append(row)
        orders = [
            SupplierOrder(
                supplier_code=code,
                lines=len(lines),
                lead_days=max(line.lead_days for line in lines),
                value_cents=sum(line.value_cents for line in lines),
                skus=[line.sku for line in lines],
            )
            for code, lines in gathered.items()
        ]
        orders.sort(key=lambda order: (-order.value_cents, order.supplier_code))
        return orders


@dataclass(frozen=True)
class SupplierOrder:
    """One supplier's share of the buying list."""

    supplier_code: str
    lines: int
    lead_days: int
    value_cents: int
    skus: list[str] = field(default_factory=list)


def reorder_list(
    store: Store, *, window: Window, target_days: int = DEFAULT_TARGET_DAYS
) -> ReorderReport:
    """Every active part the work will run out of, and the quantity worth ordering.

    The quantity covers the supplier's lead time plus the target, less what is
    already on the shelf, and never less than the gap to the reorder point: a
    buyer who ordered only the gap would be back at the point on the day the
    delivery landed. A part that did not move in the window is judged on its
    reorder point alone, because there is no rate to project.
    """
    if target_days < 0:
        raise ValueError("the target has to be zero days or more")
    statement = (
        "SELECT p.sku AS sku, p.name AS name, p.unit_cost_cents AS cost,"
        " p.reorder_point AS point, coalesce(s.code, '') AS supplier,"
        " coalesce(s.lead_days, 0) AS lead_days,"
        " coalesce(sum(CASE WHEN m.kind IN ('issue','return')"
        " AND m.recorded_at >= ? AND m.recorded_at < ?"
        " THEN -m.quantity ELSE 0 END), 0) AS consumed,"
        " coalesce(sum(m.quantity), 0) AS on_hand"
        " FROM parts p LEFT JOIN suppliers s ON s.id = p.supplier_id"
        " LEFT JOIN stock_ledger m ON m.part_id = p.id"
        " WHERE p.active = 1"
        " GROUP BY p.id, p.sku, p.name, p.unit_cost_cents, p.reorder_point, s.code, s.lead_days"
        " ORDER BY p.sku"
    )
    parameters: tuple[str, ...] = instants(store, window.start, window.end)
    days = (window.end - window.start).days + 1
    rows: list[ReorderLine] = []
    unsupplied: list[str] = []
    for row in store.query_all(statement, parameters):
        on_hand = row.integer("on_hand")
        point = row.integer("point")
        consumed = row.integer("consumed")
        lead_days = row.integer("lead_days")
        supplier = row.text("supplier")
        per_day = consumed / days if days > 0 else 0.0
        cover = int(on_hand / per_day) if per_day > 0 else None
        low = on_hand <= point
        short = cover is not None and cover < lead_days
        if not low and not short:
            continue
        if per_day > 0:
            wanted = int(per_day * (lead_days + target_days) + 0.999) - on_hand
        else:
            wanted = point - on_hand
        suggested = max(wanted, point - on_hand, 1)
        if not supplier:
            unsupplied.append(row.text("sku"))
            continue
        rows.append(
            ReorderLine(
                sku=row.text("sku"),
                name=row.text("name"),
                supplier_code=supplier,
                lead_days=lead_days,
                on_hand=on_hand,
                reorder_point=point,
                consumed=consumed,
                cover_days=cover,
                suggested=suggested,
                unit_cost_cents=row.integer("cost"),
            )
        )
    rows.sort(key=lambda line: (-line.value_cents, line.sku))
    return ReorderReport(
        since=window.since,
        until=window.until,
        days=days,
        target_days=target_days,
        rows=rows,
        unsupplied=sorted(unsupplied),
    )


#: Where a band of cover left ends, in days before the shelf runs dry.
COVER_BANDS: tuple[tuple[int, str], ...] = (
    (-1, "already dry"),
    (7, "under a week"),
    (14, "a fortnight"),
    (30, "a month"),
    (100_000, "over a month"),
)


def cover_band(cover_days: int | None) -> str:
    """The band a part's cover falls in; a part that never moved has none."""
    if cover_days is None:
        return "no use in the window"
    for edge, label in COVER_BANDS:
        if cover_days <= edge:
            return label
    return COVER_BANDS[-1][1]


@dataclass(frozen=True)
class CoverBandOrders:
    """One band of cover left, the parts in it and what buying them comes to."""

    band: str
    parts: int
    suggested: int
    value_cents: int


def reorder_by_band(report: ReorderReport) -> list[CoverBandOrders]:
    """Gather the buying list by how long the shelf lasts, driest first.

    The list is what the buyer works through, one part at a time. The bands
    answer the question above it: whether the money about to be spent is a week
    of emergencies or a month of ordinary replenishment, which is what a buyer
    takes to whoever signs the order. Every line on the list lands in exactly one
    band, so the bands add up to the money the report asks for.
    """
    order = {label: rank for rank, (_, label) in enumerate(COVER_BANDS)}
    order["no use in the window"] = len(COVER_BANDS)
    gathered: dict[str, list[ReorderLine]] = {}
    for row in report.rows:
        gathered.setdefault(cover_band(row.cover_days), []).append(row)
    bands = [
        CoverBandOrders(
            band=band,
            parts=len(rows),
            suggested=sum(row.suggested for row in rows),
            value_cents=sum(row.value_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 99), item.band))
