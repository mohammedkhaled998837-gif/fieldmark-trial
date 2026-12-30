"""The closed jobs that cost more than they billed, and who they belong to."""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import Window, day_of
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class JobLoss:
    """One closed job that cost more in parts than it billed."""

    code: str
    customer_code: str
    closed_on: str
    billed_cents: int
    parts_cost_cents: int
    loss_cents: int


@dataclass(frozen=True)
class LossReport:
    """Closed jobs that lost money, the worst first."""

    since: str
    until: str
    rows: list[JobLoss] = field(default_factory=list)

    @property
    def lost_cents(self) -> int:
        """What the losing jobs cost between them."""
        return sum(row.loss_cents for row in self.rows)

    @property
    def billed_cents(self) -> int:
        """What those jobs billed, which is the other half of the story."""
        return sum(row.billed_cents for row in self.rows)


def jobs_at_a_loss(store: Store, *, window: Window) -> LossReport:
    """Jobs closed in the window whose parts cost more than they billed.

    A job that billed nothing and took parts is the clearest loss there is, and
    it is the one a busy week hides: the work was done, the van went out, and
    nobody raised the invoice. The cost comes from the parts issued to the job,
    at what they cost, so the figure is the real one.
    """
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    customers = {account.id: account.code for account in CustomerRepository(store).list_all()}
    rows = []
    for order in orders.list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        costed = job_cost(store, order.id)
        if costed.margin_cents >= 0:
            continue
        rows.append(
            JobLoss(
                code=costed.code,
                customer_code=customers.get(order.customer_id, order.customer_id),
                closed_on=closed_on,
                billed_cents=costed.billed_cents,
                parts_cost_cents=costed.parts_cost_cents,
                loss_cents=-costed.margin_cents,
            )
        )
    rows.sort(key=lambda row: (-row.loss_cents, row.code))
    return LossReport(since=window.since, until=window.until, rows=rows)


@dataclass(frozen=True)
class CustomerLoss:
    """One customer's share of the jobs that lost money."""

    customer_code: str
    jobs: int
    billed_cents: int
    parts_cost_cents: int
    loss_cents: int


def losses_by_customer(report: LossReport) -> list[CustomerLoss]:
    """Gather the losing jobs under the account that paid for them.

    One loss is a job somebody got wrong; six for the same account is a price
    list that does not fit that customer, and the two look the same in a list
    sorted by loss.
    """
    gathered: dict[str, CustomerLoss] = {}
    for row in report.rows:
        seen = gathered.get(row.customer_code)
        gathered[row.customer_code] = CustomerLoss(
            customer_code=row.customer_code,
            jobs=1 if seen is None else seen.jobs + 1,
            billed_cents=row.billed_cents + (0 if seen is None else seen.billed_cents),
            parts_cost_cents=row.parts_cost_cents + (0 if seen is None else seen.parts_cost_cents),
            loss_cents=row.loss_cents + (0 if seen is None else seen.loss_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.loss_cents, item.customer_code))


#: Where a band of loss ends, in basis points of what the job billed.
LOSS_BANDS: tuple[tuple[int, str], ...] = (
    (0, "billed nothing"),
    (2_499, "under a quarter"),
    (4_999, "a quarter to a half"),
    (100_000, "half and over"),
)


def loss_band(loss_bp: int) -> str:
    """The band a losing job's size falls in."""
    for edge, label in LOSS_BANDS:
        if loss_bp <= edge:
            return label
    return LOSS_BANDS[-1][1]


@dataclass(frozen=True)
class LossBandTotal:
    """One band of loss, the jobs in it and what they lost."""

    band: str
    jobs: int
    billed_cents: int
    lost_cents: int


def losses_by_band(report: LossReport) -> list[LossBandTotal]:
    """Gather the losing jobs by how much of the bill they lost, worst first.

    The list is one line per job, which is what the person fixing the pricing
    works from. The bands answer the question above it: whether the book has a
    handful of disasters or a habit of selling under cost. A job that billed
    nothing has no share to work out, so it has a band of its own rather than a
    figure invented for it. Every job on the report lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(LOSS_BANDS)}
    gathered: dict[str, list[JobLoss]] = {}
    for row in report.rows:
        share = (
            0
            if row.billed_cents == 0
            else divide_rounded(10_000 * row.loss_cents, row.billed_cents)
        )
        gathered.setdefault(loss_band(share), []).append(row)
    bands = [
        LossBandTotal(
            band=band,
            jobs=len(rows),
            billed_cents=sum(row.billed_cents for row in rows),
            lost_cents=sum(row.loss_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 9), item.band))
