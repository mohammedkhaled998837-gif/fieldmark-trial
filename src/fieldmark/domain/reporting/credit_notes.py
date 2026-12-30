"""Every credit note in a window, with the tax it handed back.

A credit note is the one document that takes money off a bill without money
moving, so it needs its own list: what was credited, to whom, against which
invoice, and why. The reason is part of the record because the next person to
read the account will ask.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import LIVE_CREDIT_SQL, not_void_sql
from fieldmark.domain.reporting.window import Window, narrow
from fieldmark.domain.sql import fill


@dataclass(frozen=True)
class CreditRow:
    """One credit note, as it appears on the list."""

    number: str
    issued_on: str
    customer_code: str
    customer_name: str
    invoice_number: str
    amount_cents: int
    tax_cents: int
    reason: str


@dataclass(frozen=True)
class CustomerCredits:
    """One customer's share of the credit notes raised against them."""

    customer_code: str
    customer_name: str
    notes: int
    amount_cents: int
    tax_cents: int


def credits_by_customer(report: CreditList) -> list[CustomerCredits]:
    """Gather the credit notes under the account they were raised against.

    A credit list is a list of decisions; by account it answers whether one
    customer is being credited again and again, which is a different question
    from what the notes were for.
    """
    gathered: dict[str, CustomerCredits] = {}
    for row in report.rows:
        seen = gathered.get(row.customer_code)
        gathered[row.customer_code] = CustomerCredits(
            customer_code=row.customer_code,
            customer_name=row.customer_name,
            notes=1 if seen is None else seen.notes + 1,
            amount_cents=row.amount_cents + (0 if seen is None else seen.amount_cents),
            tax_cents=row.tax_cents + (0 if seen is None else seen.tax_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.amount_cents, item.customer_code))


@dataclass(frozen=True)
class CreditList:
    """The credit notes asked for, newest first."""

    rows: list[CreditRow]

    @property
    def amount_cents(self) -> int:
        return sum(row.amount_cents for row in self.rows)

    @property
    def tax_cents(self) -> int:
        return sum(row.tax_cents for row in self.rows)


def credit_notes(
    store: Store,
    *,
    window: Window | None = None,
    customer_id: str | None = None,
    include_reversed: bool = False,
) -> CreditList:
    """Credit notes against invoices that are still live.

    A credit note on a void invoice is left out: the invoice it corrected was
    never a sale, so the correction never happened either. The money and the tax
    are both reported, because a credit hands back the tax the invoice charged.

    A note that was reversed is left out unless ``include_reversed`` asks for it:
    it is not money on any day, but a manager reconciling a month may still need
    to see the note that was taken back out and why.
    """
    statement = (
        "SELECT c.number AS number, c.issued_on AS issued_on, cu.code AS code,"
        " cu.name AS customer, i.number AS invoice, c.amount_cents AS amount,"
        " c.tax_cents AS tax, c.reason AS reason"
        " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
        " JOIN customers cu ON cu.id = c.customer_id"
        " WHERE {not_void}{live_clause}{customer}"
    )
    parameters: tuple[str, ...] = ()
    if customer_id is not None:
        statement = fill(statement, customer=" AND i.customer_id = ?")
        parameters = (customer_id,)
    else:
        statement = fill(statement, customer="")
    statement, parameters = narrow(statement, parameters, window, column="c.issued_on")
    statement += " ORDER BY c.issued_on DESC, c.number DESC"
    rows = store.query_all(
        fill(
            statement,
            live_clause="" if include_reversed else " AND " + LIVE_CREDIT_SQL,
            not_void=not_void_sql(),
        ),
        parameters,
    )
    return CreditList(
        rows=[
            CreditRow(
                number=row.text("number"),
                issued_on=row.text("issued_on"),
                customer_code=row.text("code"),
                customer_name=row.text("customer"),
                invoice_number=row.text("invoice"),
                amount_cents=row.integer("amount"),
                tax_cents=row.integer("tax"),
                reason=row.text("reason"),
            )
            for row in rows
        ]
    )


@dataclass(frozen=True)
class MonthCredits:
    """One month of credit notes, and what they took off the bills."""

    month: str
    notes: int
    amount_cents: int
    tax_cents: int


def credits_by_month(report: CreditList) -> list[MonthCredits]:
    """Gather the credit notes under the month they were issued, newest first.

    A credit note is a bill that was wrong. One a month is a typo; four a month
    is a quoting or a pricing problem, and the list of them does not say which.
    The notes counted are the ones on the list, so the months add up to it.
    """
    gathered: dict[str, list[CreditRow]] = {}
    for row in report.rows:
        gathered.setdefault(row.issued_on[:7], []).append(row)
    months = [
        MonthCredits(
            month=month,
            notes=len(rows),
            amount_cents=sum(row.amount_cents for row in rows),
            tax_cents=sum(row.tax_cents for row in rows),
        )
        for month, rows in gathered.items()
    ]
    return sorted(months, key=lambda item: item.month, reverse=True)


#: Where a band of credit note value ends, in cents.
CREDIT_BANDS: tuple[tuple[int, str], ...] = (
    (5_000, "under 50"),
    (25_000, "50 to 250"),
    (100_000, "250 to a thousand"),
    (10**12, "a thousand and over"),
)


def credit_band(amount_cents: int) -> str:
    """The band a credit note's value falls in."""
    for edge, label in CREDIT_BANDS:
        if amount_cents <= edge:
            return label
    return CREDIT_BANDS[-1][1]


@dataclass(frozen=True)
class BandCredits:
    """One band of credit note value, and what it took off the bills."""

    band: str
    notes: int
    amount_cents: int
    tax_cents: int


def credits_by_band(report: CreditList) -> list[BandCredits]:
    """Gather the credit notes by how much each one took off, biggest first.

    A note a month for a few pounds is a rounding habit; one note for a thousand
    is a quote that was wrong. The list shows both with the same weight, and the
    band says which of the two is the problem to fix. Every note on the list lands
    in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(CREDIT_BANDS)}
    gathered: dict[str, list[CreditRow]] = {}
    for row in report.rows:
        gathered.setdefault(credit_band(row.amount_cents), []).append(row)
    bands = [
        BandCredits(
            band=band,
            notes=len(rows),
            amount_cents=sum(row.amount_cents for row in rows),
            tax_cents=sum(row.tax_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 99), item.band))
