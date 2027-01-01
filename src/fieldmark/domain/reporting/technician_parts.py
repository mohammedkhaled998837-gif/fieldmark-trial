"""What the parts each technician fitted cost the trade.

The parts page says what left the shelf and the technician page says what their
hours cost. Neither says which pair of hands is burning the shelf, and that is
the number a training conversation or a tooling decision starts from: a
technician whose jobs take twice the parts of the team's is either finding more
wrong or replacing more than they need to.

A part belongs to the job rather than to the hands, so it is put against the
technician who booked the most hours on that job. The allocation is stated
rather than hidden, because a figure split by a rule is only as good as the
rule.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class TechnicianParts:
    """One technician's jobs in the window and the parts they took."""

    code: str
    name: str
    jobs: int
    minutes: int
    parts_cost_cents: int
    parts_per_job_cents: int


@dataclass(frozen=True)
class TechnicianPartsReport:
    """Every technician whose jobs took parts, the dearest per job first."""

    since: str
    until: str
    rows: list[TechnicianParts] = field(default_factory=list)

    @property
    def parts_cost_cents(self) -> int:
        """What the parts on those jobs cost."""
        return sum(row.parts_cost_cents for row in self.rows)

    @property
    def jobs(self) -> int:
        """Jobs counted across the technicians listed."""
        return sum(row.jobs for row in self.rows)


def technician_parts(store: Store, *, window: Window | None = None) -> TechnicianPartsReport:
    """Read the shelf traffic and put each job's parts against its lead hand."""
    rows = store.query_all(
        "SELECT t.code AS code, t.name AS name, w.id AS work_order_id,"
        " sum(l.minutes) AS minutes,"
        " coalesce((SELECT sum((-m.quantity) * m.unit_cost_cents) FROM stock_moves m"
        "  WHERE m.work_order_id = w.id AND m.kind IN ('issue','return')), 0) AS parts"
        " FROM work_order_labour l"
        " JOIN technicians t ON t.id = l.technician_id"
        " JOIN work_orders w ON w.id = l.work_order_id"
        " WHERE (? IS NULL OR (w.reported_at >= ? AND w.reported_at < ?))"
        " GROUP BY t.id, t.code, t.name, w.id",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    lead: dict[str, tuple[str, int]] = {}
    for row in rows:
        job = row.text("work_order_id")
        minutes = row.integer("minutes")
        if job not in lead or minutes > lead[job][1]:
            lead[job] = (row.text("code"), minutes)
    parts = {
        row.text("work_order_id"): row.integer("parts")
        for row in store.query_all(
            "SELECT m.work_order_id AS work_order_id,"
            " sum((-m.quantity) * m.unit_cost_cents) AS parts"
            " FROM stock_moves m WHERE m.kind IN ('issue','return') AND m.work_order_id IS NOT NULL"
            " GROUP BY m.work_order_id"
        )
    }
    names: dict[str, str] = {}
    held: dict[str, list[int]] = {}
    for row in rows:
        job = row.text("work_order_id")
        code = row.text("code")
        names[code] = row.text("name")
        held.setdefault(code, [0, 0, 0])
    for job, (code, minutes) in lead.items():
        counted = held.setdefault(code, [0, 0, 0])
        counted[0] += 1
        counted[1] += minutes
        counted[2] += parts.get(job, 0)
    found = [
        TechnicianParts(
            code=code,
            name=names.get(code, code),
            jobs=counted[0],
            minutes=counted[1],
            parts_cost_cents=counted[2],
            parts_per_job_cents=counted[2] // counted[0] if counted[0] else 0,
        )
        for code, counted in held.items()
    ]
    found.sort(key=lambda row: (-row.parts_per_job_cents, row.code))
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return TechnicianPartsReport(since=since, until=until, rows=found)
