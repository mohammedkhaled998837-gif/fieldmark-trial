"""What the warranty promise cost while it was standing.

The warranty page says which machines are still covered and when the cover runs
out; it does not say what the promise has been costing. Every job done on a
machine while it was under warranty is work the trade paid for out of its own
margin, and that figure is what a supplier conversation or a replacement plan
turns on.

A job counts when the machine's cover ran to the day the job was reported. Each
job is costed through ``job_cost``, the same reading the job page uses, so the
account's figure and its jobs' figures cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import bounds, instants


@dataclass(frozen=True)
class WarrantyCost:
    """One account's warranty work in the window and what it cost."""

    code: str
    name: str
    jobs: int
    billed_cents: int
    cost_cents: int
    margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin as a field, so the JSON carries it."""
        object.__setattr__(self, "margin_cents", self.billed_cents - self.cost_cents)


@dataclass(frozen=True)
class WarrantyCostReport:
    """Every account whose covered machines took work, the dearest first."""

    since: str
    until: str
    rows: list[WarrantyCost] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Jobs done under cover across the accounts listed."""
        return sum(row.jobs for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What those jobs cost in parts and hours."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What they billed."""
        return sum(row.billed_cents for row in self.rows)


def warranty_costs(
    store: Store, *, days: int = 365, until: date | None = None
) -> WarrantyCostReport:
    """Add up the work done on machines while their cover was standing."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT c.code AS code, c.name AS name, w.id AS work_order_id,"
        " w.reported_at AS reported_at, a.warranty_until AS warranty_until"
        " FROM work_orders w"
        " JOIN assets a ON a.id = w.asset_id"
        " JOIN sites s ON s.id = a.site_id"
        " JOIN customers c ON c.id = s.customer_id"
        " WHERE a.warranty_until IS NOT NULL"
        " AND w.reported_at >= ? AND w.reported_at < ?",
        instants(store, start, end),
    )
    held: dict[str, list[int]] = {}
    names: dict[str, str] = {}
    for row in rows:
        # The cover stood on the day the call came in where the machine is, so
        # the day is read there rather than from the UTC text of the timestamp.
        reported_on = local_day(parse_instant(row.text("reported_at")), store.zone)
        if reported_on.isoformat() > row.text("warranty_until"):
            continue
        code = row.text("code")
        names[code] = row.text("name")
        cost = job_cost(store, row.text("work_order_id"))
        counted = held.setdefault(code, [0, 0, 0])
        counted[0] += 1
        counted[1] += cost.billed_cents
        counted[2] += cost.parts_cost_cents + cost.labour_value_cents
    found = [
        WarrantyCost(
            code=code,
            name=names[code],
            jobs=counted[0],
            billed_cents=counted[1],
            cost_cents=counted[2],
        )
        for code, counted in held.items()
    ]
    found.sort(key=lambda row: (-row.cost_cents, row.code))
    return WarrantyCostReport(since=start.isoformat(), until=end.isoformat(), rows=found)
