"""Money received, by the day it arrived and the way it came.

The bank statement answers "how much came in". A manager also asks "how much of
it was cash, how much came by transfer, and which invoices did it settle", so
each payment is listed with the invoice it paid and the method it used.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.reporting.window import Window, narrow
from fieldmark.domain.sql import fill


@dataclass(frozen=True)
class PaymentRow:
    """One payment, with the invoice it settled and how it arrived."""

    received_on: str
    customer_code: str
    customer_name: str
    invoice_number: str
    amount_cents: int
    method: str
    reference: str | None


@dataclass(frozen=True)
class CustomerTotal:
    """One customer's share of the money on a page."""

    customer_code: str
    customer_name: str
    entries: int
    amount_cents: int


def payments_by_customer(report: PaymentList) -> list[CustomerTotal]:
    """Gather the payments under the account that sent them, biggest first.

    A list of receipts is what a bookkeeper posts; the same rows by account
    answer the question a manager asks, which is who actually pays.
    """
    gathered: dict[str, CustomerTotal] = {}
    for row in report.rows:
        seen = gathered.get(row.customer_code)
        gathered[row.customer_code] = CustomerTotal(
            customer_code=row.customer_code,
            customer_name=row.customer_name,
            entries=1 if seen is None else seen.entries + 1,
            amount_cents=row.amount_cents + (0 if seen is None else seen.amount_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.amount_cents, item.customer_code))


@dataclass(frozen=True)
class MonthPayments:
    """One month, what came in and how many payments carried it."""

    month: str
    payments: int
    amount_cents: int
    average_cents: int


