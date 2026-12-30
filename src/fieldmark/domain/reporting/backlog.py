"""How old the open work is, in bands a manager can act on.

A backlog of forty jobs is not one fact: forty jobs from yesterday is a busy
week, and forty jobs from last spring is a problem nobody has owned. The bands
are read from the age of each open job, oldest first inside a band.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from fieldmark.clock import parse_instant
from fieldmark.db.store import Store

# Band edges in days, and the label each band carries.
BANDS: tuple[tuple[int, str], ...] = (
    (1, "today"),
    (7, "this week"),
    (30, "this month"),
    (90, "this quarter"),
    (10_000, "older"),
)
CLOSED = ("completed", "invoiced", "cancelled")
#: The states work moves through, in the order it moves through them.
OPEN_ORDER = ("draft", "scheduled", "in_progress", "on_hold")


@dataclass(frozen=True)
class BacklogBand:
    """One age band of the open book."""

    label: str
    jobs: int
    oldest_code: str | None
    oldest_days: int
    critical: int


@dataclass(frozen=True)
class PriorityBacklog:
    """One priority of the open book: how much of it, and how old the oldest is."""

    priority: str
    jobs: int
    oldest_code: str | None
    oldest_days: int


PRIORITY_ORDER = ("critical", "high", "medium", "low")


def backlog_by_priority(store: Store, *, as_of: datetime | None = None) -> list[PriorityBacklog]:
    """Gather the open book under the priority each job carries, worst first.

    The age bands say how old the work is. By priority it says whether the
    promise being broken is the one with a penalty on it, which is the first
    question a supervisor asks on a Monday.
    """
    moment = as_of or store.clock.now()
    rows = store.query_all(
        "SELECT code, priority, reported_at FROM work_orders"
        " WHERE status NOT IN ('completed', 'invoiced', 'cancelled')",
    )
    gathered: dict[str, list[tuple[str, int]]] = {}
    for row in rows:
        age = max(0, (moment - parse_instant(row.text("reported_at"))).days)
        gathered.setdefault(row.text("priority"), []).append((row.text("code"), age))
    order = {name: index for index, name in enumerate(PRIORITY_ORDER)}
    entries = [
        PriorityBacklog(
            priority=priority,
            jobs=len(jobs),
            oldest_code=min(jobs, key=lambda job: (-job[1], job[0]))[0],
            oldest_days=max(age for _, age in jobs),
        )
        for priority, jobs in gathered.items()
    ]
    return sorted(entries, key=lambda item: (order.get(item.priority, 9), item.priority))


@dataclass(frozen=True)
class BacklogReport:
    """The open book split into age bands, youngest band first."""

    as_of: str
    bands: list[BacklogBand] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Everything still open."""
        return sum(band.jobs for band in self.bands)

    @property
    def oldest_days(self) -> int:
        """The age of the oldest job on the book."""
        return max((band.oldest_days for band in self.bands), default=0)


def backlog_report(store: Store, *, as_of: datetime | None = None) -> BacklogReport:
    """Band the open work orders by age."""
    moment = as_of or store.clock.now()
    rows = store.query_all(
        "SELECT code, priority, reported_at FROM work_orders"
        " WHERE status NOT IN ('completed', 'invoiced', 'cancelled')",
    )
    bands: dict[str, list[tuple[str, int, str]]] = {label: [] for _, label in BANDS}
    for row in rows:
        age = max(0, (moment - parse_instant(row.text("reported_at"))).days)
        bands[_label(age)].append((row.text("code"), age, row.text("priority")))
    return BacklogReport(
        as_of=moment.date().isoformat(),
        bands=[_band(label, bands[label]) for _, label in BANDS],
    )


def _label(age_days: int) -> str:
    """The band an age falls in."""
    for edge, label in BANDS:
        if age_days <= edge:
            return label
    return BANDS[-1][1]


