"""The contract fee the book has served and not yet asked for.

`report unbilled` lists the jobs that finished and never reached a bill. A
contract is the other half of the same question: the cover runs every day, and
the fee for the days already served is money the trade has earned and not
asked for. It is the first thing a cash-flow week finds, and nobody could see it.

A period counts once it has finished inside the contract's term, and only while
no bill that still stands covers it. The fee is the contract's own price for the
part of the period that has been served, prorated the way the bill prorates it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.contract_terms import days_between, periods_between, prorate_slice, uncovered
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.terms import price_on


@dataclass(frozen=True)
class UnbilledFee:
    """One contract, the periods it has served and the fee nobody asked for."""

    code: str
    customer_code: str
    served: int
    unbilled: int
    value_cents: int
    first_unbilled: str


@dataclass(frozen=True)
class UnbilledFeeReport:
    """Every contract with fee sitting unbilled, the dearest first."""

    as_of: str
    rows: list[UnbilledFee] = field(default_factory=list)

    @property
    def periods(self) -> int:
        """Periods served and unbilled across the contracts listed."""
        return sum(row.unbilled for row in self.rows)

    @property
    def value_cents(self) -> int:
        """What that cover was worth."""
        return sum(row.value_cents for row in self.rows)


def contract_unbilled(store: Store, *, as_of: date | None = None) -> UnbilledFeeReport:
    """Read every live contract and price the periods it served without a bill."""
    today = as_of or local_day(store.clock.now(), store.zone)
    contracts = ContractRepository(store)
    rows = store.query_all(
        "SELECT c.cancelled_on, c.id AS id, c.code AS code, cu.code AS customer_code"
        " FROM service_contracts c JOIN customers cu ON cu.id = c.customer_id"
        " WHERE (c.status IN ('active', 'suspended','expired') OR c.cancelled_on IS NOT NULL)"
        " AND c.starts_on <= ? ORDER BY c.code",
        (today.isoformat(),),
    )
    found = []
    for row in rows:
        contract = contracts.get(row.text("id"))
        last = min(today, contract.end_date + timedelta(days=1))
        cancelled = row.optional_text("cancelled_on")
        if cancelled and cancelled <= today.isoformat():
            last = min(contract.end_date, date.fromisoformat(cancelled)) + timedelta(days=1)
        if last < contract.start_date:
            continue
        billed = contracts.issued_periods(contract.id, today)
        served = 0
        unbilled = 0
        value = 0
        first = ""
        for start, end in periods_between(
            contract.start_date, contract.billing_cadence, contract.start_date, last
        ):
            if start >= last:
                continue
            served += 1
            gaps = uncovered(start, min(end, last), billed)
            if not gaps:
                continue
            unbilled += 1
            if not first:
                first = gaps[0][0].isoformat()
            price = price_on(store, contract.id, "fee", start, contract.price_cents)
            for left, right in gaps:
                value += prorate_slice(
                    price,
                    before=(left - start).days,
                    taken=(right - left).days,
                    total=days_between(start, end),
                )
        if unbilled == 0:
            continue
        found.append(
            UnbilledFee(
                code=contract.code,
                customer_code=row.text("customer_code"),
                served=served,
                unbilled=unbilled,
                value_cents=value,
                first_unbilled=first,
            )
        )
    found.sort(key=lambda row: (-row.value_cents, row.code))
    return UnbilledFeeReport(as_of=today.isoformat(), rows=found)
