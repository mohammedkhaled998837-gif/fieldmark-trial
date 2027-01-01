"""Reading the catalogue, the shelves and the reservations back.

Kept beside the code that writes them so the writing module stays about
decisions: what may move, what may be reserved, and what a count changes. These
methods only read, and they are mixed into the repository rather than repeated.
"""

from __future__ import annotations

from dataclasses import replace

from fieldmark.clock import format_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.inventory_types import ENTITY, Part, Reservation, StockLocation
from fieldmark.domain.terms import price_on
from fieldmark.domain.validation import normalise_code
from fieldmark.errors import NotFoundError
from fieldmark.money import format_money


class InventoryReads:
    """The read half of the stock repository."""

    _store: Store

    def _as_reservation(self, row: Row) -> Reservation:
        """One reservation, read from the row that holds it."""
        return Reservation(
            id=row.text("id"),
            work_order_id=row.text("work_order_id"),
            part_id=row.text("part_id"),
            location_id=row.text("location_id"),
            quantity=row.integer("quantity")
            if row.optional_text("fitted") is None
            else row.integer("fitted"),
            status=row.text("status"),
        )

    def valuation_cents(self) -> int:
        """What the whole stock is worth at what it cost when it was bought.

        The cost is the one on the move, not the part's price today: stock
        bought last year is worth what it cost then, whatever the supplier
        charges now.
        """
        return self._store.count(
            "SELECT coalesce(sum(quantity * unit_cost_cents), 0) FROM stock_moves"
        )

    def set_supplier(self, part_id: str, *, supplier_id: str | None) -> Part:
        """Record who this part is usually bought from."""
        self.get(part_id)
        with self._store.mutate(
            "part.supplier_changed", ENTITY, part_id, {"supplier_id": supplier_id}
        ):
            self._store.execute(
                "UPDATE parts SET supplier_id = ?, updated_at = ? WHERE id = ?",
                (supplier_id, format_instant(self._store.clock.now()), part_id),
            )
        return self.get(part_id)

    def below_reorder_point(self) -> list[tuple[Part, int]]:
        """Parts whose total stock has fallen to their reorder point."""
        rows = self._store.query_all(
            "SELECT p.*, coalesce(sum(m.quantity), 0) AS on_hand FROM parts p"
            " LEFT JOIN stock_moves m ON m.part_id = p.id WHERE p.active = 1"
            " GROUP BY p.id HAVING on_hand <= p.reorder_point ORDER BY p.sku"
        )
        return [(Part.from_row(row), row.integer("on_hand")) for row in rows]

    def describe(self, part_id: str) -> str:
        """A one-line description for a report."""
        part = self.get(part_id)
        return f"{part.sku} {part.name} at {format_money(part.sell_price_cents)} per {part.unit}"

    def location(self, location_id: str) -> StockLocation:
        """One stock location by id."""
        return self._location(location_id)

    def find_location_by_code(self, code: str) -> StockLocation | None:
        """One stock location by the code painted on the shelf."""
        row = self._store.query_one(
            "SELECT * FROM stock_locations WHERE code = ?", (normalise_code(code),)
        )
        return None if row is None else self._as_location(row)

    def _as_location(self, row: Row) -> StockLocation:
        return StockLocation(
            id=row.text("id"),
            code=row.text("code"),
            name=row.text("name"),
            kind=row.text("kind"),
            technician_id=row.optional_text("technician_id"),
        )

    def _location(self, location_id: str) -> StockLocation:
        row = self._store.query_one("SELECT * FROM stock_locations WHERE id = ?", (location_id,))
        if row is None:
            raise NotFoundError(
                f"no stock location with id {location_id}", entity="stock_location", id=location_id
            )
        return self._as_location(row)

    def _reservation(self, reservation_id: str) -> Reservation:
        row = self._store.query_one(
            "SELECT * FROM part_reservations WHERE id = ?", (reservation_id,)
        )
        if row is None:
            raise NotFoundError(
                f"no reservation with id {reservation_id}", entity="reservation", id=reservation_id
            )
        return self._as_reservation(row)

    def _current(self, row: Row) -> Part:
        item = Part.from_row(row)
        return replace(
            item,
            sell_price_cents=price_on(
                self._store, item.id, "sale", self._store.today(), item.sell_price_cents
            ),
        )

    def get(self, part_id: str) -> Part:
        row = self._store.query_one("SELECT * FROM parts WHERE id = ?", (part_id,))
        if row is None:
            raise NotFoundError(f"no part with id {part_id}", entity=ENTITY, id=part_id)
        return self._current(row)

    def find_by_sku(self, sku: str) -> Part | None:
        row = self._store.query_one("SELECT * FROM parts WHERE sku = ?", (normalise_code(sku),))
        return None if row is None else self._current(row)

    def list_parts(self) -> list[Part]:
        rows = self._store.query_all("SELECT * FROM parts ORDER BY sku")
        return [self._current(row) for row in rows]
