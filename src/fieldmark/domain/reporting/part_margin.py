"""What each part actually earned on the jobs it was issued to.

The price list says what a part is meant to sell for and the receipt says what
it cost; neither says what happened when one left the shelf. This reads the
issues in the window, costs them at the price they carried when they moved, and
sets against them the parts money the jobs they went to were billed.

A job's parts line is one figure for however many parts it used, so it is split
across those parts in proportion to what they cost, the same way the technician
page splits a job's money across the hands. A part issued to a job that was
never billed carries its cost and no money, which is the honest reading: that
is what the shelf gave away.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.reporting.window import Window, instants
from fieldmark.domain.sql import fill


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
        " sum(abs(m.quantity)) AS issued, sum(abs(m.quantity) * m.unit_cost_cents) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.kind = 'issue' AND m.work_order_id IS NOT NULL"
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


def _billed_parts(store: Store) -> dict[str, int]:
    """What each job was billed for parts, on the bills that still stand."""
    rows = store.query_all(
        fill(
            "SELECT l.work_order_id AS work_order_id, sum(l.amount_cents) AS billed"
            " FROM invoice_lines l JOIN invoices i ON i.id = l.invoice_id"
            " WHERE l.kind = 'parts' AND l.work_order_id IS NOT NULL"
            " AND {not_void} GROUP BY l.work_order_id",
            not_void=not_void_sql("i"),
        )
    )
    return {row.text("work_order_id"): row.integer("billed") for row in rows}


def part_margins(store: Store, *, window: Window | None = None) -> PartMarginReport:
    """Read the shelf traffic and the parts money it earned, part by part."""
    issues = _issues(store, window)
    billed = _billed_parts(store)
    cost_by_job: dict[str, int] = {}
    for issue in issues:
        cost_by_job[issue.job] = cost_by_job.get(issue.job, 0) + issue.cost_cents
    earned: dict[str, list[int]] = {}
    for issue in issues:
        cost = issue.cost_cents
        whole = cost_by_job[issue.job]
        share = 0 if whole == 0 else billed.get(issue.job, 0) * cost // whole
        held = earned.setdefault(issue.sku, [0, 0, 0, 0])
        held[0] += issue.issued
        held[1] += 1
        held[2] += cost
        held[3] += share
    names = {issue.sku: issue.name for issue in issues}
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
