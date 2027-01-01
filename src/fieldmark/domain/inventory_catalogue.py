"""The catalogue and the shelves: what the book sells, and where it stands.

Adding a part, adding the shelf or the van it stands on, and taking a part off
the catalogue for good. The moves, the counts and the reservations live next
door, because they are about the stock rather than about the list.
"""

# The declarations below say what this mixin calls on the repository it joins;
# they are not bodies, so pylint reads them as returning nothing.
# pylint: disable=unused-argument,assignment-from-no-return

from __future__ import annotations

from typing import TYPE_CHECKING

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.inventory_types import ENTITY, LOCATION_KINDS, UNITS, Part, StockLocation
from fieldmark.domain.validation import check_choice, check_integer, normalise_code, require_text
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.ids import PART

if TYPE_CHECKING:
    from fieldmark.domain.technicians import TechnicianRepository


class InventoryCatalogue:
    """The parts the book sells, and the places it keeps them."""

    _store: Store
    _technicians: TechnicianRepository

    if TYPE_CHECKING:

        def get(self, part_id: str) -> Part: ...  # pylint: disable=unused-argument

        def find_by_sku(self, sku: str) -> Part | None: ...  # pylint: disable=unused-argument

    def add_part(
        self,
        *,
        sku: str,
        name: str,
        category: str,
        unit_cost_cents: int,
        sell_price_cents: int,
        unit: str = "each",
        reorder_point: int = 0,
        allow_below_cost: bool = False,
    ) -> Part:
        """Add an item to the catalogue.

        A part may not sell below what it cost, because that is a loss on every
        unit and almost always a price somebody forgot to update. The refusal
        says "without saying so", so there is a way to say so: a buyer pricing a
        loss leader on purpose passes ``allow_below_cost`` and the book records
        the price they chose.
        """
        clean_sku = normalise_code(sku)
        clean_name = require_text(name, field="name", maximum=120)
        clean_category = require_text(category, field="category", maximum=48).lower()
        chosen_unit = check_choice(unit, field="unit", allowed=UNITS)
        cost = check_integer(unit_cost_cents, field="unit_cost_cents", minimum=0)
        price = check_integer(sell_price_cents, field="sell_price_cents", minimum=0)
        point = check_integer(reorder_point, field="reorder_point", minimum=0)
        if price < cost and not allow_below_cost:
            raise ValidationError(
                "a part cannot sell below its cost without saying so",
                field="sell_price_cents",
                unit_cost_cents=cost,
                sell_price_cents=price,
            )
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            if self.find_by_sku(clean_sku) is not None:
                raise ConflictError(
                    f"part {clean_sku} already exists", field="sku", value=clean_sku
                )
            part_id = self._store.ids.new(PART)
            self._store.execute(
                "INSERT INTO parts (id, sku, name, category, unit, unit_cost_cents,"
                " sell_price_cents, reorder_point, active, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (
                    part_id,
                    clean_sku,
                    clean_name,
                    clean_category,
                    chosen_unit,
                    cost,
                    price,
                    point,
                    now,
                    now,
                ),
            )
            self._store.audit(
                "part.created",
                ENTITY,
                part_id,
                {"sku": clean_sku, "sell_price_cents": price, "unit_cost_cents": cost},
            )
        return self.get(part_id)

    def add_location(
        self, *, code: str, name: str, kind: str, technician_id: str | None = None
    ) -> StockLocation:
        """Add a shelf or a van."""
        clean_code = normalise_code(code)
        clean_name = require_text(name, field="name", maximum=80)
        chosen_kind = check_choice(kind, field="kind", allowed=LOCATION_KINDS)
        if chosen_kind == "van" and technician_id is None:
            raise ValidationError("a van belongs to a technician", field="technician_id")
        if chosen_kind == "van" and technician_id is not None:
            # A van belongs to somebody who works here: the same rule that keeps
            # stock off a leaver's van keeps the van from being opened for one.
            self._technicians.require_active(technician_id)
        if chosen_kind == "warehouse" and technician_id is not None:
            raise ValidationError("a warehouse is not a technician's van", field="technician_id")
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            existing = self._store.query_one(
                "SELECT 1 FROM stock_locations WHERE code = ?", (clean_code,)
            )
            if existing is not None:
                raise ConflictError(
                    f"stock location {clean_code} already exists", field="code", value=clean_code
                )
            location_id = self._store.ids.new(PART)
            self._store.execute(
                "INSERT INTO stock_locations (id, code, name, kind, technician_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (location_id, clean_code, clean_name, chosen_kind, technician_id, now),
            )
            self._store.audit(
                "stock_location.created",
                ENTITY,
                location_id,
                {"code": clean_code, "kind": chosen_kind},
            )
        return StockLocation(
            id=location_id,
            code=clean_code,
            name=clean_name,
            kind=chosen_kind,
            technician_id=technician_id,
        )

    def retire(self, part_id: str) -> int:
        """Take a part off the catalogue, once nothing of it is left anywhere.

        Retiring a part that still stands on a shelf hides money: the valuation
        keeps the stock, the reorder page stops asking for it, and nobody can
        find the line again to sell it. A part promised to a job is the same
        problem one step earlier. The shelf has to be clear first.
        """
        part = self.get(part_id)
        standing = self._store.count(
            "SELECT coalesce(sum(quantity), 0) FROM stock_ledger WHERE part_id = ?", (part_id,)
        )
        if standing != 0:
            raise ConflictError(
                "that part still stands on a shelf: use or write off what is left first",
                part_id=part_id,
                on_hand=standing,
            )
        promised = self._store.count(
            "SELECT coalesce(sum(quantity), 0) FROM part_reservations"
            " WHERE part_id = ? AND status = 'held'",
            (part_id,),
        )
        if promised != 0:
            raise ConflictError("a job is still promised that part", part_id=part_id, held=promised)
        on_order = self._store.count(
            "SELECT coalesce(sum(l.quantity), 0) FROM purchase_order_lines l"
            " JOIN purchase_orders o ON o.id = l.purchase_order_id"
            " WHERE l.part_id = ? AND o.status IN ('draft', 'ordered')",
            (part_id,),
        )
        if on_order != 0:
            # Stock is already bought and on its way, or on a draft that will be
            # sent: retiring now leaves the delivery with nowhere to land - the
            # receipt is refused for a retired part - and the money the order
            # committed sits in nobody's book. A draft counts, because the buyer
            # is one click from sending it.
            raise ConflictError(
                "that part is still on order: receive or cancel the order first",
                part_id=part_id,
                on_order=on_order,
            )
        with self._store.mutate("part.retired", ENTITY, part_id, {"sku": part.sku}):
            self._store.execute(
                "UPDATE parts SET active = 0, updated_at = ? WHERE id = ?",
                (format_instant(self._store.clock.now()), part_id),
            )
        return 0
