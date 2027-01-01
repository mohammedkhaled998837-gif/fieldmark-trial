"""Parts promised to jobs that have not taken them yet.

A reservation takes a part off the free shelf the moment a job asks for it. A
job that is finished without issuing it, or one that is never done at all,
leaves that part frozen: nobody else can sell it and the shelf reads empty while
the money sits there. Nothing in the stock pages says how much is frozen, which
is why this page exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day
from fieldmark.db.store import Store


@dataclass(frozen=True)
class HeldPart:
    """One reservation still holding stock, and the job it is held for."""

    sku: str
    name: str
    work_order_code: str
    job_state: str
    held_since: str
    days_held: int
    quantity: int
    cost_cents: int


@dataclass(frozen=True)
class HeldReport:
    """Every reservation still holding stock, the oldest first."""

    as_of: str
    rows: list[HeldPart] = field(default_factory=list)

    @property
    def quantity(self) -> int:
        """Pieces frozen by reservations."""
        return sum(row.quantity for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What those pieces cost, which is the money the shelf cannot sell."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def stale(self) -> int:
        """Reservations held for a month or more."""
        return sum(1 for row in self.rows if row.days_held >= 30)


def held_stock(store: Store, *, as_of: date | None = None) -> HeldReport:
    """Every reservation still on hold, with the job that asked for it.

    The age is counted from the day the reservation was made, because that is
    the day the part stopped being sellable. A job that has already closed and
    still holds a part is the clearest case: the work is done, the shelf is
    short, and only a release puts the part back.
    """
    today = as_of or local_day(store.clock.now(), store.zone)
    from fieldmark.domain.stock_cost import shelf_cost

    rows = store.query_all(
        "SELECT p.sku AS sku, p.name AS name, w.code AS work_order_code,"
        " w.status AS job_state, desk_day(r.created_at) AS held_since,"
        " r.quantity AS quantity,r.part_id,r.location_id,p.unit_cost_cents AS cost"
        " FROM part_reservations r JOIN parts p ON p.id = r.part_id"
        " JOIN work_orders w ON w.id = r.work_order_id"
        " WHERE r.status = 'held' ORDER BY r.created_at, p.sku"
    )
    found = [
        HeldPart(
            sku=row.text("sku"),
            name=row.text("name"),
            work_order_code=row.text("work_order_code"),
            job_state=row.text("job_state"),
            held_since=row.text("held_since"),
            days_held=max(0, (today - date.fromisoformat(row.text("held_since"))).days),
            quantity=row.integer("quantity"),
            cost_cents=shelf_cost(
                store,
                row.text("part_id"),
                row.text("location_id"),
                row.integer("quantity"),
                row.integer("cost"),
            ),
        )
        for row in rows
    ]
    return HeldReport(as_of=today.isoformat(), rows=found)
