"""What a technician's hours cost the trade, against what they billed.

The scorecard values a technician's hours at what was charged and the margin
page shares a job's money across the hands that did it; neither says what the
hours cost. A technician paid more per hour than their work bills is a fact
about the rota and the training plan, and it has to be read off the cost rate
the book already holds rather than guessed from the charge-out rate.

Hours are counted from the labour entries in the window, costed at the
technician's own cost rate, and set against the value of the billable hours on
the same entries. Only time actually booked counts: the rota is a promise and
the entry is what was spent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class TechnicianCost:
    """One technician's hours in the window, what they cost and what they billed."""

    code: str
    name: str
    minutes: int
    cost_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    margin_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and its share as fields, so the JSON carries them."""
        margin = self.billed_cents - self.cost_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "margin_bp",
            0 if self.billed_cents == 0 else round(10_000 * margin / self.billed_cents),
        )


@dataclass(frozen=True)
class TechnicianCostReport:
    """Every technician who booked time in the window, thinnest first."""

    since: str
    until: str
    rows: list[TechnicianCost] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        """Hours booked across the technicians listed."""
        return sum(row.minutes for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What those hours cost."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What the billable ones were worth."""
        return sum(row.billed_cents for row in self.rows)


def technician_costs(store: Store, *, window: Window | None = None) -> TechnicianCostReport:
    """Cost every booked hour at the technician's own rate, hour by hour."""
    rows = store.query_all(
        "SELECT t.code AS code, t.name AS name, t.cost_rate_cents AS cost_rate,"
        " sum(l.minutes) AS minutes,"
        " sum(CASE WHEN l.billable = 1 THEN l.minutes * l.rate_cents ELSE 0 END) AS billed"
        " FROM work_order_labour l JOIN technicians t ON t.id = l.technician_id"
        " WHERE (? IS NULL OR (l.started_at >= ? AND l.started_at < ?))"
        " GROUP BY t.id, t.code, t.name, t.cost_rate_cents",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    found = [
        TechnicianCost(
            code=row.text("code"),
            name=row.text("name"),
            minutes=row.integer("minutes"),
            # The entry carries minutes, and the cost rate is per hour.
            cost_cents=row.integer("minutes") * row.integer("cost_rate") // 60,
            # The entry's rate is per hour too, so the product is minutes of it.
            billed_cents=row.integer("billed") // 60,
        )
        for row in rows
    ]
    found.sort(key=lambda row: (row.margin_bp, row.code))
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return TechnicianCostReport(since=since, until=until, rows=found)
