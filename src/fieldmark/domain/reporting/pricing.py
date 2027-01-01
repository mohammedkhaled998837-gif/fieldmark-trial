"""Parts sold below what they cost, or with almost nothing on them.

The catalogue price is a decision somebody made once, and the cost it was made
against moves: a supplier raises a price, the receipt says so, and the selling
price stays where it was. This reads the two figures side by side and names the
parts where the gap has closed or gone the wrong way.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store


@dataclass(frozen=True)
class PriceRow:
    """One part's cost, its selling price and the margin between them."""

    sku: str
    name: str
    cost_cents: int
    price_cents: int
    margin_cents: int
    margin_bp: int
    on_hand: int


@dataclass(frozen=True)
class ShelfBand:
    """One band of margin on the price list, the parts in it and what they hold."""

    band: str
    parts: int
    on_hand: int
    cost_cents: int
    price_cents: int


SHELF_BANDS = (
    ("below cost", -100_000, -1),
    ("under a tenth", 0, 999),
    ("a tenth to a quarter", 1000, 2499),
    ("a quarter and up", 2500, 100_000),
)


def _shelf_band(margin_bp: int) -> str:
    """Which band a part's margin falls in."""
    for name, low, high in SHELF_BANDS:
        if low <= margin_bp <= high:
            return name
    return "a quarter and up"


def price_list_by_band(report: PriceListReport) -> list[ShelfBand]:
    """Gather the price list by the margin each part carries, the thinnest first.

    A part per row is a line to reprice. The bands say how much of the shelf is
    sold at a margin that would not cover a second visit, which is the number a
    price review starts from.
    """
    order = {name: index for index, (name, _, _) in enumerate(SHELF_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _shelf_band(row.margin_bp)
        seen = gathered.setdefault(band, {"parts": 0, "on_hand": 0, "cost": 0, "price": 0})
        seen["parts"] += 1
        seen["on_hand"] += row.on_hand
        seen["cost"] += row.cost_cents
        seen["price"] += row.price_cents
    bands = [
        ShelfBand(
            band=name,
            parts=counts["parts"],
            on_hand=counts["on_hand"],
            cost_cents=counts["cost"],
            price_cents=counts["price"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class PriceListReport:
    """Every active part, the thinnest margin first."""

    rows: list[PriceRow] = field(default_factory=list)

    @property
    def below_cost(self) -> int:
        """Parts whose selling price does not cover what they cost."""
        return sum(1 for row in self.rows if row.margin_cents < 0)

    @property
    def thin(self) -> int:
        """Parts with less than a tenth on them."""
        return sum(1 for row in self.rows if 0 <= row.margin_bp < 1_000)


def price_list(store: Store) -> PriceListReport:
    """Every active part with its cost, its price and the margin between them.

    The cost is the catalogue cost the book carries, which is what the last
    receipt wrote there; a part whose cost moved and whose price did not is
    exactly the row this report exists for.
    """
    rows = store.query_all(
        "SELECT p.sku AS sku, p.name AS name, p.unit_cost_cents AS cost,"
        " p.sell_price_cents AS price,"
        " coalesce((SELECT sum(m.quantity) FROM stock_ledger m WHERE m.part_id = p.id), 0)"
        " AS on_hand"
        " FROM parts p WHERE p.active = 1 ORDER BY p.sku"
    )
    found = []
    for row in rows:
        cost = row.integer("cost")
        price = row.integer("price")
        margin = price - cost
        found.append(
            PriceRow(
                sku=row.text("sku"),
                name=row.text("name"),
                cost_cents=cost,
                price_cents=price,
                margin_cents=margin,
                margin_bp=0 if price == 0 else round(margin * 10_000 / price),
                on_hand=row.integer("on_hand"),
            )
        )
    found.sort(key=lambda row: (row.margin_bp, row.sku))
    return PriceListReport(rows=found)


@dataclass(frozen=True)
class SupplierMargin:
    """One supplier's parts on the price list, and the margin they carry."""

    supplier_code: str
    parts: int
    below_cost: int
    cost_cents: int
    price_cents: int
    margin_bp: int


def price_list_by_supplier(store: Store, report: PriceListReport) -> list[SupplierMargin]:
    """Gather the price list under the supplier the part came from, thinnest first.

    A part at a time is a price to fix. A supplier at a time is a buying
    decision: a shelf where everything from one place sells at a twentieth is a
    supplier to negotiate with or to leave, and the per-part list makes the reader
    work that out one line at a time. Parts with nobody recorded against them are
    gathered as ``unassigned`` rather than dropped.
    """
    names = {
        row.text("id"): row.text("code")
        for row in store.query_all("SELECT id, code FROM suppliers", ())
    }
    owners = {
        row.text("sku"): row.optional_text("supplier_id")
        for row in store.query_all("SELECT sku, supplier_id FROM parts", ())
    }
    gathered: dict[str, list[PriceRow]] = {}
    for row in report.rows:
        supplier_id = owners.get(row.sku)
        code = names.get(supplier_id, "unassigned") if supplier_id else "unassigned"
        gathered.setdefault(code, []).append(row)
    lines = []
    for code, rows in gathered.items():
        cost = sum(row.cost_cents for row in rows)
        price = sum(row.price_cents for row in rows)
        lines.append(
            SupplierMargin(
                supplier_code=code,
                parts=len(rows),
                below_cost=sum(1 for row in rows if row.margin_cents < 0),
                cost_cents=cost,
                price_cents=price,
                margin_bp=0 if price == 0 else round(10_000 * (price - cost) / price),
            )
        )
    lines.sort(key=lambda row: (row.margin_bp, row.supplier_code))
    return lines
