"""How fast the stock moves, and how much money sits still.

A shelf full of parts is money that has already been spent, and the two
questions a manager asks are which parts the work actually consumes and which
ones have not moved at all. Both come off the same move ledger: what was issued
in the window, and what is still on the shelf at the end of it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants, narrow


@dataclass(frozen=True)
class PartTurnover:
    """One part: what the work took out of the store, and what is left."""

    sku: str
    name: str
    issued: int
    issued_cents: int
    on_hand: int
    tied_cents: int
    cover_days: int | None


@dataclass(frozen=True)
class CoverBand:
    """One band of cover, the parts in it and the money tied up in them."""

    band: str
    parts: int
    on_hand: int
    tied_cents: int
    issued_cents: int


COVER_BANDS = (
    ("no cover", 0, 0),
    ("under a month", 1, 30),
    ("one to three months", 31, 90),
    ("three months and more", 91, 100_000),
)


def _cover_band(cover_days: int | None) -> str:
    """Which band a part's cover falls in, with a part nobody uses at the top."""
    if cover_days is None:
        return "three months and more"
    for name, low, high in COVER_BANDS:
        if low <= cover_days <= high:
            return name
    return "three months and more"


def turnover_by_band(report: TurnoverReport) -> list[CoverBand]:
    """Gather the parts by how long the shelf's cover would last, the dead money first.

    A part per row says what to reorder or stop ordering. The bands say how much
    of the money in the store is committed to parts that will not move this
    quarter, which is the number that decides a stock cut.
    """
    order = {name: index for index, (name, _, _) in enumerate(COVER_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _cover_band(row.cover_days)
        seen = gathered.setdefault(band, {"parts": 0, "on_hand": 0, "tied": 0, "issued": 0})
        seen["parts"] += 1
        seen["on_hand"] += row.on_hand
        seen["tied"] += row.tied_cents
        seen["issued"] += row.issued_cents
    bands = [
        CoverBand(
            band=name,
            parts=counts["parts"],
            on_hand=counts["on_hand"],
            tied_cents=counts["tied"],
            issued_cents=counts["issued"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class TurnoverReport:
    """Every part the window touched, and every part it did not."""

    since: str
    until: str
    days: int
    rows: list[PartTurnover] = field(default_factory=list)

    @property
    def issued_cents(self) -> int:
        """What the work consumed, at cost."""
        return sum(row.issued_cents for row in self.rows)

    @property
    def tied_cents(self) -> int:
        """Money sitting on the shelves at the end of the window."""
        return sum(row.tied_cents for row in self.rows)

    @property
    def still(self) -> int:
        """Parts that are in stock and were not issued at all in the window."""
        return sum(1 for row in self.rows if row.on_hand > 0 and row.issued == 0)


def stock_turnover(store: Store, *, window: Window) -> TurnoverReport:
    """What each part consumed in the window, and what it still holds.

    Cover is worked out from the rate the window shows, so a part the work takes
    ten a month and holds thirty of has about three months left. A part that did
    not move has no cover figure at all: dividing by nothing is not a number a
    buyer can use.
    """
    statement = (
        "SELECT p.sku AS sku, p.name AS name,"
        " coalesce(sum(CASE WHEN m.kind = 'issue' THEN -m.quantity ELSE 0 END), 0) AS issued,"
        " coalesce(sum(CASE WHEN m.kind = 'issue'"
        " THEN -m.quantity * m.unit_cost_cents ELSE 0 END), 0) AS issued_cents,"
        " coalesce(sum(m.quantity), 0) AS on_hand,"
        " coalesce(sum(m.quantity * m.unit_cost_cents), 0) AS tied"
        " FROM parts p LEFT JOIN stock_moves m ON m.part_id = p.id"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="m.recorded_at",
        moments=None if window is None else instants(store, window.start, window.end),
    )
    statement += " GROUP BY p.id, p.sku, p.name ORDER BY issued_cents DESC, p.sku"
    days = (window.end - window.start).days + 1
    rows = []
    for row in store.query_all(statement, parameters):
        issued = row.integer("issued")
        on_hand = row.integer("on_hand")
        cover = None
        if issued > 0:
            per_day = issued / days
            cover = int(on_hand / per_day) if per_day > 0 else None
        rows.append(
            PartTurnover(
                sku=row.text("sku"),
                name=row.text("name"),
                issued=issued,
                issued_cents=row.integer("issued_cents"),
                on_hand=on_hand,
                tied_cents=row.integer("tied"),
                cover_days=cover,
            )
        )
    return TurnoverReport(since=window.since, until=window.until, days=days, rows=rows)
