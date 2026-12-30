"""What each technician's work billed, and what it cost to do.

The job page says what one job earned, the contract margin says what a customer
left, and neither answers the question a service manager asks about a person:
whose work pays for itself. The billed money belongs to the job rather than to
the hands, so it is shared across the technicians who did it in proportion to
the labour they booked: a two-person job split three hours to one is billed
three parts to one. The allocation is stated rather than hidden, because a
figure split by a rule is only as good as the rule.

Every job's figures come from ``job_cost``, the same reading the job page uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import Window, day_of
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class TechnicianMargin:
    """One technician's share of the window's closed work."""

    code: str
    name: str
    jobs: int
    minutes: int
    labour_value_cents: int
    parts_cost_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    margin_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and its share as fields, so the JSON carries them."""
        margin = self.billed_cents - self.parts_cost_cents - self.labour_value_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "margin_bp",
            0 if self.billed_cents == 0 else divide_rounded(10_000 * margin, self.billed_cents),
        )


@dataclass(frozen=True)
class TechnicianMarginReport:
    """Every technician who worked on closed work, the best margin first."""

    since: str
    until: str
    rows: list[TechnicianMargin] = field(default_factory=list)

    @property
    def billed_cents(self) -> int:
        """What the allocated work billed."""
        return sum(row.billed_cents for row in self.rows)

    @property
    def margin_cents(self) -> int:
        """What was left of it."""
        return sum(row.margin_cents for row in self.rows)

    @property
    def margin_bp(self) -> int:
        """The team's margin as a share of the allocation, in basis points."""
        if self.billed_cents == 0:
            return 0
        return divide_rounded(10_000 * self.margin_cents, self.billed_cents)


def job_margin_by_technician(store: Store, *, window: Window) -> TechnicianMarginReport:
    """Share each closed job's money across the technicians who booked time on it.

    A job with no labour on it is left out of the split: there is no share to give
    anybody, and inventing one would credit work to whoever happened to be first
    in the table. ``check`` already names those jobs.
    """
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.workorders import WorkOrderRepository

    gathered: dict[str, dict[str, int | str]] = {}
    for order in WorkOrderRepository(store).list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        shares = store.query_all(
            "SELECT t.code AS code, t.name AS name, sum(l.minutes) AS minutes,"
            " sum(l.minutes * l.rate_cents) / 60 AS value"
            " FROM work_order_labour l JOIN technicians t ON t.id = l.technician_id"
            " WHERE l.work_order_id = ? GROUP BY t.id, t.code, t.name",
            (order.id,),
        )
        total_minutes = sum(row.integer("minutes") for row in shares)
        if total_minutes == 0:
            continue
        costed = job_cost(store, order.id)
        for row in shares:
            code = row.text("code")
            bucket = gathered.setdefault(
                code,
                {
                    "name": row.text("name"),
                    "jobs": 0,
                    "minutes": 0,
                    "labour": 0,
                    "parts": 0,
                    "billed": 0,
                },
            )
            minutes = row.integer("minutes")
            jobs = _number(bucket, "jobs")
            spent = _number(bucket, "labour")
            parts = _number(bucket, "parts")
            billed = _number(bucket, "billed")
            bucket["jobs"] = jobs + 1
            bucket["minutes"] = _number(bucket, "minutes") + minutes
            bucket["labour"] = spent + row.integer("value")
            bucket["parts"] = parts + divide_rounded(
                costed.parts_cost_cents * minutes, total_minutes
            )
            bucket["billed"] = billed + divide_rounded(costed.billed_cents * minutes, total_minutes)
    rows = [
        TechnicianMargin(
            code=code,
            name=str(bucket["name"]),
            jobs=_number(bucket, "jobs"),
            minutes=_number(bucket, "minutes"),
            labour_value_cents=_number(bucket, "labour"),
            parts_cost_cents=_number(bucket, "parts"),
            billed_cents=_number(bucket, "billed"),
        )
        for code, bucket in gathered.items()
    ]
    rows.sort(key=lambda row: (-row.margin_cents, row.code))
    return TechnicianMarginReport(since=window.since, until=window.until, rows=rows)


def _number(bucket: dict[str, int | str], key: str) -> int:
    """One running figure out of the bucket, which holds a name beside the numbers."""
    value = bucket[key]
    return value if isinstance(value, int) else 0


#: Where a band of margin share ends, in basis points of what the work billed.
MARGIN_BANDS: tuple[tuple[int, str], ...] = (
    (-100_000, "under water"),
    (999, "under a tenth"),
    (2499, "a tenth to a quarter"),
    (3999, "a quarter to two fifths"),
    (100_000, "two fifths and over"),
)


def margin_band(margin_bp: int) -> str:
    """The band a technician's margin share falls in."""
    for edge, label in MARGIN_BANDS:
        if margin_bp <= edge:
            return label
    return MARGIN_BANDS[-1][1]


@dataclass(frozen=True)
class MarginBandTotal:
    """One band of margin share, the people in it and what they billed."""

    band: str
    people: int
    jobs: int
    billed_cents: int
    margin_cents: int


def job_margin_by_band(report: TechnicianMarginReport) -> list[MarginBandTotal]:
    """Gather the technicians by the margin they keep, thinnest first.

    The list ranks people, which is a conversation; the bands answer whether the
    team as a whole sells work at a margin worth having. A shop where everybody
    sits in the thin band is a pricing problem, not six conversations, and the
    ranking cannot tell the two apart. Every technician on the report lands in
    exactly one band, so the bands add up to it.
    """
    order = {label: rank for rank, (_, label) in enumerate(MARGIN_BANDS)}
    gathered: dict[str, list[TechnicianMargin]] = {}
    for row in report.rows:
        gathered.setdefault(margin_band(row.margin_bp), []).append(row)
    bands = [
        MarginBandTotal(
            band=band,
            people=len(rows),
            jobs=sum(row.jobs for row in rows),
            billed_cents=sum(row.billed_cents for row in rows),
            margin_cents=sum(row.margin_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))
