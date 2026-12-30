"""What the return visits cost the trade, account by account.

The callback page counts how often work came back and the machine page says
which machines keep returning. Neither puts a figure on it. A return visit is
usually attended without a bill, so the parts and the hours it took come out of
the margin of everything else, and the number a warranty argument turns on is
that figure rather than a rate.

Each return visit is costed through ``job_cost``, the same reading the job page
uses, so the account's figure and its jobs' figures cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import bounds, instants


@dataclass(frozen=True)
class CallbackCost:
    """One account's return visits in the window and what they cost."""

    code: str
    name: str
    callbacks: int
    billed_cents: int
    cost_cents: int
    margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin as a field, so the JSON carries it."""
        object.__setattr__(self, "margin_cents", self.billed_cents - self.cost_cents)


@dataclass(frozen=True)
class CallbackCostReport:
    """Every account whose work came back, the dearest first."""

    since: str
    until: str
    rows: list[CallbackCost] = field(default_factory=list)

    @property
    def callbacks(self) -> int:
        """Return visits counted across the accounts listed."""
        return sum(row.callbacks for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What those visits cost in parts and hours."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What they billed, which is usually nothing."""
        return sum(row.billed_cents for row in self.rows)


def callback_costs(
    store: Store, *, days: int = 90, until: date | None = None
) -> CallbackCostReport:
    """Add up the parts and hours the return visits took, account by account."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT c.code AS code, c.name AS name, w.id AS work_order_id"
        " FROM work_orders w"
        " JOIN assets a ON a.id = w.asset_id"
        " JOIN sites s ON s.id = a.site_id"
        " JOIN customers c ON c.id = s.customer_id"
        " WHERE w.follows_up_id IS NOT NULL"
        " AND w.reported_at >= ? AND w.reported_at < ?",
        instants(store, start, end),
    )
    held: dict[str, list[int]] = {}
    names: dict[str, str] = {}
    for row in rows:
        code = row.text("code")
        names[code] = row.text("name")
        cost = job_cost(store, row.text("work_order_id"))
        counted = held.setdefault(code, [0, 0, 0])
        counted[0] += 1
        counted[1] += cost.billed_cents
        counted[2] += cost.parts_cost_cents + cost.labour_value_cents
    found = [
        CallbackCost(
            code=code,
            name=names[code],
            callbacks=counted[0],
            billed_cents=counted[1],
            cost_cents=counted[2],
        )
        for code, counted in held.items()
    ]
    found.sort(key=lambda row: (-row.cost_cents, row.code))
    return CallbackCostReport(since=start.isoformat(), until=end.isoformat(), rows=found)
