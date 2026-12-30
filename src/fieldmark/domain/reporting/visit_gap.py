"""How long a contract goes between visits, and how long it has been quiet.

A contract is paid for the visits it is meant to bring, and the renewal meeting
turns on whether it brought them. The cover page says how much of the estate the
window's work reached and the plan page measures the visits that were promised;
neither says how the visits were spaced. Two visits in one week and nothing for
eleven months is a contract the customer is paying for and not seeing.

The gaps are read off the days the jobs under the contract were closed, so a
visit is a job that finished. The quiet run is measured from the last of them to
the last day of the window.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class VisitGap:
    """One contract's visits in the window and the spacing between them."""

    code: str
    customer_code: str
    visits: int
    last_visit: str
    quiet_days: int
    average_gap_days: int
    longest_gap_days: int


@dataclass(frozen=True)
class VisitGapReport:
    """Every contract that was visited in the window, quietest first."""

    since: str
    until: str
    rows: list[VisitGap] = field(default_factory=list)

    @property
    def visits(self) -> int:
        """Visits counted across the contracts listed."""
        return sum(row.visits for row in self.rows)


def _gaps(days: list[date]) -> list[int]:
    """The days between one visit and the next, oldest first."""
    return [(later - earlier).days for earlier, later in itertools.pairwise(days)]


def visit_gaps(store: Store, *, window: Window | None = None) -> VisitGapReport:
    """Read each contract's closed visits and measure how they were spaced."""
    rows = store.query_all(
        "SELECT c.code AS code, cu.code AS customer_code,"
        " substr(w.completed_at, 1, 10) AS closed_on"
        " FROM work_orders w"
        " JOIN service_contracts c ON c.id = w.contract_id"
        " JOIN customers cu ON cu.id = c.customer_id"
        " WHERE w.contract_id IS NOT NULL AND w.completed_at IS NOT NULL"
        " AND (? IS NULL OR (w.completed_at >= ? AND w.completed_at < ?))"
        " ORDER BY c.code, closed_on",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    closed: dict[str, list[date]] = {}
    customers: dict[str, str] = {}
    for row in rows:
        code = row.text("code")
        customers[code] = row.text("customer_code")
        closed.setdefault(code, []).append(date.fromisoformat(row.text("closed_on")))
    last_day = window.end if window is not None else local_day(store.clock.now(), store.zone)
    found = []
    for code, days in closed.items():
        gaps = _gaps(days)
        quiet = (last_day - days[-1]).days
        found.append(
            VisitGap(
                code=code,
                customer_code=customers[code],
                visits=len(days),
                last_visit=days[-1].isoformat(),
                quiet_days=quiet,
                average_gap_days=divide_rounded(sum(gaps), len(gaps)) if gaps else 0,
                longest_gap_days=max(gaps) if gaps else 0,
            )
        )
    found.sort(key=lambda row: (-row.quiet_days, row.code))
    since = window.since if window is not None else ""
    until = window.until if window is not None else last_day.isoformat()
    return VisitGapReport(since=since, until=until, rows=found)
