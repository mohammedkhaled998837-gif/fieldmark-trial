"""How much time each technician actually put on the book.

A rota says who was meant to be where; this reads the labour entries that were
written afterwards, so it is the record of work done rather than work planned.
Billable minutes are kept apart from the rest, because time given away is the
number a service manager asks about first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import BILLABLE_MINUTES_SQL, LABOUR_VALUE_SQL
from fieldmark.domain.reporting.window import bounds, instants
from fieldmark.domain.sql import fill
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class CrewRow:
    """One technician's labour over the window."""

    technician_id: str
    code: str
    name: str
    visits: int
    jobs: int
    minutes: int
    billable_minutes: int
    value_cents: int


@dataclass(frozen=True)
class CrewReport:
    """Every technician who booked time in the window."""

    since: str
    until: str
    rows: list[CrewRow] = field(default_factory=list)

    @property
    def minutes(self) -> int:
        """All labour booked by the team in the window."""
        return sum(row.minutes for row in self.rows)

    @property
    def value_cents(self) -> int:
        """What that labour was worth at the rates it was booked at."""
        return sum(row.value_cents for row in self.rows)


def crew_report(store: Store, *, days: int = 30, until: date | None = None) -> CrewReport:
    """Labour booked per technician inside the window, busiest first."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        fill(
            "SELECT l.technician_id AS technician_id, t.code AS code, t.name AS name,"
            " count(*) AS visits, count(DISTINCT l.work_order_id) AS jobs,"
            " sum(l.minutes) AS minutes,"
            " coalesce({billable}, 0) AS billable,"
            " coalesce({labour_value}, 0) AS cents"
            " FROM work_order_labour l JOIN technicians t ON t.id = l.technician_id"
            " JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE l.started_at >= ? AND l.started_at < ?"
            " GROUP BY l.technician_id, t.code, t.name"
            " ORDER BY sum(l.minutes) DESC, t.code",
            billable=BILLABLE_MINUTES_SQL,
            labour_value=LABOUR_VALUE_SQL,
        ),
        instants(store, start, end),
    )
    return CrewReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            CrewRow(
                technician_id=row.text("technician_id"),
                code=row.text("code"),
                name=row.text("name"),
                visits=row.integer("visits"),
                jobs=row.integer("jobs"),
                minutes=row.integer("minutes"),
                billable_minutes=row.integer("billable"),
                value_cents=row.integer("cents"),
            )
            for row in rows
        ],
    )


#: Where one band of billable share ends, lowest first, with the label it carries.
CREW_BANDS: tuple[tuple[int, str], ...] = (
    (5000, "under half"),
    (7500, "half to three quarters"),
    (9000, "three quarters to nine tenths"),
    (10_001, "nine tenths and over"),
)


def crew_band(billable_bp: int) -> str:
    """The band a technician's billable share falls in."""
    for edge, label in CREW_BANDS:
        if billable_bp < edge:
            return label
    return CREW_BANDS[-1][1]


@dataclass(frozen=True)
class CrewBandTotal:
    """One band of billable share, and the people whose time lands in it."""

    band: str
    people: int
    minutes: int
    billable_minutes: int
    value_cents: int


def crew_by_band(report: CrewReport) -> list[CrewBandTotal]:
    """The same team, gathered by how much of their time could be billed.

    A total of hours says the team was busy; it cannot say whether they were
    busy on work somebody pays for. The bands answer that at a glance, and the
    people in the lowest one are the conversation a service manager has first.
    Every technician in the report lands in exactly one band, so the bands add
    up to the team they came from.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        share = 0 if row.minutes == 0 else round(10_000 * row.billable_minutes / row.minutes)
        bucket = gathered.setdefault(
            crew_band(share), {"people": 0, "minutes": 0, "billable": 0, "value": 0}
        )
        bucket["people"] += 1
        bucket["minutes"] += row.minutes
        bucket["billable"] += row.billable_minutes
        bucket["value"] += row.value_cents
    rows = [
        CrewBandTotal(
            band=band,
            people=bucket["people"],
            minutes=bucket["minutes"],
            billable_minutes=bucket["billable"],
            value_cents=bucket["value"],
        )
        for band, bucket in gathered.items()
    ]
    order = {label: rank for rank, (_, label) in enumerate(CREW_BANDS)}
    rows.sort(key=lambda row: order.get(row.band, 99))
    return rows


@dataclass(frozen=True)
class MonthLabour:
    """One month of the team's labour: what was booked, what could be billed."""

    month: str
    visits: int
    jobs: int
    minutes: int
    billable_minutes: int
    billable_bp: int
    value_cents: int


