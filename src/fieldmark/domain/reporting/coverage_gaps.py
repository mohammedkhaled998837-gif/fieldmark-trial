"""Contract periods that came due and were never billed.

A maintenance contract is a promise of money every period. The book knows which
periods the calendar says came due, and which ones an invoice actually took, so
the difference is money the business was owed and never asked for. Nothing here
prices the gap: a period's fee is what the contract says, and this report names
the periods rather than inventing a figure for them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.contract_terms import uncovered
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.fee_end import last_day_served
from fieldmark.domain.terms import in_force


@dataclass(frozen=True)
class BillingGap:
    """One contract's billing record: what came due, what was billed, what was not."""

    code: str
    customer_code: str
    cadence: str
    due: int
    billed: int
    missing: int
    oldest_missing: str | None


@dataclass(frozen=True)
class CustomerGaps:
    """One account's unbilled contract periods, and the oldest of them."""

    customer_code: str
    contracts: int
    due: int
    billed: int
    missing: int
    oldest_missing: str | None


def gaps_by_customer(report: GapReport) -> list[CustomerGaps]:
    """Gather the missing periods under the account they should have been billed to.

    Per contract the list says which fee went unbilled. Per account it is the
    call: one customer whose contract has run for a year without a bill is a
    different problem from a book with a slip on every page.
    """
    gathered: dict[str, CustomerGaps] = {}
    for row in report.rows:
        seen = gathered.get(row.customer_code)
        oldest = row.oldest_missing
        earlier = None if seen is None else seen.oldest_missing
        if earlier is not None and (oldest is None or earlier < oldest):
            oldest = earlier
        gathered[row.customer_code] = CustomerGaps(
            customer_code=row.customer_code,
            contracts=1 if seen is None else seen.contracts + 1,
            due=row.due + (0 if seen is None else seen.due),
            billed=row.billed + (0 if seen is None else seen.billed),
            missing=row.missing + (0 if seen is None else seen.missing),
            oldest_missing=oldest,
        )
    return sorted(gathered.values(), key=lambda item: (-item.missing, item.customer_code))


@dataclass(frozen=True)
class GapReport:
    """Active contracts and cancelled ones not fully billed, the most unbilled periods first."""

    as_of: str
    rows: list[BillingGap] = field(default_factory=list)

    @property
    def missing(self) -> int:
        """Periods that came due across every contract and were never billed."""
        return sum(row.missing for row in self.rows)


def billing_gaps(store: Store, *, as_of: date | None = None) -> GapReport:
    """Which contract periods came due by the day and were never billed."""
    today = as_of or local_day(store.clock.now(), store.zone)
    contracts = ContractRepository(store)
    codes = {account.id: account.code for account in CustomerRepository(store).list_all()}
    gaps = []
    for contract in contracts.list_all():
        if contract.start_date > today:
            continue
        stopped = last_day_served(store, contract)
        until = min(stopped or today, today)
        ended = stopped is not None and stopped <= today
        if not ended and not in_force(
            store,
            contract.id,
            min(contract.end_date, today),
            contract.status,
            start=contract.starts_on,
            end=contract.ends_on,
        ):
            continue
        due = contracts.billing_periods(
            contract.id, first=contract.starts_on, last=until.isoformat()
        )
        billed = contracts.issued_periods(contract.id, today)
        missing = []
        for start, finish in due:
            slices = uncovered(
                start,
                min(finish, until + timedelta(days=1), contract.end_date + timedelta(days=1)),
                billed,
            )
            if slices:
                missing.append(slices[0][0].isoformat())
        if ended and not missing:
            continue
        gaps.append(
            BillingGap(
                code=contract.code,
                customer_code=codes.get(contract.customer_id, contract.customer_id),
                cadence=contract.billing_cadence,
                due=len(due),
                billed=len(due) - len(missing),
                missing=len(missing),
                oldest_missing=min(missing) if missing else None,
            )
        )
    gaps.sort(key=lambda row: (-row.missing, row.code))
    return GapReport(as_of=today.isoformat(), rows=gaps)
