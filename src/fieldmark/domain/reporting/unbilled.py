"""Work that is finished and has never been billed for.

The work is done and the customer has had it; the only thing missing is the
bill. This reads the closed jobs in a window and keeps the ones no live invoice
covers, with what the hours and the parts were worth.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.billing import BillingService
from fieldmark.domain.reporting.window import Window, day_of


@dataclass(frozen=True)
class UnbilledJob:
    """One closed job that has not been billed for anything."""

    code: str
    customer_code: str
    closed_on: str
    labour_value_cents: int
    parts_cost_cents: int
    at_stake_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the at-stake figure as a field, so the JSON carries what the table shows."""
        object.__setattr__(self, "at_stake_cents", self.labour_value_cents + self.parts_cost_cents)


@dataclass(frozen=True)
class UnbilledCustomer:
    """One customer's share of the work nobody billed for."""

    customer_code: str
    jobs: int
    oldest_closed_on: str
    labour_value_cents: int
    parts_cost_cents: int
    at_stake_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the at-stake figure as a field, so the JSON carries what the table shows."""
        object.__setattr__(self, "at_stake_cents", self.labour_value_cents + self.parts_cost_cents)


@dataclass(frozen=True)
class UnbilledReport:
    """Closed jobs nobody invoiced, the oldest first."""

    since: str
    until: str
    rows: list[UnbilledJob] = field(default_factory=list)

    @property
    def at_stake_cents(self) -> int:
        """What the unbilled work is worth, at the hours it took and the parts it used."""
        return sum(row.at_stake_cents for row in self.rows)

    def by_customer(self) -> list[UnbilledCustomer]:
        """The same rows gathered by customer, biggest debt of work first.

        One job missing its bill is a slip; six jobs for the same customer is a
        customer whose account has stopped being invoiced, and the two look
        nothing alike in a list sorted by date.
        """
        gathered: dict[str, list[UnbilledJob]] = {}
        for row in self.rows:
            gathered.setdefault(row.customer_code, []).append(row)
        groups = [
            UnbilledCustomer(
                customer_code=code,
                jobs=len(jobs),
                oldest_closed_on=min(job.closed_on for job in jobs),
                labour_value_cents=sum(job.labour_value_cents for job in jobs),
                parts_cost_cents=sum(job.parts_cost_cents for job in jobs),
            )
            for code, jobs in gathered.items()
        ]
        groups.sort(key=lambda group: (-group.at_stake_cents, group.customer_code))
        return groups


def unbilled_jobs(store: Store, *, window: Window) -> UnbilledReport:
    """Jobs closed in the window that no live invoice has billed for.

    The work is done and the customer has had it; the only thing missing is the
    bill. A standing bill still counts after a credit. A quoted job is worth the
    price the customer accepted.
    """
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.inventory_types import CLOSED_WORK_ORDERS
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.workorders import WorkOrderRepository

    quotes = Quotes(store)
    agreed = {
        quote.work_order_id: [(line.kind, line.amount_cents) for line in quotes.lines(quote.id)]
        for quote in quotes.listing(status="accepted")
    }
    customers = {account.id: account.code for account in CustomerRepository(store).list_all()}
    rows = []
    for order in WorkOrderRepository(store).list_all():
        if order.status not in CLOSED_WORK_ORDERS:
            continue
        closed_on = day_of(store, order.completed_at)
        if not closed_on or not (window.since <= closed_on <= window.until):
            continue
        if store.count(
            "SELECT count(*) FROM invoice_lines l JOIN invoices i ON i.id=l.invoice_id "
            "WHERE l.work_order_id=? AND i.issued_on<=? AND (i.voided_at IS NULL OR "
            "desk_day(i.voided_at)>?)",
            (order.id, window.until, window.until),
        ):
            continue
        worth = agreed.get(order.id)
        if worth is None:
            lines, _ = BillingService(store).job_lines(order)
            worth = [(line[0], line[4]) for line in lines]
        rows.append(
            UnbilledJob(
                code=order.code,
                customer_code=customers.get(order.customer_id, order.customer_id),
                closed_on=closed_on,
                labour_value_cents=sum(cents for kind, cents in worth if kind == "labour"),
                parts_cost_cents=sum(cents for kind, cents in worth if kind == "parts"),
            )
        )
    rows.sort(key=lambda row: (row.closed_on, row.code))
    return UnbilledReport(since=window.since, until=window.until, rows=rows)


@dataclass(frozen=True)
class UnbilledMonth:
    """One month's closed work that nobody billed for."""

    month: str
    jobs: int
    labour_value_cents: int
    parts_cost_cents: int
    at_stake_cents: int


def unbilled_by_month(report: UnbilledReport) -> list[UnbilledMonth]:
    """Gather the missing bills under the month the work was closed, oldest first.

    The account view says who is not being invoiced. The month view says when
    the billing stopped: a book whose unbilled work all closed in one month lost
    an invoice run, and one spread evenly over a year has a process that never
    covered these jobs at all. Every job lands in exactly one month.
    """
    gathered: dict[str, UnbilledMonth] = {}
    for row in report.rows:
        month = row.closed_on[:7]
        seen = gathered.get(month)
        gathered[month] = UnbilledMonth(
            month=month,
            jobs=1 if seen is None else seen.jobs + 1,
            labour_value_cents=row.labour_value_cents
            + (0 if seen is None else seen.labour_value_cents),
            parts_cost_cents=row.parts_cost_cents + (0 if seen is None else seen.parts_cost_cents),
            at_stake_cents=row.at_stake_cents + (0 if seen is None else seen.at_stake_cents),
        )
    return sorted(gathered.values(), key=lambda item: item.month)