def _band(label: str, jobs: list[tuple[str, int, str]]) -> BacklogBand:
    """Turn one band's jobs into its summary line."""
    oldest = min(jobs, key=lambda job: (-job[1], job[0])) if jobs else None
    return BacklogBand(
        label=label,
        jobs=len(jobs),
        oldest_code=oldest[0] if oldest else None,
        oldest_days=oldest[1] if oldest else 0,
        critical=sum(1 for job in jobs if job[2] == "critical"),
    )


@dataclass(frozen=True)
class StatusBacklog:
    """One state of the open book: how much of it, and how old the oldest is."""

    status: str
    jobs: int
    oldest_code: str | None
    oldest_days: int
    critical: int


def backlog_by_status(store: Store, *, as_of: datetime | None = None) -> list[StatusBacklog]:
    """Gather the open book under the state each job is sitting in, worst first.

    Age says how long the work has waited and priority says how much it matters;
    the state says whose turn it is. A book of forty jobs all waiting on a
    customer's answer is a chasing problem, and the same forty waiting on a part
    is a buying problem, which is a different person's morning. The states come
    in the order work moves through them, so the top of the table is always the
    work that has not started.
    """
    moment = as_of or store.clock.now()
    rows = store.query_all(
        "SELECT code, status, priority, reported_at FROM work_orders"
        " WHERE status NOT IN (?, ?, ?) ORDER BY reported_at",
        CLOSED,
    )
    gathered: dict[str, list[tuple[str, str, int]]] = {}
    for row in rows:
        reported = parse_instant(row.text("reported_at"))
        days = max(0, (moment - reported).days)
        gathered.setdefault(row.text("status"), []).append(
            (row.text("code"), row.text("priority"), days)
        )
    order = {status: rank for rank, status in enumerate(OPEN_ORDER)}
    states = [
        StatusBacklog(
            status=status,
            jobs=len(jobs),
            oldest_code=min(jobs, key=lambda job: -job[2])[0] if jobs else None,
            oldest_days=max(job[2] for job in jobs) if jobs else 0,
            critical=sum(1 for job in jobs if job[1] in {"critical", "high"}),
        )
        for status, jobs in gathered.items()
    ]
    states.sort(key=lambda row: (order.get(row.status, 99), row.status))
    return states


@dataclass(frozen=True)
class MonthBacklog:
    """One month of intake, and how much of it is still open."""

    month: str
    jobs: int
    open_jobs: int
    oldest_days: int
    critical: int


def backlog_by_month(store: Store, *, as_of: datetime | None = None) -> list[MonthBacklog]:
    """Gather the book by the month the work came in, newest month first.

    The bands say how old what is open has got. By month it says whether the book
    is filling up: a month that took in forty jobs and closed thirty-eight is a
    team keeping up, and one that took in forty and closed twenty is a month that
    will be carried into the next one. Every job in the window lands in exactly
    one month, open or not, so the months add up to the book.
    """
    moment = as_of or store.clock.now()
    rows = store.query_all(
        "SELECT status, priority, reported_at FROM work_orders"
        " WHERE reported_at IS NOT NULL ORDER BY reported_at",
        (),
    )
    gathered: dict[str, dict[str, int]] = {}
    for row in rows:
        month = row.text("reported_at")[:7]
        days = max(0, (moment - parse_instant(row.text("reported_at"))).days)
        bucket = gathered.setdefault(month, {"jobs": 0, "open": 0, "oldest": 0, "critical": 0})
        bucket["jobs"] += 1
        if row.text("status") in CLOSED:
            continue
        bucket["open"] += 1
        bucket["oldest"] = max(bucket["oldest"], days)
        if row.text("priority") in {"critical", "high"}:
            bucket["critical"] += 1
    months = [
        MonthBacklog(
            month=month,
            jobs=bucket["jobs"],
            open_jobs=bucket["open"],
            oldest_days=bucket["oldest"],
            critical=bucket["critical"],
        )
        for month, bucket in gathered.items()
    ]
    months.sort(key=lambda row: row.month, reverse=True)
    return months
