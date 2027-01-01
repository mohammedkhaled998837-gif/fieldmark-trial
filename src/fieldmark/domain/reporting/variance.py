"""What the stocktakes found, and what it cost.

An adjustment is the ledger admitting it was wrong. Read together, the
adjustments in a window are shrinkage: the parts that went missing, went bad or
were booked to the wrong job. This lists them by part and place, worst cost
first, so a repeat offender is visible instead of buried in a count sheet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds


@dataclass(frozen=True)
class VarianceRow:
    """One part's adjustments in one place over the window."""

    part_id: str
    sku: str
    name: str
    location_code: str
    counts: int
    units: int
    cost_cents: int


@dataclass(frozen=True)
class PlaceVariance:
    """One shelf or van, how many parts it lost and what that cost."""

    location_code: str
    lines: int
    counts: int
    units: int
    cost_cents: int


def variance_by_location(report: VarianceReport) -> list[PlaceVariance]:
    """Gather the adjustments under the place the count happened, worst first.

    A part that keeps going missing is a part to look at. A place where many
    parts go missing is a place to look at, and only the second reading tells a
    manager whether the problem is the stock or the room it sits in.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        seen = gathered.setdefault(
            row.location_code, {"lines": 0, "counts": 0, "units": 0, "cost": 0}
        )
        seen["lines"] += 1
        seen["counts"] += row.counts
        seen["units"] += row.units
        seen["cost"] += row.cost_cents
    places = [
        PlaceVariance(
            location_code=code,
            lines=counts["lines"],
            counts=counts["counts"],
            units=counts["units"],
            cost_cents=counts["cost"],
        )
        for code, counts in gathered.items()
    ]
    # A count that found stock missing is a negative cost, so the biggest loss
    # sorts first by cost ascending: the sign is the report's, not the sort's.
    return sorted(places, key=lambda item: (item.cost_cents, item.location_code))


@dataclass(frozen=True)
class VarianceReport:
    """Every adjustment in the window, worst cost first."""

    since: str
    until: str
    rows: list[VarianceRow] = field(default_factory=list)

    @property
    def units(self) -> int:
        """Net units written off or found."""
        return sum(row.units for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What the adjustments cost at the price the parts are carried at."""
        return sum(row.cost_cents for row in self.rows)


def variance_report(store: Store, *, days: int = 90, until: date | None = None) -> VarianceReport:
    """Stock adjustments inside the window, worst cost first."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT p.id AS part_id, p.sku AS sku, p.name AS name, l.code AS location_code,"
        " count(*) AS counts, sum(m.quantity) AS units,"
        " sum(m.quantity * p.unit_cost_cents) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " JOIN stock_locations l ON l.id = m.location_id"
        " WHERE m.kind = 'adjustment' AND m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY p.id, p.sku, p.name, l.code"
        " ORDER BY abs(sum(m.quantity * p.unit_cost_cents)) DESC, p.sku",
        (f"{start.isoformat()}T00:00:00", f"{(end + timedelta(days=1)).isoformat()}T00:00:00"),
    )
    return VarianceReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            VarianceRow(
                part_id=row.text("part_id"),
                sku=row.text("sku"),
                name=row.text("name"),
                location_code=row.text("location_code"),
                counts=row.integer("counts"),
                units=row.integer("units"),
                cost_cents=row.integer("cost"),
            )
            for row in rows
        ],
    )


@dataclass(frozen=True)
class PartVariance:
    """One part, how many counts moved it and what the difference cost."""

    sku: str
    name: str
    places: int
    counts: int
    units: int
    cost_cents: int


def variance_by_part(report: VarianceReport) -> list[PartVariance]:
    """Gather the adjustments under the part that kept coming out wrong.

    By place it says where the counting is off. By part it says what is being
    miscounted: a part that is wrong in three places is a part with a shelf label
    problem or a supplier short-shipping, and the place view shows the same fault
    three times without connecting it. Every adjustment lands in exactly one part.
    """
    gathered: dict[str, list[VarianceRow]] = {}
    for row in report.rows:
        gathered.setdefault(row.sku, []).append(row)
    parts = [
        PartVariance(
            sku=sku,
            name=rows[0].name,
            places=len({row.location_code for row in rows}),
            counts=sum(row.counts for row in rows),
            units=sum(row.units for row in rows),
            cost_cents=sum(row.cost_cents for row in rows),
        )
        for sku, rows in gathered.items()
    ]
    parts.sort(key=lambda row: (-row.cost_cents, row.sku))
    return parts


@dataclass(frozen=True)
class ReasonVariance:
    """One reason the counts moved stock, and what the difference cost."""

    reason: str
    counts: int
    units: int
    cost_cents: int


def variance_by_reason(
    store: Store, *, days: int = 90, until: date | None = None
) -> list[ReasonVariance]:
    """Gather the adjustments under the reason the counter wrote on them.

    The part view says what keeps being wrong and the place view says where. The
    reason says why, in the counter's own words: a window whose losses are all
    "damaged" is a handling problem and one that is all "not found" is a door.
    The reason is free text, so a book that writes the same thing two ways shows
    two rows, and that inconsistency is the book's to fix.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT coalesce(m.note, '') AS reason, count(*) AS counts,"
        " sum(m.quantity) AS units, sum(m.quantity * p.unit_cost_cents) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.kind = 'adjustment' AND m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY coalesce(m.note, '')"
        " ORDER BY abs(sum(m.quantity * p.unit_cost_cents)) DESC, reason",
        (f"{start.isoformat()}T00:00:00", f"{(end + timedelta(days=1)).isoformat()}T00:00:00"),
    )
    return [
        ReasonVariance(
            reason=row.text("reason"),
            counts=row.integer("counts"),
            units=row.integer("units"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class MonthVariance:
    """One month of stocktakes: how many counts moved stock and what it cost."""

    month: str
    counts: int
    units: int
    cost_cents: int


def variance_by_month(
    store: Store, *, days: int = 90, until: date | None = None
) -> list[MonthVariance]:
    """Gather the adjustments under the month the count happened, oldest month first.

    The part, place and reason views say what, where and why. The month says
    when: a book whose whole shrinkage lands in one month had a count that went
    wrong, and the same money spread over every month is a leak, and only the
    month view tells the two apart. Every adjustment lands in exactly one month.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT substr(desk_day(m.recorded_at), 1, 7) AS month, count(*) AS counts,"
        " sum(m.quantity) AS units, sum(m.quantity * p.unit_cost_cents) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.kind = 'adjustment' AND m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY month ORDER BY month",
        (f"{start.isoformat()}T00:00:00", f"{(end + timedelta(days=1)).isoformat()}T00:00:00"),
    )
    return [
        MonthVariance(
            month=row.text("month"),
            counts=row.integer("counts"),
            units=row.integer("units"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]
