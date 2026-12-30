"""Contract periods that came due and were never billed.

A maintenance contract is a promise of money every period. The book knows which
periods the calendar says came due, and which ones an invoice actually took, so
the difference is money the business was owed and never asked for. Nothing here
prices the gap: a period's fee is what the contract says, and this report names
the periods rather than inventing a figure for them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.sql import fill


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
    """Every active contract, the one with the most unbilled periods first."""

    as_of: str
    rows: list[BillingGap] = field(default_factory=list)

    @property
    def missing(self) -> int:
        """Periods that came due across every contract and were never billed."""
        return sum(row.missing for row in self.rows)


def _billed_periods(store: Store, contract_id: str) -> set[tuple[str, str]]:
    """The periods a live invoice has taken for this contract."""
    rows = store.query_all(
        fill(
            "SELECT p.period_start AS start, p.period_end AS finish FROM invoice_periods p"
            " JOIN invoices i ON i.id = p.invoice_id"
            " WHERE p.contract_id = ? AND {not_void}",
            not_void=not_void_sql(),
        ),
        (contract_id,),
    )
    return {(row.text("start"), row.text("finish")) for row in rows}


def billing_gaps(store: Store, *, as_of: date | None = None) -> GapReport:
    """Which contract periods came due by the day and were never billed."""
    today = as_of or local_day(store.clock.now(), store.zone)
    contracts = ContractRepository(store)
    codes = {account.id: account.code for account in CustomerRepository(store).list_all()}
    gaps = []
    for contract in contracts.list_all():
        if contract.status != "active":
            continue
        if contract.start_date > today:
            continue
        due = contracts.billing_periods(
            contract.id, first=contract.starts_on, last=today.isoformat()
        )
        billed = _billed_periods(store, contract.id)
        missing = [
            (start.isoformat(), finish.isoformat())
            for start, finish in due
            if (start.isoformat(), finish.isoformat()) not in billed
        ]
        gaps.append(
            BillingGap(
                code=contract.code,
                customer_code=codes.get(contract.customer_id, contract.customer_id),
                cadence=contract.billing_cadence,
                due=len(due),
                billed=len(due) - len(missing),
                missing=len(missing),
                oldest_missing=min(missing)[0] if missing else None,
            )
        )
    gaps.sort(key=lambda row: (-row.missing, row.code))
    return GapReport(as_of=today.isoformat(), rows=gaps)
