"""What is sitting on the shelves, at cost and at what it would sell for.

Stock is money that has already been spent. This reads the move ledger per
location and values the balance both ways, so a warehouse full of parts nobody
is buying shows up as the tie-up it is rather than as an asset. The cost comes
off the moves, so the figure is what the stock actually cost rather than what
the catalogue would charge for it today.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store


@dataclass(frozen=True)
class StockValue:
    """One location's balance, valued at cost and at selling price."""

    location_id: str
    code: str
    name: str
    kind: str
    lines: int
    quantity: int
    cost_cents: int
    retail_cents: int

    @property
    def margin_cents(self) -> int:
        """What selling the whole balance would leave before overheads."""
        return self.retail_cents - self.cost_cents


@dataclass(frozen=True)
class KindValue:
    """One kind of place, and what the stock in it is worth."""

    kind: str
    places: int
    lines: int
    quantity: int
    cost_cents: int
    retail_cents: int


def value_by_kind(report: StockValuation) -> list[KindValue]:
    """Gather the stock value by the kind of place that holds it, dearest first.

    A warehouse and a van hold the same parts for different reasons: one is a
    stock, the other is a day's work already loaded. Reading them together hides
    how much money is sitting on wheels.
    """
    gathered: dict[str, KindValue] = {}
    for row in report.rows:
        seen = gathered.get(row.kind)
        gathered[row.kind] = KindValue(
            kind=row.kind,
            places=1 if seen is None else seen.places + 1,
            lines=row.lines + (0 if seen is None else seen.lines),
            quantity=row.quantity + (0 if seen is None else seen.quantity),
            cost_cents=row.cost_cents + (0 if seen is None else seen.cost_cents),
            retail_cents=row.retail_cents + (0 if seen is None else seen.retail_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.cost_cents, item.kind))


@dataclass(frozen=True)
class StockValuation:
    """Every location holding stock, with the team's total underneath."""

    rows: list[StockValue] = field(default_factory=list)

    @property
    def cost_cents(self) -> int:
        """Money tied up in stock across every location."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def retail_cents(self) -> int:
        """What that stock would bring in at list price."""
        return sum(row.retail_cents for row in self.rows)


def stock_valuation(store: Store) -> StockValuation:
    """Balance every location from the move ledger and value it."""
    rows = store.query_all(
        "SELECT l.id AS location_id, l.code AS code, l.name AS name, l.kind AS kind,"
        " count(*) AS lines, sum(m.quantity) AS quantity, sum(m.cost) AS cost,"
        " sum(m.quantity * p.sell_price_cents) AS retail"
        " FROM (SELECT part_id, location_id, sum(quantity) AS quantity,"
        " sum(quantity * unit_cost_cents) AS cost"
        " FROM stock_moves GROUP BY part_id, location_id HAVING sum(quantity) <> 0) m"
        " JOIN parts p ON p.id = m.part_id"
        " JOIN stock_locations l ON l.id = m.location_id"
        " GROUP BY l.id, l.code, l.name, l.kind"
        " ORDER BY sum(m.cost) DESC, l.code"
    )
    return StockValuation(
        rows=[
            StockValue(
                location_id=row.text("location_id"),
                code=row.text("code"),
                name=row.text("name"),
                kind=row.text("kind"),
                lines=row.integer("lines"),
                quantity=row.integer("quantity"),
                cost_cents=row.integer("cost"),
                retail_cents=row.integer("retail"),
            )
            for row in rows
        ]
    )


@dataclass(frozen=True)
class StockLine:
    """One part on one shelf, and what it is worth there."""

    sku: str
    name: str
    location_code: str
    location_kind: str
    quantity: int
    cost_cents: int
    retail_cents: int


@dataclass(frozen=True)
class StockLines:
    """Every part that is somewhere, the money in it and what it would sell for."""

    rows: list[StockLine] = field(default_factory=list)

    @property
    def cost_cents(self) -> int:
        """Money tied up in the lines listed."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def retail_cents(self) -> int:
        """What those lines would bring in at list price."""
        return sum(row.retail_cents for row in self.rows)

    @property
    def units(self) -> int:
        """How many pieces the lines hold between them."""
        return sum(row.quantity for row in self.rows)


def stock_lines(store: Store, *, location: str | None = None) -> StockLines:
    """Every part that is somewhere, one line per part and shelf.

    The location table answers "how much is in the warehouse"; this answers
    "where is that filter, and what did it cost me", which is the question
    somebody standing in the aisle asks.
    """
    statement = (
        "SELECT p.sku AS sku, p.name AS name, l.code AS location_code,"
        " l.kind AS location_kind, sum(m.quantity) AS quantity,"
        " sum(m.quantity * m.unit_cost_cents) AS cost,"
        " sum(m.quantity * p.sell_price_cents) AS retail"
        " FROM stock_moves m"
        " JOIN parts p ON p.id = m.part_id"
        " JOIN stock_locations l ON l.id = m.location_id"
        " GROUP BY p.id, p.sku, p.name, l.id, l.code, l.kind"
        " HAVING sum(m.quantity) <> 0"
    )
    parameters: tuple[object, ...] = ()
    if location is not None:
        statement += " AND l.code = ?"
        parameters = (location.upper(),)
    statement += " ORDER BY sum(m.quantity * m.unit_cost_cents) DESC, p.sku, l.code"
    return StockLines(
        rows=[
            StockLine(
                sku=row.text("sku"),
                name=row.text("name"),
                location_code=row.text("location_code"),
                location_kind=row.text("location_kind"),
                quantity=row.integer("quantity"),
                cost_cents=row.integer("cost"),
                retail_cents=row.integer("retail"),
            )
            for row in store.query_all(statement, parameters)
        ]
    )