def payments_by_month(report: PaymentList) -> list[MonthPayments]:
    """Gather the payments under the month they arrived, newest month first.

    The list answers what came in and from whom. By month it answers the
    question the bank statement asks, which is whether the money arriving is
    steady or whether one good week is holding up a thin quarter.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        month = row.received_on[:7]
        seen = gathered.setdefault(month, {"payments": 0, "amount": 0})
        seen["payments"] += 1
        seen["amount"] += row.amount_cents
    months = [
        MonthPayments(
            month=month,
            payments=counts["payments"],
            amount_cents=counts["amount"],
            average_cents=round(counts["amount"] / counts["payments"]),
        )
        for month, counts in gathered.items()
    ]
    return sorted(months, key=lambda item: item.month, reverse=True)


@dataclass(frozen=True)
class PaymentList:
    """The payments asked for, newest first."""

    rows: list[PaymentRow]
    refunded_cents: int = 0

    @property
    def total_cents(self) -> int:
        return sum(row.amount_cents for row in self.rows)

    @property
    def net_cents(self) -> int:
        """What the window kept: money in, less money handed back."""
        return self.total_cents - self.refunded_cents

    @property
    def by_method(self) -> dict[str, int]:
        """What arrived through each method, largest first."""
        totals: dict[str, int] = {}
        for row in self.rows:
            totals[row.method] = totals.get(row.method, 0) + row.amount_cents
        return dict(sorted(totals.items(), key=lambda item: (-item[1], item[0])))


def payments(
    store: Store,
    *,
    window: Window | None = None,
    customer_id: str | None = None,
    method: str | None = None,
) -> PaymentList:
    """Every payment against an invoice that is still live, newest first.

    A payment on a void invoice is left out for the same reason the invoice is:
    the charge never stood, so nothing settled it. Voiding now refuses an
    invoice that took money, so the case only exists in older books.
    """
    statement = (
        "SELECT p.received_on AS received_on, cu.code AS code, cu.name AS customer,"
        " i.number AS invoice, p.amount_cents AS amount, p.method AS method,"
        " p.reference AS reference"
        " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
        " JOIN customers cu ON cu.id = i.customer_id"
        " WHERE {not_void}"
    )
    statement = fill(statement, not_void=not_void_sql())
    filters: list[tuple[str, str, str]] = []
    if customer_id is not None:
        filters.append(("i.customer_id = ?", "i.customer_id = ?", customer_id))
    if method is not None:
        filters.append(("p.method = ?", "r.method = ?", method))
    statement += "".join(f" AND {paid}" for paid, _, _ in filters)
    statement, bound = narrow(
        statement, tuple(value for _, _, value in filters), window, column="p.received_on"
    )
    rows = store.query_all(statement, bound)

    refunded = (
        "SELECT coalesce(sum(r.amount_cents), 0) AS refunded FROM refunds r"
        " JOIN invoices i ON i.id = r.invoice_id WHERE {not_void}"
    )
    refunded = fill(refunded, not_void=not_void_sql())
    refunded += "".join(f" AND {given_back}" for _, given_back, _ in filters)
    refunded, refund_parameters = narrow(
        refunded, tuple(value for _, _, value in filters), window, column="r.paid_on"
    )
    handed_back = store.count(refunded, refund_parameters)
    return PaymentList(
        refunded_cents=handed_back,
        rows=[
            PaymentRow(
                received_on=row.text("received_on"),
                customer_code=row.text("code"),
                customer_name=row.text("customer"),
                invoice_number=row.text("invoice"),
                amount_cents=row.integer("amount"),
                method=row.text("method"),
                reference=row.optional_text("reference"),
            )
            for row in rows
        ],
    )


@dataclass(frozen=True)
class MethodTotal:
    """One way money arrives, and what arrived on it."""

    method: str
    entries: int
    amount_cents: int


def payments_by_method(report: PaymentList) -> list[MethodTotal]:
    """Gather the money received under the way it arrived, biggest first.

    The method is already a filter; as a grouping it answers a different
    question, which is what share of the till is cash. That decides whether a
    banking run is a nuisance or a risk, and it is the first figure a bank asks
    for when the account is reviewed. The receipts counted are the ones on the
    page, so the methods add up to it.
    """
    gathered: dict[str, list[PaymentRow]] = {}
    for row in report.rows:
        gathered.setdefault(row.method, []).append(row)
    rows = [
        MethodTotal(
            method=method,
            entries=len(entries),
            amount_cents=sum(row.amount_cents for row in entries),
        )
        for method, entries in gathered.items()
    ]
    rows.sort(key=lambda row: (-row.amount_cents, row.method))
    return rows


PAYMENT_BANDS: tuple[tuple[int, str], ...] = (
    (10_000, "under 100"),
    (50_000, "100 to 500"),
    (200_000, "500 to 2000"),
    (1_000_000, "2000 to 10000"),
    (10_000_000_000, "10000 and over"),
)


def payment_band(amount_cents: int) -> str:
    """Which band a single payment falls in."""
    for edge, label in PAYMENT_BANDS:
        if amount_cents < edge:
            return label
    return PAYMENT_BANDS[-1][1]


@dataclass(frozen=True)
class PaymentBand:
    """One band of receipt size: how many payments and what they came to."""

    band: str
    payments: int
    amount_cents: int


def payments_by_band(report: PaymentList) -> list[PaymentBand]:
    """Gather the receipts by the size of each one, smallest first.

    A method page says how the money arrives and a customer page says from whom.
    The size says what the collecting looks like: a book that takes most of its
    money in a few large transfers is a different job from one taking hundreds
    of small ones, and the count of small receipts is the fee on every one of
    them. Every payment lands in exactly one band.
    """
    order = {label: index for index, (_, label) in enumerate(PAYMENT_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = payment_band(row.amount_cents)
        seen = gathered.setdefault(band, {"payments": 0, "amount": 0})
        seen["payments"] += 1
        seen["amount"] += row.amount_cents
    bands = [
        PaymentBand(
            band=label,
            payments=counts["payments"],
            amount_cents=counts["amount"],
        )
        for label, counts in gathered.items()
    ]
    bands.sort(key=lambda item: order.get(item.band, 9))
    return bands
