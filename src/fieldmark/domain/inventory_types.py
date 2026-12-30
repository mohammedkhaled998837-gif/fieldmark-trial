"""The names and shapes the stock domain shares between its halves.

Stock is the sum of its moves: nothing stores an on-hand figure, because a
stored figure can disagree with the history that produced it. What a job needs
is held in a reservation, so a part cannot be promised to two jobs at once and
then found missing on the day.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.db.rows import Row

ENTITY = "part"
UNITS = ("each", "metre", "litre", "kilogram", "pack")
LOCATION_KINDS = ("warehouse", "van")
MOVE_KINDS = ("receipt", "issue", "return", "transfer_in", "transfer_out", "adjustment")
RESERVATION_STATES = ("held", "issued", "released")
CLOSED_WORK_ORDERS = ("completed", "invoiced", "cancelled")


@dataclass(frozen=True)
class Part:
    """A stocked item, with what it costs and what it sells for."""

    id: str
    sku: str
    name: str
    category: str
    unit: str
    unit_cost_cents: int
    sell_price_cents: int
    reorder_point: int
    active: bool
    supplier_id: str | None = None

    @classmethod
    def from_row(cls, row: Row) -> Part:
        return cls(
            id=row.text("id"),
            sku=row.text("sku"),
            name=row.text("name"),
            category=row.text("category"),
            unit=row.text("unit"),
            unit_cost_cents=row.integer("unit_cost_cents"),
            sell_price_cents=row.integer("sell_price_cents"),
            reorder_point=row.integer("reorder_point"),
            active=row.flag("active"),
            supplier_id=row.optional_text("supplier_id"),
        )


@dataclass(frozen=True)
class StockLocation:
    """A place parts stand: a warehouse shelf or the back of a van."""

    id: str
    code: str
    name: str
    kind: str
    technician_id: str | None


@dataclass(frozen=True)
class Reservation:
    """Parts promised to a job but not yet fitted."""

    id: str
    work_order_id: str
    part_id: str
    location_id: str
    quantity: int
    status: str
