"""What each kind of job leaves, once the parts and the hours are paid for.

The margin reports answer the question per contract and per customer, which is
what the person holding the relationship asks. A manager deciding what work to
chase asks the same question about the kind of work: a callout at a critical
priority and a planned inspection are not the same business, and a book that
only ever looks at them together cannot see that one of them is being given
away.

Each job's figures come from ``job_cost``, the same reading the job page and the
loss report use, so a job that looks profitable here does not look like a loss
somewhere else.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import Window, day_of
from fieldmark.money import divide_rounded

PRIORITY_ORDER = {"critical": 0, "high": 1, "normal": 2, "low": 3}


@dataclass(frozen=True)
class JobMixLine:
    """One kind of job at one priority, and what the window's work left."""

    kind: str
    priority: str
    jobs: int
    parts_cost_cents: int
    labour_value_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    average_margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and the average as fields, so the JSON carries them."""
        margin = self.billed_cents - self.parts_cost_cents - self.labour_value_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self, "average_margin_cents", 0 if self.jobs == 0 else divide_rounded(margin, self.jobs)
        )


@dataclass(frozen=True)
class JobMixReport:
    """Every kind of closed job in the window, the one that left most at the top."""

    since: str
    until: str
    rows: list[JobMixLine] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Closed jobs in the window."""
        return sum(row.jobs for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What those jobs billed."""
        return sum(row.billed_cents for row in self.rows)

    @property
    def margin_cents(self) -> int:
        """What was left after parts and labour."""
        return sum(row.margin_cents for row in self.rows)

    @property
    def margin_bp(self) -> int:
        """The margin as a share of what was billed, in basis points."""
        if self.billed_cents == 0:
            return 0
        return divide_rounded(10_000 * self.margin_cents, self.billed_cents)


def job_mix(store: Store, *, window: Window) -> JobMixReport:
    """Group the window's closed jobs by kind and priority, and cost each group.

    Only closed work is counted: an open job has no final parts or hours yet, and
    putting it in the average would drag every figure towards zero for reasons
    that have nothing to do with the work.
    """
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.workorders import WorkOrderRepository

    gathered: dict[tuple[str, str], dict[str, int]] = {}
    for order in WorkOrderRepository(store).list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        costed = job_cost(store, order.id)
        bucket = gathered.setdefault(
            (order.kind, order.priority),
            {"jobs": 0, "parts": 0, "labour": 0, "billed": 0},
        )
        bucket["jobs"] += 1
        bucket["parts"] += costed.parts_cost_cents
        bucket["labour"] += costed.labour_value_cents
        bucket["billed"] += costed.billed_cents
    rows = [
        JobMixLine(
            kind=kind,
            priority=priority,
            jobs=bucket["jobs"],
            parts_cost_cents=bucket["parts"],
            labour_value_cents=bucket["labour"],
            billed_cents=bucket["billed"],
        )
        for (kind, priority), bucket in gathered.items()
    ]
    rows.sort(key=lambda row: (-row.margin_cents, row.kind, PRIORITY_ORDER.get(row.priority, 9)))
    return JobMixReport(since=window.since, until=window.until, rows=rows)


@dataclass(frozen=True)
class CustomerMixLine:
    """One account's closed work in the window, and what it left."""

    customer_code: str
    jobs: int
    parts_cost_cents: int
    labour_value_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    average_margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and the average as fields, so the JSON carries them."""
        margin = self.billed_cents - self.parts_cost_cents - self.labour_value_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self, "average_margin_cents", 0 if self.jobs == 0 else divide_rounded(margin, self.jobs)
        )


def job_mix_by_customer(store: Store, *, window: Window) -> list[CustomerMixLine]:
    """The window's closed jobs gathered under the account that paid for them.

    The kind view says what sort of work pays and the account view says who
    does. A book can be healthy on both and still be carried by one name that
    would take its work elsewhere for a cheaper hour, which is the thing worth
    knowing before the renewal letter goes out. The figures are the same
    ``job_cost`` reading the kind view uses, on the same closed jobs in the same
    window, so the two views add up to each other.
    """
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.workorders import WorkOrderRepository

    codes = {row.id: row.code for row in CustomerRepository(store).list_all()}
    gathered: dict[str, dict[str, int]] = {}
    for order in WorkOrderRepository(store).list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        costed = job_cost(store, order.id)
        code = codes.get(order.customer_id, order.customer_id)
        bucket = gathered.setdefault(code, {"jobs": 0, "parts": 0, "labour": 0, "billed": 0})
        bucket["jobs"] += 1
        bucket["parts"] += costed.parts_cost_cents
        bucket["labour"] += costed.labour_value_cents
        bucket["billed"] += costed.billed_cents
    rows = [
        CustomerMixLine(
            customer_code=code,
            jobs=bucket["jobs"],
            parts_cost_cents=bucket["parts"],
            labour_value_cents=bucket["labour"],
            billed_cents=bucket["billed"],
        )
        for code, bucket in gathered.items()
    ]
    rows.sort(key=lambda row: (-row.margin_cents, row.customer_code))
    return rows


@dataclass(frozen=True)
class PriorityMixLine:
    """One priority's closed work in the window, and what it left."""

    priority: str
    jobs: int
    parts_cost_cents: int
    labour_value_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    average_margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and the average as fields, so the JSON carries them."""
        margin = self.billed_cents - self.parts_cost_cents - self.labour_value_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self, "average_margin_cents", 0 if self.jobs == 0 else divide_rounded(margin, self.jobs)
        )


def job_mix_by_priority(report: JobMixReport) -> list[PriorityMixLine]:
    """The window's closed jobs gathered under the promise each one carried.

    The kind view says what sort of work pays. The promise view says whether the
    urgent work pays: a book that makes its margin on callouts at a critical
    priority is one that charges for being woken up, and one that loses money
    there is paying for the privilege. The rows are the report's own, added up
    rather than costed again, so the priorities add back to it.
    """
    gathered: dict[str, list[JobMixLine]] = {}
    for row in report.rows:
        gathered.setdefault(row.priority, []).append(row)
    lines = [
        PriorityMixLine(
            priority=priority,
            jobs=sum(row.jobs for row in rows),
            parts_cost_cents=sum(row.parts_cost_cents for row in rows),
            labour_value_cents=sum(row.labour_value_cents for row in rows),
            billed_cents=sum(row.billed_cents for row in rows),
        )
        for priority, rows in gathered.items()
    ]
    lines.sort(key=lambda row: (PRIORITY_ORDER.get(row.priority, 9), row.priority))
    return lines


@dataclass(frozen=True)
class MonthMix:
    """One month's closed work: what it billed, what it cost and what it left."""

    month: str
    jobs: int
    parts_cost_cents: int
    labour_value_cents: int
    billed_cents: int
    margin_cents: int = field(init=False)
    average_margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and the average as fields, so the JSON carries them."""
        margin = self.billed_cents - self.parts_cost_cents - self.labour_value_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "average_margin_cents",
            0 if self.jobs == 0 else divide_rounded(margin, self.jobs),
        )


def job_mix_by_month(store: Store, *, window: Window) -> list[MonthMix]:
    """Gather the closed work under the month it closed, oldest month first.

    The kind and priority views say which work pays and which does not. The
    month says whether the book is getting better or worse: a month that billed
    the same as the last and left less is a price list losing ground to parts,
    and a per-kind row shows the same average in both months. Only closed work
    counts, as in the mix page, and every closed job lands in one month.
    """
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.workorders import WorkOrderRepository

    gathered: dict[str, dict[str, int]] = {}
    for order in WorkOrderRepository(store).list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        costed = job_cost(store, order.id)
        bucket = gathered.setdefault(
            closed_on[:7], {"jobs": 0, "parts": 0, "labour": 0, "billed": 0}
        )
        bucket["jobs"] += 1
        bucket["parts"] += costed.parts_cost_cents
        bucket["labour"] += costed.labour_value_cents
        bucket["billed"] += costed.billed_cents
    rows = [
        MonthMix(
            month=month,
            jobs=bucket["jobs"],
            parts_cost_cents=bucket["parts"],
            labour_value_cents=bucket["labour"],
            billed_cents=bucket["billed"],
        )
        for month, bucket in gathered.items()
    ]
    rows.sort(key=lambda row: row.month)
    return rows
