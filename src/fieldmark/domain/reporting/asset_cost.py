"""What each machine billed, and what it cost to keep alive.

The job page says what one visit earned and the contract page says what an
account left; neither answers the question a replacement plan is written from:
which machine is costing more than it brings in. This reads the closed jobs
booked against each machine and adds up both sides with the same rule the job
page uses, so a machine's figure and its jobs' figures cannot disagree.

A machine with no job in the window is left out: it is not cheap, it was simply
not visited, and the warranty and cover pages are the ones that name it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class AssetCost:
    """One machine's jobs in the window, what they billed and what they cost."""

    code: str
    name: str
    site_code: str
    jobs: int
    billed_cents: int
    parts_cost_cents: int
    labour_value_cents: int
    margin_cents: int = field(init=False)
    margin_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and its share as fields, so the JSON carries them."""
        margin = self.billed_cents - self.parts_cost_cents - self.labour_value_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "margin_bp",
            0 if self.billed_cents == 0 else round(10_000 * margin / self.billed_cents),
        )


@dataclass(frozen=True)
class AssetCostReport:
    """Every machine the window touched, the worst margin first."""

    since: str
    until: str
    rows: list[AssetCost] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Jobs counted across the machines listed."""
        return sum(row.jobs for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What those jobs billed."""
        return sum(row.billed_cents for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What they cost in parts and hours."""
        return sum(row.parts_cost_cents + row.labour_value_cents for row in self.rows)

    @property
    def margin_cents(self) -> int:
        """What the machines left between them."""
        return sum(row.margin_cents for row in self.rows)


def asset_costs(store: Store, *, window: Window | None = None) -> AssetCostReport:
    """Add up every closed job booked against a machine, machine by machine."""
    rows = store.query_all(
        "SELECT a.code AS code, a.name AS name, s.code AS site_code,"
        " w.id AS work_order_id"
        " FROM work_orders w JOIN assets a ON a.id = w.asset_id"
        " JOIN sites s ON s.id = a.site_id"
        " WHERE w.asset_id IS NOT NULL"
        " AND (? IS NULL OR (w.reported_at >= ? AND w.reported_at < ?))",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    held: dict[str, list[int]] = {}
    names: dict[str, tuple[str, str]] = {}
    for row in rows:
        code = row.text("code")
        names[code] = (row.text("name"), row.text("site_code"))
        cost = job_cost(store, row.text("work_order_id"))
        counted = held.setdefault(code, [0, 0, 0, 0])
        counted[0] += 1
        counted[1] += cost.billed_cents
        counted[2] += cost.parts_cost_cents
        counted[3] += cost.labour_value_cents
    found = [
        AssetCost(
            code=code,
            name=names[code][0],
            site_code=names[code][1],
            jobs=counted[0],
            billed_cents=counted[1],
            parts_cost_cents=counted[2],
            labour_value_cents=counted[3],
        )
        for code, counted in held.items()
    ]
    found.sort(key=lambda row: (row.margin_cents, row.code))
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return AssetCostReport(since=since, until=until, rows=found)
