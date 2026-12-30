"""What went missing off the shelves, and what it cost.

An adjustment is the book's way of saying the count and the record disagreed.
Every one of them is money: a part that is not there was paid for and cannot be
sold, so a month of adjustments is a month of loss, and the reasons behind them
are the only explanation anybody will ever have.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants, narrow


@dataclass(frozen=True)
class WriteOff:
    """One adjustment that took stock away, with the reason it gave."""

    recorded_on: str
    sku: str
    name: str
    location_code: str
    quantity: int
    cost_cents: int
    reason: str


@dataclass(frozen=True)
class ReasonWriteOff:
    """One reason the book lost stock, and what it cost."""

    reason: str
    write_offs: int
    units: int
    cost_cents: int


def write_offs_by_reason(report: ShrinkageReport) -> list[ReasonWriteOff]:
    """Gather the write-offs by the reason written on them, dearest first.

    A list of write-offs answers what went missing; the same rows by reason
    answer whether the loss is breakage, theft or a count that keeps being wrong.
    The reason is free text, so a book that writes "damaged" two ways shows two
    rows: that is the book's inconsistency and hiding it would be worse.
    """
    gathered: dict[str, ReasonWriteOff] = {}
    for row in report.rows:
        seen = gathered.get(row.reason)
        gathered[row.reason] = ReasonWriteOff(
            reason=row.reason,
            write_offs=1 if seen is None else seen.write_offs + 1,
            units=row.quantity + (0 if seen is None else seen.units),
            cost_cents=row.cost_cents + (0 if seen is None else seen.cost_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.cost_cents, item.reason))


@dataclass(frozen=True)
class ShrinkageReport:
    """Adjustments in the window that lost stock, the dearest first."""

    since: str
    until: str
    rows: list[WriteOff] = field(default_factory=list)

    @property
    def cost_cents(self) -> int:
        """What the missing stock cost."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def units(self) -> int:
        """How many pieces went missing."""
        return sum(row.quantity for row in self.rows)

    @property
    def reasons(self) -> dict[str, int]:
        """What the losses cost, by the reason recorded on them."""
        totals: dict[str, int] = {}
        for row in self.rows:
            totals[row.reason] = totals.get(row.reason, 0) + row.cost_cents
        return dict(sorted(totals.items(), key=lambda item: (-item[1], item[0])))


def shrinkage(store: Store, *, window: Window | None = None) -> ShrinkageReport:
    """Every adjustment in the window that took stock off a shelf.

    An adjustment that adds stock back is a correction in the other direction
    and is left out: this report is what went missing, not what was found.
    """
    statement = (
        "SELECT m.recorded_at AS recorded_at, p.sku AS sku,"
        " p.name AS name,"
        " l.code AS location_code, -m.quantity AS quantity,"
        " (-m.quantity * m.unit_cost_cents) AS cost, coalesce(m.note, '') AS reason"
        " FROM stock_moves m"
        " JOIN parts p ON p.id = m.part_id"
        " JOIN stock_locations l ON l.id = m.location_id"
        " WHERE m.kind = 'adjustment' AND m.quantity < 0"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="m.recorded_at",
        moments=None if window is None else instants(store, window.start, window.end),
    )
    statement += " ORDER BY cost DESC, p.sku"
    rows = [
        WriteOff(
            recorded_on=local_day(parse_instant(row.text("recorded_at")), store.zone).isoformat(),
            sku=row.text("sku"),
            name=row.text("name"),
            location_code=row.text("location_code"),
            quantity=row.integer("quantity"),
            cost_cents=row.integer("cost"),
            reason=row.text("reason"),
        )
        for row in store.query_all(statement, parameters)
    ]
    return ShrinkageReport(
        since="" if window is None else window.since,
        until="" if window is None else window.until,
        rows=rows,
    )


@dataclass(frozen=True)
class LocationWriteOffs:
    """One place, what went missing there and what it cost."""

    location_code: str
    write_offs: int
    units: int
    cost_cents: int


def write_offs_by_location(report: ShrinkageReport) -> list[LocationWriteOffs]:
    """Gather the losses under the place they went missing, dearest first.

    The reason view says why stock went; the place says where. A van that loses
    something every month is a person to talk to and a warehouse that does is a
    door to fix, and the two arrive in the same list with the same reasons. Every
    adjustment lands in exactly one place.
    """
    gathered: dict[str, list[WriteOff]] = {}
    for row in report.rows:
        gathered.setdefault(row.location_code, []).append(row)
    places = [
        LocationWriteOffs(
            location_code=code,
            write_offs=len(rows),
            units=sum(row.quantity for row in rows),
            cost_cents=sum(row.cost_cents for row in rows),
        )
        for code, rows in gathered.items()
    ]
    places.sort(key=lambda row: (-row.cost_cents, row.location_code))
    return places


@dataclass(frozen=True)
class PartWriteOffs:
    """One part, how often it went missing, from where and what it cost."""

    sku: str
    name: str
    places: int
    write_offs: int
    units: int
    cost_cents: int


def write_offs_by_part(report: ShrinkageReport) -> list[PartWriteOffs]:
    """Gather the losses under the part that kept disappearing, dearest first.

    The place view says which room to look at and the reason view says what the
    book wrote down. The part view is the one that catches a line being stolen
    to order: one part gone from four places with four different reasons is not
    four accidents, and no single-place row can say so.
    """
    gathered: dict[str, list[WriteOff]] = {}
    for row in report.rows:
        gathered.setdefault(row.sku, []).append(row)
    parts = [
        PartWriteOffs(
            sku=sku,
            name=rows[0].name,
            places=len({row.location_code for row in rows}),
            write_offs=len(rows),
            units=sum(row.quantity for row in rows),
            cost_cents=sum(row.cost_cents for row in rows),
        )
        for sku, rows in gathered.items()
    ]
    parts.sort(key=lambda row: (-row.cost_cents, row.sku))
    return parts


@dataclass(frozen=True)
class MonthWriteOffs:
    """One month's losses: how many, how many pieces and what they cost."""

    month: str
    write_offs: int
    units: int
    cost_cents: int


def write_offs_by_month(report: ShrinkageReport) -> list[MonthWriteOffs]:
    """Gather the losses under the month they were written off, oldest month first.

    The part and place views say what and where. The month says when the loss
    happened: a loss that lands in one month is a count that went wrong or a
    door that was open, and the same money spread over a year is a leak nobody
    has looked for. Every write-off lands in exactly one month.
    """
    gathered: dict[str, MonthWriteOffs] = {}
    for row in report.rows:
        month = row.recorded_on[:7]
        seen = gathered.get(month)
        gathered[month] = MonthWriteOffs(
            month=month,
            write_offs=1 if seen is None else seen.write_offs + 1,
            units=row.quantity + (0 if seen is None else seen.units),
            cost_cents=row.cost_cents + (0 if seen is None else seen.cost_cents),
        )
    return sorted(gathered.values(), key=lambda item: item.month)
