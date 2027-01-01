"""Match each part to its own sale and shelf movements, on their posting days."""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class PartMargin:
    """One part's issues in the window, what they cost and what they earned."""

    sku: str
    name: str
    issued: int
    jobs: int
    cost_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    markup_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and its share as fields, so the JSON carries them."""
        margin = self.billed_cents - self.cost_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "markup_bp",
            0 if self.cost_cents == 0 else round(10_000 * margin / self.cost_cents),
        )


@dataclass(frozen=True)
class PartMarginReport:
    """Every part that left the shelf for a job, the thinnest markup first."""

    since: str
    until: str
    rows: list[PartMargin] = field(default_factory=list)

    @property
    def issued(self) -> int:
        """Units issued across the parts listed."""
        return sum(row.issued for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What those units cost."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What the jobs they went to billed for parts."""
        return sum(row.billed_cents for row in self.rows)


@dataclass(frozen=True)
class _Issue:
    """One part's issues to one job in the window."""

    sku: str
    name: str
    job: str
    issued: int
    cost_cents: int


def _issues(store: Store, window: Window | None) -> list[_Issue]:
    """Every part issued to a job in the window, with what it cost there."""
    rows = store.query_all(
        "SELECT p.sku AS sku, p.name AS name, m.work_order_id AS work_order_id,"
        " sum((-m.quantity)) AS issued, sum((-m.quantity) * m.unit_cost_cents) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.kind IN ('issue','return') AND m.work_order_id IS NOT NULL"
        " AND (? IS NULL OR (m.recorded_at >= ? AND m.recorded_at < ?))"
        " GROUP BY p.id, m.work_order_id",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    return [
        _Issue(
            sku=row.text("sku"),
            name=row.text("name"),
            job=row.text("work_order_id"),
            issued=row.integer("issued"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]


def part_margins(store: Store, *, window: Window | None = None) -> PartMarginReport:
    """Read charges separately. A withdrawal can occur with no shelf movement."""
    issues = _issues(store, window)
    earned: dict[str, list[int]] = {}
    jobs: set[tuple[str, str]] = set()
    names = {}
    for issue in issues:
        held = earned.setdefault(issue.sku, [0, 0, 0, 0])
        held[0] += issue.issued
        held[2] += issue.cost_cents
        jobs.add((issue.sku, issue.job))
        names[issue.sku] = issue.name
    rows = store.query_all(
        """SELECT p.sku,p.name,l.work_order_id,sum(l.amount_cents) AS billed
           FROM charge_lines l JOIN parts p ON instr(l.description,p.sku || ' ')=1
           WHERE l.kind='parts' AND l.work_order_id IS NOT NULL
           AND (? IS NULL OR l.issued_on BETWEEN ? AND ?) GROUP BY p.id,l.work_order_id""",
        (window.since, window.since, window.until) if window else (None, None, None),
    )
    for row in rows:
        sku = row.text("sku")
        jobs.add((sku, row.text("work_order_id")))
        names[sku] = row.text("name")
        held = earned.setdefault(sku, [0, 0, 0, 0])
        held[3] += row.integer("billed")
    for sku, _ in jobs:
        earned[sku][1] += 1
    found = [
        PartMargin(
            sku=sku,
            name=names[sku],
            issued=held[0],
            jobs=held[1],
            cost_cents=held[2],
            billed_cents=held[3],
        )
        for sku, held in earned.items()
    ]
    found.sort(key=lambda row: (row.markup_bp, row.sku))
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return PartMarginReport(since=since, until=until, rows=found)
