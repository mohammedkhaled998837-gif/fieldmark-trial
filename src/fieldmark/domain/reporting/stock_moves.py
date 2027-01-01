"""What moved on the shelves, and why it moved.

Stock value says what is on the shelf now. This says how it got there: what came
in, what went out to a job, what came back and what a stocktake wrote off. A
location that keeps shrinking shows up here before it shows up in a stocktake.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds, instants

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class MoveRow:
    """One kind of movement, how much of it, and what it was worth at cost."""

    kind: str
    moves: int
    quantity: int
    cost_cents: int


@dataclass(frozen=True)
class LocationMove:
    """One shelf or van, how much traffic went through it and what it was worth."""

    code: str
    name: str
    kind: str
    moves: int
    quantity: int
    cost_cents: int


def stock_moves_by_location(
    store: Store, *, days: int = 30, until: date | None = None
) -> list[LocationMove]:
    """Stock movements in the window, gathered under the place they happened.

    A movement is recorded against a shelf or a van, so the same traffic read
    this way says where the work is rather than what it was for: a warehouse
    that only receives is a store, a van that only issues is a day's work.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT l.code AS code, l.name AS name, l.kind AS kind, count(*) AS moves,"
        " sum(abs(m.quantity)) AS quantity,"
        " coalesce(sum(abs(m.quantity) * m.unit_cost_cents), 0) AS cost"
        " FROM stock_moves m"
        " JOIN parts p ON p.id = m.part_id"
        " JOIN stock_locations l ON l.id = m.location_id"
        " WHERE m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY l.id, l.code, l.name, l.kind"
        " ORDER BY quantity DESC, l.code",
        instants(store, start, end),
    )
    return [
        LocationMove(
            code=row.text("code"),
            name=row.text("name"),
            kind=row.text("kind"),
            moves=row.integer("moves"),
            quantity=row.integer("quantity"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class MoveReport:
    """Every kind of movement in the window, the busiest first."""

    since: str
    until: str
    rows: list[MoveRow]

    @property
    def quantity(self) -> int:
        return sum(row.quantity for row in self.rows)


def stock_moves(store: Store, *, days: int = 30, until: date | None = None) -> MoveReport:
    """Stock movements in the window, grouped by what they were for.

    Quantity is the absolute count of parts moved, so a receipt and an issue of
    the same part are both positive here: the report is about traffic, not about
    the balance left behind. Value is what the parts cost, which is the figure
    that ties back to `report stock-value`.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT m.kind AS kind, count(*) AS moves, sum(abs(m.quantity)) AS quantity,"
        " coalesce(sum(abs(m.quantity) * m.unit_cost_cents), 0) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY m.kind ORDER BY quantity DESC, m.kind",
        instants(store, start, end),
    )
    return MoveReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            MoveRow(
                kind=row.text("kind"),
                moves=row.integer("moves"),
                quantity=row.integer("quantity"),
                cost_cents=row.integer("cost"),
            )
            for row in rows
        ],
    )


@dataclass(frozen=True)
class PartMove:
    """One part, how much of it crossed the shelves and what it was worth."""

    sku: str
    name: str
    moves: int
    quantity: int
    cost_cents: int


def stock_moves_by_part(
    store: Store, *, days: int = 30, until: date | None = None
) -> list[PartMove]:
    """Stock movements in the window, gathered under the part that moved.

    A shelf view says where the traffic is; the part view says what the work is
    actually made of. The ten parts that carry most of the traffic are the ones
    worth a second supplier, a bigger shelf, or a call about the price, and
    nothing in the location or kind views can name them.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT p.sku AS sku, p.name AS name, count(*) AS moves,"
        " sum(abs(m.quantity)) AS quantity,"
        " coalesce(sum(abs(m.quantity) * m.unit_cost_cents), 0) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY p.id, p.sku, p.name"
        " ORDER BY quantity DESC, p.sku",
        instants(store, start, end),
    )
    return [
        PartMove(
            sku=row.text("sku"),
            name=row.text("name"),
            moves=row.integer("moves"),
            quantity=row.integer("quantity"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class MonthMove:
    """One month of traffic on the shelves and what it was worth at cost."""

    month: str
    moves: int
    quantity: int
    cost_cents: int


def stock_moves_by_month(
    store: Store, *, days: int = 180, until: date | None = None
) -> list[MonthMove]:
    """Gather the traffic under the month it crossed the shelves, newest month first.

    The kind view says what the work did to the stock. The month says when it
    did it: a month with half the usual traffic is a month the work was not
    issued against a job, and a month with twice of it is a stocktake, and the
    ledger on its own never says which. Every move lands in exactly one month.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT substr(desk_day(m.recorded_at), 1, 7) AS month, count(*) AS moves,"
        " sum(abs(m.quantity)) AS quantity,"
        " coalesce(sum(abs(m.quantity) * m.unit_cost_cents), 0) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY month ORDER BY month DESC",
        instants(store, start, end),
    )
    return [
        MonthMove(
            month=row.text("month"),
            moves=row.integer("moves"),
            quantity=row.integer("quantity"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]
