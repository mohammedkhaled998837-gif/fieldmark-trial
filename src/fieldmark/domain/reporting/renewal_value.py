"""What the contracts coming up for renewal are actually worth.

The renewal page says which contracts end soon and how long there is to give
notice; it does not say what walking away would cost. A renewal meeting argues
about the last year's money: what the account billed under the contract, and how
much of it was the contract's own fee rather than the work on top.

The money is read from the bills that still stand, in the twelve months before
the day the page is read, which is the stretch a renewal conversation compares.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.reporting.renewals import renewals_due
from fieldmark.domain.sql import fill


@dataclass(frozen=True)
class RenewalValue:
    """One contract ending soon, and what the last twelve months billed on it."""

    code: str
    customer_code: str
    ends_on: str
    days_left: int
    billed_cents: int
    fee_cents: int
    work_cents: int


@dataclass(frozen=True)
class RenewalValueReport:
    """Every contract ending in the window, the one worth most first."""

    as_of: str
    rows: list[RenewalValue] = field(default_factory=list)

    @property
    def billed_cents(self) -> int:
        """What the contracts listed billed over the year."""
        return sum(row.billed_cents for row in self.rows)

    @property
    def fee_cents(self) -> int:
        """How much of it was the contract's own fee."""
        return sum(row.fee_cents for row in self.rows)


def renewal_values(
    store: Store, *, days: int = 60, as_of: date | None = None
) -> RenewalValueReport:
    """Price the last twelve months of every contract that ends inside the window."""
    listing = renewals_due(store, days=days, as_of=as_of)
    today = date.fromisoformat(listing.as_of)
    since = (today - timedelta(days=365)).isoformat()
    rows = store.query_all(
        fill(
            "SELECT coalesce(l.contract_id, w.contract_id) AS contract_id,"
            " sum(l.amount_cents) AS billed,"
            " sum(CASE WHEN l.kind = 'contract_fee' THEN l.amount_cents ELSE 0 END) AS fee"
            " FROM invoice_lines l JOIN invoices i ON i.id = l.invoice_id"
            " LEFT JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE coalesce(l.contract_id, w.contract_id) IS NOT NULL"
            " AND i.issued_on BETWEEN ? AND ?"
            " AND {not_void} GROUP BY coalesce(l.contract_id, w.contract_id)",
            not_void=not_void_sql("i"),
        ),
        (since, today.isoformat()),
    )
    money = {row.text("contract_id"): (row.integer("billed"), row.integer("fee")) for row in rows}
    codes = {
        row.text("id"): row.text("code")
        for row in store.query_all("SELECT id, code FROM customers")
    }
    found = []
    for renewal in listing.renewals:
        billed, fee = money.get(renewal.contract_id, (0, 0))
        found.append(
            RenewalValue(
                code=renewal.code,
                customer_code=codes.get(renewal.customer_id, ""),
                ends_on=renewal.ends_on,
                days_left=renewal.days_left,
                billed_cents=billed,
                fee_cents=fee,
                work_cents=billed - fee,
            )
        )
    found.sort(key=lambda row: (-row.billed_cents, row.code))
    return RenewalValueReport(as_of=listing.as_of, rows=found)
