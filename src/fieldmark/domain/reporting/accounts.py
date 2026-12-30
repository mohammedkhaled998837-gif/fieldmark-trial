"""One line per customer: what they are worth, and how much of it is unpaid.

An account review is four questions at once. How many contracts are in force,
how much is open on the book, what has been billed lately, and how much of that
money has not arrived. Reading them together is the point: a customer who is
quiet, covered and up to date looks nothing like one who is loud and behind.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import (
    LIVE_INVOICE_AS_OF_SQL,
    balance_sql,
    not_void_sql,
)
from fieldmark.domain.reporting.window import bounds, instants
from fieldmark.domain.sql import fill

#: One row per customer. The balance column is the shared rule, never a copy of it.
ACCOUNT_ROWS = """SELECT c.id AS customer_id, c.code AS code, c.name AS name,
 (SELECT count(*) FROM service_contracts s
  WHERE s.customer_id = c.id AND s.status = 'active') AS contracts,
 (SELECT count(*) FROM work_orders o WHERE o.customer_id = c.id
  AND o.status NOT IN ('completed', 'invoiced', 'cancelled')) AS open_jobs,
 (SELECT coalesce(sum(i.total_cents), 0) FROM invoices i
  WHERE i.customer_id = c.id AND {not_void}
  AND i.issued_on BETWEEN ? AND ?) AS billed,
 (SELECT coalesce(sum({balance}), 0) FROM invoices i
  WHERE i.customer_id = c.id AND {live_as_of}
  AND i.issued_on <= ?) AS owed,
 (SELECT min(i.due_on) FROM invoices i
  WHERE i.customer_id = c.id AND i.status IN ('issued', 'part_paid')) AS oldest_due
 FROM customers c
 ORDER BY billed DESC, c.code"""


@dataclass(frozen=True)
class AccountRow:
    """One customer's standing with the business."""

    customer_id: str
    code: str
    name: str
    contracts: int
    open_jobs: int
    billed_cents: int
    owed_cents: int
    oldest_due_on: str | None


@dataclass(frozen=True)
class DebtBand:
    """One stretch of how late the money is, and the accounts standing in it."""

    band: str
    accounts: int
    owed_cents: int
    billed_cents: int
    worst_days: int


DEBT_BANDS = (
    ("clear", 0, 0),
    ("up to 30 days", 1, 30),
    ("31 to 60 days", 31, 60),
    ("61 to 90 days", 61, 90),
    ("over 90 days", 91, 100_000),
)


def _band_of(days_late: int) -> str:
    """Which stretch of lateness a debt falls in."""
    for name, low, high in DEBT_BANDS:
        if low <= days_late <= high:
            return name
    return "over 90 days"


def accounts_by_debt_age(report: AccountReport) -> list[DebtBand]:
    """Gather the accounts by how late the oldest unpaid invoice is, worst first.

    A per-customer row is what a credit controller works. Counted by age it is
    what the owner asks: how much of the money owed has been owed too long, and
    whether the book is drifting or one account is.
    """
    order = {name: index for index, (name, _, _) in enumerate(DEBT_BANDS)}
    as_of = date.fromisoformat(report.until)
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        late = 0
        if row.owed_cents != 0 and row.oldest_due_on:
            late = max(0, (as_of - date.fromisoformat(row.oldest_due_on)).days)
        band = _band_of(late)
        seen = gathered.setdefault(band, {"accounts": 0, "owed": 0, "billed": 0, "worst": 0})
        seen["accounts"] += 1
        seen["owed"] += row.owed_cents
        seen["billed"] += row.billed_cents
        seen["worst"] = max(seen["worst"], late)
    bands = [
        DebtBand(
            band=name,
            accounts=counts["accounts"],
            owed_cents=counts["owed"],
            billed_cents=counts["billed"],
            worst_days=counts["worst"],
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class AccountReport:
    """Every customer, the biggest biller first."""

    since: str
    until: str
    rows: list[AccountRow] = field(default_factory=list)

    @property
    def billed_cents(self) -> int:
        """Everything billed in the window across the book."""
        return sum(row.billed_cents for row in self.rows)

    @property
    def owed_cents(self) -> int:
        """Everything still unpaid, whatever the window."""
        return sum(row.owed_cents for row in self.rows)


def account_report(store: Store, *, days: int = 365, until: date | None = None) -> AccountReport:
    """Every customer with their contracts, open work, billing and debt.

    Everything is read as it stood on the last day of the window: the money
    billed in it, and the balance after the payments and credits that had
    happened by then. A payment made later does not settle a debt that was owed
    on that day, and an invoice paid since still counts for what it was owed
    then.
    """
    start, end = bounds(store, days=days, until=until)
    as_of = end.isoformat()
    closes = instants(store, end, end)[1]
    rows = store.query_all(
        balance_sql(
            fill(
                ACCOUNT_ROWS,
                live_as_of=LIVE_INVOICE_AS_OF_SQL,
                not_void=not_void_sql(),
            ),
            as_of=as_of,
        ),
        (
            start.isoformat(),
            as_of,
            as_of,
            as_of,
            closes,
            as_of,
            closes,
            as_of,
        ),
    )
    return AccountReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            AccountRow(
                customer_id=row.text("customer_id"),
                code=row.text("code"),
                name=row.text("name"),
                contracts=row.integer("contracts"),
                open_jobs=row.integer("open_jobs"),
                billed_cents=row.integer("billed"),
                owed_cents=row.integer("owed"),
                oldest_due_on=row.optional_text("oldest_due"),
            )
            for row in rows
        ],
    )


#: Where a band of debt ends, in cents still owed.
OWED_BANDS: tuple[tuple[int, str], ...] = (
    (0, "nothing owed"),
    (25_000, "under 250"),
    (100_000, "250 to a thousand"),
    (500_000, "a thousand to five"),
    (10**12, "five thousand and over"),
)


def owed_band(owed_cents: int) -> str:
    """The band an account's debt falls in."""
    for edge, label in OWED_BANDS:
        if owed_cents <= edge:
            return label
    return OWED_BANDS[-1][1]


@dataclass(frozen=True)
class OwedBandTotal:
    """One band of debt, the accounts in it and what it comes to."""

    band: str
    accounts: int
    owed_cents: int
    billed_cents: int


def accounts_by_owed_band(report: AccountReport) -> list[OwedBandTotal]:
    """Gather the accounts by how much they owe, the heaviest debt first.

    The age view says how late the money is; the size view says how much of the
    book is one phone call away from being a problem. Twenty accounts owing a
    little is a process, and two owing a great deal is a decision about whether
    to keep serving them. Every account lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(OWED_BANDS)}
    gathered: dict[str, list[AccountRow]] = {}
    for row in report.rows:
        gathered.setdefault(owed_band(row.owed_cents), []).append(row)
    bands = [
        OwedBandTotal(
            band=band,
            accounts=len(rows),
            owed_cents=sum(row.owed_cents for row in rows),
            billed_cents=sum(row.billed_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 99), item.band))
