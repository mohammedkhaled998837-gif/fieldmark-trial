"""Parts that were fitted to the same machine more than once.

A part replaced twice on one machine inside a window is either a bad batch or a
diagnosis that did not find the fault. The parts page says what moved and the
callback page says which machines came back; neither names the part that keeps
being fitted, which is the line a supplier claim is written from.

Only issues to a job count, and only where the job names a machine: a part sold
over the counter says nothing about the equipment it went on.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class PartFailure:
    """One part fitted to one machine more than once in the window."""

    sku: str
    name: str
    asset_code: str
    asset_name: str
    fittings: int
    units: int
    cost_cents: int
    first_fitted: str
    last_fitted: str


@dataclass(frozen=True)
class PartFailureReport:
    """Every part that came back to the same machine, the dearest first."""

    since: str
    until: str
    rows: list[PartFailure] = field(default_factory=list)

    @property
    def fittings(self) -> int:
        """Fittings counted across the rows."""
        return sum(row.fittings for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What those parts cost the trade."""
        return sum(row.cost_cents for row in self.rows)


def part_failures(store: Store, *, window: Window | None = None) -> PartFailureReport:
    """Read the shelf traffic and name the parts that keep going back."""
    rows = store.query_all(
        """WITH usage AS (
           SELECT m.*, CASE WHEN m.kind='issue' AND c.id IS NULL THEN
                  desk_day(m.recorded_at) END AS fitted
           FROM stock_moves m LEFT JOIN corrections c ON c.move_id=m.id
           WHERE m.kind IN ('issue','return') AND m.work_order_id IS NOT NULL
           AND (? IS NULL OR (m.recorded_at>=? AND m.recorded_at<?))
         )
         SELECT p.sku,p.name,a.code AS asset_code,a.name AS asset_name,
           count(m.fitted) AS fittings,sum(-m.quantity) AS units,
           sum(-m.quantity*m.unit_cost_cents) AS cost,
           min(m.fitted) AS first_fitted,max(m.fitted) AS last_fitted
         FROM usage m JOIN parts p ON p.id=m.part_id
         JOIN work_orders w ON w.id=m.work_order_id JOIN assets a ON a.id=w.asset_id
         GROUP BY p.id,a.id HAVING count(m.fitted)>1
         ORDER BY cost DESC,p.sku,a.code""",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    found = [
        PartFailure(
            sku=row.text("sku"),
            name=row.text("name"),
            asset_code=row.text("asset_code"),
            asset_name=row.text("asset_name"),
            fittings=row.integer("fittings"),
            units=row.integer("units"),
            cost_cents=row.integer("cost"),
            first_fitted=row.text("first_fitted"),
            last_fitted=row.text("last_fitted"),
        )
        for row in rows
    ]
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return PartFailureReport(since=since, until=until, rows=found)
