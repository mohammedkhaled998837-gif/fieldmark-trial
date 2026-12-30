"""What the parts on each job came to, and how much of the bill they were.

A job's parts cost is on the job page, one job at a time, and the mix report
averages it by kind. The question a buyer and a manager argue about is narrower:
which jobs are the parts-heavy ones, and how much of what the customer paid went
straight back out to a supplier. A job whose parts are most of the bill earns
less than its margin suggests once the shelf is restocked.

The figures come from ``job_cost``, so a job that looks parts-heavy here is the
same job the loss report calls a loss.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import Window, day_of
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class JobParts:
    """One closed job: what its parts cost against what it billed."""

    code: str
    customer_code: str
    closed_on: str
    parts_cost_cents: int
    parts_charged_cents: int
    billed_cents: int
    parts_share_bp: int = field(init=False)
    markup_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the two shares as fields, so the JSON carries what the table shows."""
        object.__setattr__(
            self,
            "parts_share_bp",
            0
            if self.billed_cents == 0
            else divide_rounded(10_000 * self.parts_charged_cents, self.billed_cents),
        )
        object.__setattr__(
            self,
            "markup_bp",
            0
            if self.parts_cost_cents == 0
            else round(
                10_000 * (self.parts_charged_cents - self.parts_cost_cents) / self.parts_cost_cents
            ),
        )


@dataclass(frozen=True)
class MarkupBand:
    """One band of parts markup, the jobs in it and what they were worth."""

    band: str
    jobs: int
    parts_cost_cents: int
    parts_charged_cents: int
    billed_cents: int


MARKUP_BANDS = (
    ("at or below cost", -100_000, 0),
    ("under a fifth", 1, 1999),
    ("a fifth to a half", 2000, 4999),
    ("half and up", 5000, 100_000),
)


def _markup_band(markup_bp: int) -> str:
    """Which band a markup falls in."""
    for name, low, high in MARKUP_BANDS:
        if low <= markup_bp <= high:
            return name
    return "half and up"


def markup_by_band(report: PartsPerJobReport) -> list[MarkupBand]:
    """Gather the jobs by what the parts were marked up, the thinnest first.

    A job per row says what one call-out cost. The bands say whether the parts
    are carrying the job at all, which is the question behind every price list
    that has not been looked at since the supplier last moved.
    """
    order = {name: index for index, (name, _, _) in enumerate(MARKUP_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _markup_band(row.markup_bp)
        seen = gathered.setdefault(band, {"jobs": 0, "cost": 0, "charged": 0, "billed": 0})
        seen["jobs"] += 1
        seen["cost"] += row.parts_cost_cents
        seen["charged"] += row.parts_charged_cents
        seen["billed"] += row.billed_cents
    bands = [
        MarkupBand(
            band=name,
            jobs=counts["jobs"],
            parts_cost_cents=counts["cost"],
            parts_charged_cents=counts["charged"],
            billed_cents=counts["billed"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class PartsPerJobReport:
    """The window's closed jobs with parts on them, the heaviest first."""

    since: str
    until: str
    rows: list[JobParts] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Jobs in the window that used parts."""
        return len(self.rows)

    @property
    def parts_cost_cents(self) -> int:
        """What those parts cost."""
        return sum(row.parts_cost_cents for row in self.rows)

    @property
    def parts_charged_cents(self) -> int:
        """What the customer was charged for them."""
        return sum(row.parts_charged_cents for row in self.rows)

    @property
    def markup_bp(self) -> int:
        """The markup the book made on parts, in basis points."""
        if self.parts_cost_cents == 0:
            return 0
        return round(
            10_000 * (self.parts_charged_cents - self.parts_cost_cents) / self.parts_cost_cents
        )


def parts_per_job(store: Store, *, window: Window) -> PartsPerJobReport:
    """Read the closed jobs in the window and keep the ones that used parts.

    A job with no parts is left out: it is a labour job, and putting it in a parts
    average would pull every figure down for a reason that is not about parts.
    """
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.workorders import WorkOrderRepository

    customers = {account.id: account.code for account in CustomerRepository(store).list_all()}
    rows = []
    for order in WorkOrderRepository(store).list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        costed = job_cost(store, order.id)
        if costed.parts_cost_cents == 0 and costed.parts_charged_cents == 0:
            continue
        rows.append(
            JobParts(
                code=costed.code,
                customer_code=customers.get(order.customer_id, order.customer_id),
                closed_on=closed_on,
                parts_cost_cents=costed.parts_cost_cents,
                parts_charged_cents=costed.parts_charged_cents,
                billed_cents=costed.billed_cents,
            )
        )
    rows.sort(key=lambda row: (-row.parts_cost_cents, row.code))
    return PartsPerJobReport(since=window.since, until=window.until, rows=rows)


@dataclass(frozen=True)
class CustomerParts:
    """One account's closed jobs, and what the parts took out of the bill."""

    customer_code: str
    jobs: int
    parts_cost_cents: int
    parts_charged_cents: int
    billed_cents: int
    parts_share_bp: int
    markup_bp: int


def parts_by_customer(rows: Sequence[JobParts]) -> list[CustomerParts]:
    """Gather the parts-heavy work under the account that paid for it, dearest first.

    A job whose parts are most of the bill earns less than its margin suggests,
    and one such job is a quote that went wrong. The same reading by account says
    whose work is a parts business rather than a labour one, which is a price
    list to change and a stock holding to review, and the job list cannot say it
    because it shows the same thin margin on six separate lines.
    """
    gathered: dict[str, list[JobParts]] = {}
    for row in rows:
        gathered.setdefault(row.customer_code, []).append(row)
    accounts = []
    for code, jobs in gathered.items():
        cost = sum(job.parts_cost_cents for job in jobs)
        charged = sum(job.parts_charged_cents for job in jobs)
        billed = sum(job.billed_cents for job in jobs)
        accounts.append(
            CustomerParts(
                customer_code=code,
                jobs=len(jobs),
                parts_cost_cents=cost,
                parts_charged_cents=charged,
                billed_cents=billed,
                parts_share_bp=0 if billed == 0 else divide_rounded(10_000 * charged, billed),
                markup_bp=0 if cost == 0 else divide_rounded(10_000 * (charged - cost), cost),
            )
        )
    accounts.sort(key=lambda item: (-item.parts_cost_cents, item.customer_code))
    return accounts
