"""Who leaves work that comes back.

The reopen audit trail says which closures were undone on paper, and the
callback page says which machines needed a second visit. Neither answers the
question a service manager asks about a person: of the jobs this technician
closed, how many had to be attended again. A job that came back is a visit the
business paid for twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import instants


@dataclass(frozen=True)
class TechnicianFix:
    """One technician's closures, and how many of them came back."""

    code: str
    name: str
    jobs: int
    came_back: int
    first_time_bp: int


@dataclass(frozen=True)
class FixRateReport:
    """Every technician who closed a job in the window, worst record first."""

    since: str
    until: str
    rows: list[TechnicianFix] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Closures counted, one per technician on the job."""
        return sum(row.jobs for row in self.rows)

    @property
    def came_back(self) -> int:
        """Those of them that were attended again."""
        return sum(row.came_back for row in self.rows)

    @property
    def first_time_bp(self) -> int:
        """The trade's own first-time rate, over the closures counted here."""
        if self.jobs == 0:
            return 0
        return round(10_000 * (self.jobs - self.came_back) / self.jobs)


def first_time_fix(store: Store, *, days: int = 180, until: date | None = None) -> FixRateReport:
    """First-time-fix rate per technician over the jobs they closed.

    A job counts for every technician who booked time on it, because the second
    visit is a fact about the work they did together, and splitting the credit
    would need a share nobody recorded. A job counts as having come back when
    another job names it as the visit it followed up, whichever technician
    attended that second visit: the customer does not care whose van it was.
    """
    if days <= 0:
        raise ValueError("the window has to be some days")
    end = until or local_day(store.clock.now(), store.zone)
    start = end - timedelta(days=days - 1)
    rows = store.query_all(
        "WITH closed AS (SELECT w.id AS job, l.technician_id AS technician_id"
        " FROM work_orders w JOIN work_order_labour l ON l.work_order_id = w.id"
        " WHERE w.completed_at IS NOT NULL"
        " AND w.completed_at >= ? AND w.completed_at < ?"
        " GROUP BY w.id, l.technician_id),"
        " back AS (SELECT DISTINCT follows_up_id AS job FROM work_orders"
        " WHERE follows_up_id IS NOT NULL)"
        " SELECT t.code AS code, t.name AS name, count(*) AS jobs,"
        " count(b.job) AS came_back"
        " FROM closed c JOIN technicians t ON t.id = c.technician_id"
        " LEFT JOIN back b ON b.job = c.job"
        " GROUP BY t.code, t.name ORDER BY t.code",
        instants(store, start, end),
    )
    found = [
        TechnicianFix(
            code=row.text("code"),
            name=row.text("name"),
            jobs=row.integer("jobs"),
            came_back=row.integer("came_back"),
            first_time_bp=(
                0
                if row.integer("jobs") == 0
                else round(
                    10_000 * (row.integer("jobs") - row.integer("came_back")) / row.integer("jobs")
                )
            ),
        )
        for row in rows
    ]
    found.sort(key=lambda row: (row.first_time_bp, -row.jobs, row.code))
    return FixRateReport(since=start.isoformat(), until=end.isoformat(), rows=found)