def crew_by_month(store: Store, *, days: int = 180, until: date | None = None) -> list[MonthLabour]:
    """Gather the team's labour under the month it was booked, newest month first.

    One line per person says who is busy. The same hours by month say when the
    team was busy and, more usefully, which month's hours could not be billed:
    a month that reads as travel is a month whose rate card was wrong, and no
    per-person row can show it. Every hour lands in exactly one month.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT l.started_at AS started_at, l.work_order_id AS work_order_id,"
        " l.minutes AS minutes, l.rate_cents AS rate_cents,"
        " CASE WHEN l.billable = 1 AND w.status <> 'cancelled' THEN l.minutes ELSE 0 END"
        " AS billable"
        " FROM work_order_labour l JOIN work_orders w ON w.id = l.work_order_id"
        " WHERE l.started_at >= ? AND l.started_at < ?",
        instants(store, start, end),
    )
    totals: dict[str, list[int]] = {}
    jobs: dict[str, set[str]] = {}
    for row in rows:
        # The month is where the hours were worked, so an hour booked just after
        # midnight on the first is the month that has just started.
        worked_on = local_day(parse_instant(row.text("started_at")), store.zone)
        month = worked_on.strftime("%Y-%m")
        counted = totals.setdefault(month, [0, 0, 0, 0])
        counted[0] += 1
        counted[1] += row.integer("minutes")
        counted[2] += row.integer("billable")
        counted[3] += row.integer("minutes") * row.integer("rate_cents")
        jobs.setdefault(month, set()).add(row.text("work_order_id"))
    return [
        MonthLabour(
            month=month,
            visits=counted[0],
            jobs=len(jobs[month]),
            minutes=counted[1],
            billable_minutes=counted[2],
            billable_bp=0 if counted[1] == 0 else divide_rounded(10_000 * counted[2], counted[1]),
            value_cents=counted[3] // 60,
        )
        for month, counted in sorted(totals.items(), reverse=True)
    ]


@dataclass(frozen=True)
class SkillLabour:
    """One skill the trade holds, the people who hold it and the hours they booked."""

    skill: str
    people: int
    visits: int
    minutes: int
    billable_minutes: int
    value_cents: int


def crew_by_skill(store: Store, *, days: int = 30, until: date | None = None) -> list[SkillLabour]:
    """Gather the booked labour under the skill it takes to do the work, busiest first.

    The person view says who is busy. The skill view says whether the busy hours
    are the ones the book can sell: a team with forty free hours and nobody
    holding the ticket has no room at all, and the person page shows the forty
    hours without saying what they are worth. A technician who holds two skills
    is counted under both, because their afternoon can be sold either way, and
    labour booked by somebody with no skill recorded is left out of the skill
    rows rather than filed under a name nobody chose.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        fill(
            "SELECT k.skill AS skill, count(DISTINCT l.technician_id) AS people,"
            " count(*) AS visits, coalesce(sum(l.minutes), 0) AS minutes,"
            " coalesce({billable}, 0) AS billable,"
            " coalesce({labour_value}, 0) AS cents"
            " FROM work_order_labour l"
            " JOIN technician_skills k ON k.technician_id = l.technician_id"
            " JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE l.started_at >= ? AND l.started_at < ?"
            " GROUP BY k.skill ORDER BY sum(l.minutes) DESC, k.skill",
            billable=BILLABLE_MINUTES_SQL,
            labour_value=LABOUR_VALUE_SQL,
        ),
        instants(store, start, end),
    )
    return [
        SkillLabour(
            skill=row.text("skill"),
            people=row.integer("people"),
            visits=row.integer("visits"),
            minutes=row.integer("minutes"),
            billable_minutes=row.integer("billable"),
            value_cents=row.integer("cents"),
        )
        for row in rows
    ]
