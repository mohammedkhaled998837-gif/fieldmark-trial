"""How long finished work waits for its invoice.

The unbilled page names the jobs that have no bill at all. This one is about the
jobs that do have one: the gap between the day the work closed and the day the
invoice went out. A trade that bills a fortnight after the visit is lending the
customer a fortnight of its own money, every month, for nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.reporting.window import instants
from fieldmark.domain.sql import fill
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class MonthLag:
    """One month of closures: how long their bills took and what they were worth."""

    month: str
    jobs: int
    average_days: int
    worst_days: int
    value_cents: int


@dataclass(frozen=True)
class LagReport:
    """Every month that closed a job and billed it, newest month first."""

    since: str
    until: str
    rows: list[MonthLag] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Jobs counted, one per closure that reached an invoice."""
        return sum(row.jobs for row in self.rows)

    @property
    def value_cents(self) -> int:
        """What those jobs were billed for."""
        return sum(row.value_cents for row in self.rows)

    @property
    def average_days(self) -> int:
        """The window's own average lag, weighted by the jobs in each month."""
        if self.jobs == 0:
            return 0
        return round(sum(row.average_days * row.jobs for row in self.rows) / self.jobs)


def billing_lag(store: Store, *, days: int = 365, until: date | None = None) -> LagReport:
    """Days from a job closing to the invoice that billed it, month by month.

    Only jobs that reached an invoice count: the ones that never did are the
    unbilled page's business, and putting them here would make the lag look
    infinite. A job billed on the day it closed counts zero, and a job billed
    before it closed is a credit or a prepayment and is left out, because a
    negative wait is not a wait.
    """
    if days <= 0:
        raise ValueError("the window has to be some days")
    end = until or local_day(store.clock.now(), store.zone)
    start = end - timedelta(days=days - 1)
    rows = store.query_all(
        fill(
            "WITH billed AS (SELECT DISTINCT l.work_order_id AS job,i.id AS invoice_id, "
            "i.issued_on AS issued"
            " FROM invoice_lines l JOIN invoices i ON i.id = l.invoice_id"
            " WHERE l.work_order_id IS NOT NULL AND i.issued_on IS NOT NULL"
            " AND {not_void})"
            " SELECT w.id AS job, w.completed_at AS completed_at, b.issued AS issued,"
            " (SELECT coalesce(sum(l2.amount_cents), 0) FROM invoice_lines l2"
            " WHERE l2.work_order_id = w.id AND l2.invoice_id=b.invoice_id) AS value"
            " FROM billed b JOIN work_orders w ON w.id = b.job"
            " WHERE w.completed_at IS NOT NULL"
            " AND w.completed_at >= ? AND w.completed_at < ?",
            not_void=not_void_sql(),
        ),
        instants(store, start, end),
    )
    totals: dict[str, list[int]] = {}
    for row in rows:
        # Both ends of the wait are read where the work happens, so a job closed
        # just after midnight on the first is not a day late or a month out.
        closed_on = local_day(parse_instant(row.text("completed_at")), store.zone)
        issued_on = date.fromisoformat(row.text("issued"))
        gap = (issued_on - closed_on).days
        if gap < 0:
            continue
        counted = totals.setdefault(closed_on.strftime("%Y-%m"), [0, 0, 0, 0])
        counted[0] += 1
        counted[1] += gap
        counted[2] = max(counted[2], gap)
        counted[3] += row.integer("value")
    rows_out = [
        MonthLag(
            month=month,
            jobs=counted[0],
            average_days=divide_rounded(counted[1], counted[0]),
            worst_days=counted[2],
            value_cents=counted[3],
        )
        for month, counted in sorted(totals.items(), reverse=True)
    ]
    return LagReport(since=start.isoformat(), until=end.isoformat(), rows=rows_out)
