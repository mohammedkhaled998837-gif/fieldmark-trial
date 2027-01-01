"""How many times a year each family of parts turns over.

`report turnover` reads one part at a time, which is what a buyer works from.
The question a manager asks is about the families: which kinds of stock earn
their shelf space and which are money sleeping. Turns is the figure that answers
it, because it puts the value the work consumed against the value that sat
still, and it is annualised so a ninety-day window and a year can be compared
without the reader doing arithmetic.

The consumed value and the held value come from ``stock_turnover``, the same
reading the per-part page uses, so a family figure is the sum of its parts and
never a second opinion about them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.turnover import stock_turnover
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class CategoryTurns:
    """One family of parts: what the work took, what sat still, and the turns."""

    category: str
    parts: int
    moved: int
    dead: int
    issued_cents: int
    tied_cents: int
    turns_bp: int

    @property
    def turns(self) -> str:
        """The turns as a reader says it, one decimal place."""
        return f"{self.turns_bp / 100:.1f}"


@dataclass(frozen=True)
class TurnBand:
    """One band of turning, the families in it and the money tied up there."""

    band: str
    families: int
    parts: int
    issued_cents: int
    tied_cents: int


TURN_BANDS = (
    ("not turning", 0, 0),
    ("under once a year", 1, 9999),
    ("once to twice a year", 10000, 19999),
    ("twice a year and up", 20000, 1_000_000),
)


def _turn_band(turns_bp: int) -> str:
    """Which band a family's turns fall in."""
    for name, low, high in TURN_BANDS:
        if low <= turns_bp <= high:
            return name
    return "twice a year and up"


def turns_by_band(report: TurnsReport) -> list[TurnBand]:
    """Gather the families by how often the work consumes them, the dead stock first.

    A family per row says which shelf to look at. The bands say how much of the
    money in stock is standing still, which is the number that decides whether
    the shelf is too full or the range is too wide.
    """
    order = {name: index for index, (name, _, _) in enumerate(TURN_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _turn_band(row.turns_bp)
        seen = gathered.setdefault(band, {"families": 0, "parts": 0, "issued": 0, "tied": 0})
        seen["families"] += 1
        seen["parts"] += row.parts
        seen["issued"] += row.issued_cents
        seen["tied"] += row.tied_cents
    bands = [
        TurnBand(
            band=name,
            families=counts["families"],
            parts=counts["parts"],
            issued_cents=counts["issued"],
            tied_cents=counts["tied"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class TurnsReport:
    """Every family the window touched, the fastest turning first."""

    since: str
    until: str
    days: int
    rows: list[CategoryTurns] = field(default_factory=list)

    @property
    def issued_cents(self) -> int:
        """What the work consumed, at cost."""
        return sum(row.issued_cents for row in self.rows)

    @property
    def tied_cents(self) -> int:
        """What the shelves hold, at cost."""
        return sum(row.tied_cents for row in self.rows)

    @property
    def turns_bp(self) -> int:
        """The whole catalogue's turns, annualised."""
        if self.tied_cents == 0:
            return 0
        return round(10_000 * self.issued_cents * 365 / (self.tied_cents * self.days))


def stock_turns(store: Store, *, window: Window) -> TurnsReport:
    """Annualise the consumed value against the held value, family by family.

    A family that holds stock and consumed none has no turns to show: dividing by
    a year of nothing is not a rate, it is a shelf, and the row says zero rather
    than pretending to a figure the buyer could act on.
    """
    turnover = stock_turnover(store, window=window)
    categories = {
        row.text("sku"): row.text("category")
        for row in store.query_all("SELECT p.sku AS sku, p.category AS category FROM parts p")
    }
    gathered: dict[str, dict[str, int]] = {}
    for row in turnover.rows:
        category = categories.get(row.sku, "uncategorised")
        bucket = gathered.setdefault(
            category, {"parts": 0, "moved": 0, "dead": 0, "issued": 0, "tied": 0}
        )
        bucket["parts"] += 1
        bucket["issued"] += row.issued_cents
        bucket["tied"] += row.tied_cents
        if row.issued > 0:
            bucket["moved"] += 1
        elif row.on_hand > 0:
            bucket["dead"] += 1
    days = turnover.days
    rows = [
        CategoryTurns(
            category=category,
            parts=bucket["parts"],
            moved=bucket["moved"],
            dead=bucket["dead"],
            issued_cents=bucket["issued"],
            tied_cents=bucket["tied"],
            turns_bp=0
            if bucket["tied"] == 0
            else round(10_000 * bucket["issued"] * 365 / (bucket["tied"] * days)),
        )
        for category, bucket in gathered.items()
    ]
    rows.sort(key=lambda row: (-row.turns_bp, row.category))
    return TurnsReport(since=turnover.since, until=turnover.until, days=days, rows=rows)


@dataclass(frozen=True)
class MonthTurns:
    """One month of consumption: what the work took off the shelves and what it was worth."""

    month: str
    moves: int
    quantity: int
    issued_cents: int


def turns_by_month(store: Store, *, window: Window) -> list[MonthTurns]:
    """Gather what the work consumed under the month it consumed it, newest first.

    The family view says which shelves earn their space over the year. The month
    view says when the work was drawing on them: a month that consumed twice the
    usual is a month of breakdowns or a stocktake issued through the ledger, and
    the annual figure is the same either way. Only issues count, as in the
    family page, so a receipt is never read as consumption.
    """
    rows = store.query_all(
        "SELECT m.recorded_at AS recorded_at, (-m.quantity) AS quantity,"
        " m.unit_cost_cents AS unit_cost_cents"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.kind IN ('issue','return') AND m.recorded_at >= ? AND m.recorded_at < ?",
        instants(store, window.start, window.end),
    )
    gathered: dict[str, list[int]] = {}
    for row in rows:
        # The month is the month where the shelf is: an issue booked just after
        # midnight on the first belongs to the month that has just started.
        issued_on = local_day(parse_instant(row.text("recorded_at")), store.zone)
        counted = gathered.setdefault(issued_on.strftime("%Y-%m"), [0, 0, 0])
        counted[0] += 1
        counted[1] += row.integer("quantity")
        counted[2] += row.integer("quantity") * row.integer("unit_cost_cents")
    return [
        MonthTurns(
            month=month,
            moves=counted[0],
            quantity=counted[1],
            issued_cents=counted[2],
        )
        for month, counted in sorted(gathered.items(), reverse=True)
    ]
