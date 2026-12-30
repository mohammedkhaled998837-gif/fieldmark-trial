"""How often a closed job had to come back.

A job that is closed and then reopened is a fix that did not hold, and the audit
trail already records every one of them. This reads those records against the
jobs closed in the same window, so the share of work that stuck is a number
rather than a feeling. Technicians are read from the labour on the job, because
that is who actually did the work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds, instants
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class FixRow:
    """One technician's closing record over the window."""

    technician_id: str
    code: str
    name: str
    closed: int
    reopened: int

    @property
    def stuck_bp(self) -> int:
        """Share of closed jobs that stayed closed, in basis points."""
        if self.closed == 0:
            return 0
        return round(10000 * (self.closed - self.reopened) / self.closed)


@dataclass(frozen=True)
class StuckBand:
    """One band of work that held, the people in it and the jobs it covers."""

    band: str
    people: int
    closed: int
    reopened: int
    stuck_bp: int


STUCK_BANDS = (
    ("under 90%", 0, 8999),
    ("90 to 95%", 9000, 9499),
    ("95 to 99%", 9500, 9899),
    ("99% and up", 9900, 10000),
)


def _stuck_band(stuck_bp: int) -> str:
    """Which band a share of work that held falls in."""
    for name, low, high in STUCK_BANDS:
        if low <= stuck_bp <= high:
            return name
    return "99% and up"


def fixes_by_band(report: FixReport) -> list[StuckBand]:
    """Gather the technicians by the share of their closures that held, worst first.

    A name per row is a conversation with one person. The bands say how much of
    the closing record is solid, which is the difference between one bad week and
    a habit of closing work before it is finished.
    """
    order = {name: index for index, (name, _, _) in enumerate(STUCK_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _stuck_band(row.stuck_bp)
        seen = gathered.setdefault(band, {"people": 0, "closed": 0, "reopened": 0})
        seen["people"] += 1
        seen["closed"] += row.closed
        seen["reopened"] += row.reopened
    bands = [
        StuckBand(
            band=name,
            people=counts["people"],
            closed=counts["closed"],
            reopened=counts["reopened"],
            stuck_bp=(
                0
                if counts["closed"] == 0
                else round(10000 * (counts["closed"] - counts["reopened"]) / counts["closed"])
            ),
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class FixReport:
    """Every technician who closed work in the window, worst record first."""

    since: str
    until: str
    rows: list[FixRow] = field(default_factory=list)

    @property
    def closed(self) -> int:
        """Jobs closed in the window."""
        return sum(row.closed for row in self.rows)

    @property
    def reopened(self) -> int:
        """Jobs from that set that came back."""
        return sum(row.reopened for row in self.rows)

    @property
    def stuck_bp(self) -> int:
        """Share of the window's closures that stayed closed."""
        if self.closed == 0:
            return 0
        return round(10000 * (self.closed - self.reopened) / self.closed)


def fix_report(store: Store, *, days: int = 90, until: date | None = None) -> FixReport:
    """First-time-fix record per technician inside the window."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "WITH closed AS ("
        " SELECT l.technician_id AS technician_id, count(DISTINCT a.entity_id) AS jobs"
        " FROM audit_log a JOIN work_order_labour l ON l.work_order_id = a.entity_id"
        " WHERE a.action = 'work_order.completed'"
        " AND a.recorded_at >= ? AND a.recorded_at < ?"
        " GROUP BY l.technician_id),"
        " back AS ("
        " SELECT l.technician_id AS technician_id, count(DISTINCT a.entity_id) AS jobs"
        " FROM audit_log a JOIN work_order_labour l ON l.work_order_id = a.entity_id"
        " WHERE a.action = 'work_order.reopened'"
        " AND a.recorded_at >= ? AND a.recorded_at < ?"
        " GROUP BY l.technician_id)"
        " SELECT t.id AS technician_id, t.code AS code, t.name AS name,"
        " coalesce(c.jobs, 0) AS closed, coalesce(b.jobs, 0) AS reopened"
        " FROM technicians t"
        " LEFT JOIN closed c ON c.technician_id = t.id"
        " LEFT JOIN back b ON b.technician_id = t.id"
        " WHERE coalesce(c.jobs, 0) > 0 OR coalesce(b.jobs, 0) > 0",
        (
            f"{start.isoformat()}T00:00:00",
            f"{(end + timedelta(days=1)).isoformat()}T00:00:00",
            f"{start.isoformat()}T00:00:00",
            f"{(end + timedelta(days=1)).isoformat()}T00:00:00",
        ),
    )
    report = FixReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            FixRow(
                technician_id=row.text("technician_id"),
                code=row.text("code"),
                name=row.text("name"),
                closed=row.integer("closed"),
                reopened=row.integer("reopened"),
            )
            for row in rows
        ],
    )
    report.rows.sort(key=lambda row: (row.stuck_bp, -row.reopened, row.code))
    return report


@dataclass(frozen=True)
class MonthFixes:
    """One month of closures: how many held, and how many came back."""

    month: str
    closed: int
    reopened: int
    stuck_bp: int


def fixes_by_month(store: Store, *, days: int = 180, until: date | None = None) -> list[MonthFixes]:
    """Gather the closures under the month the job was closed, newest month first.

    A technician's record is a conversation about a person. The month view is
    the record of the work: a month where a fifth of the closures came back is a
    month whose fixes did not hold, and that is a training question or a parts
    one, and neither is visible in a per-person page. Every closure lands in
    exactly one month, and a reopen counts in the month of its closure.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "WITH closed AS ("
        " SELECT a.recorded_at AS recorded_at, a.entity_id AS job"
        " FROM audit_log a WHERE a.action = 'work_order.completed'"
        " AND a.recorded_at >= ? AND a.recorded_at < ?),"
        " back AS (SELECT DISTINCT a.entity_id AS job FROM audit_log a"
        " WHERE a.action = 'work_order.reopened')"
        " SELECT c.recorded_at AS recorded_at, c.job AS job,"
        " CASE WHEN b.job IS NOT NULL THEN 1 ELSE 0 END AS came_back"
        " FROM closed c LEFT JOIN back b ON b.job = c.job",
        instants(store, start, end),
    )
    closed: dict[str, set[str]] = {}
    returned: dict[str, set[str]] = {}
    for row in rows:
        # The month is where the work happens: a job closed just after midnight
        # on the first belongs to the month that has just started.
        closed_on = local_day(parse_instant(row.text("recorded_at")), store.zone)
        month = closed_on.strftime("%Y-%m")
        closed.setdefault(month, set()).add(row.text("job"))
        if row.integer("came_back"):
            returned.setdefault(month, set()).add(row.text("job"))
    return [
        MonthFixes(
            month=month,
            closed=len(jobs),
            reopened=len(returned.get(month, set())),
            stuck_bp=(
                0
                if not jobs
                else divide_rounded(
                    10_000 * (len(jobs) - len(returned.get(month, set()))), len(jobs)
                )
            ),
        )
        for month, jobs in sorted(closed.items(), reverse=True)
    ]
