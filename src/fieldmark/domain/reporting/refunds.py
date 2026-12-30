"""Every refund in a window: money that left the bank and why.

A credit note takes money off a bill without money moving. A refund moves
money, and the books need the same list of it that they keep of what came in,
because cash out is the half nobody remembers until the bank statement arrives.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.reporting.window import Window, narrow
from fieldmark.domain.sql import fill


@dataclass(frozen=True)
class RefundRow:
    """One refund, as it appears on the list."""

    paid_on: str
    customer_code: str
    customer_name: str
    invoice_number: str
    amount_cents: int
    method: str
    reason: str


@dataclass(frozen=True)
class CustomerRefunds:
    """One customer's share of the money handed back."""

    customer_code: str
    customer_name: str
    refunds: int
    amount_cents: int


def refunds_by_customer(report: RefundList) -> list[CustomerRefunds]:
    """Gather the refunds under the account that got the money back, biggest first.

    A refund list is a list of events; by account it answers whether one customer
    keeps being given money back, which is a different question from what the
    refunds were for.
    """
    gathered: dict[str, CustomerRefunds] = {}
    for row in report.rows:
        seen = gathered.get(row.customer_code)
        gathered[row.customer_code] = CustomerRefunds(
            customer_code=row.customer_code,
            customer_name=row.customer_name,
            refunds=1 if seen is None else seen.refunds + 1,
            amount_cents=row.amount_cents + (0 if seen is None else seen.amount_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.amount_cents, item.customer_code))


@dataclass(frozen=True)
class MethodRefunds:
    """One way the money went back, and how much of it went that way."""

    method: str
    refunds: int
    amount_cents: int
    share_bp: int


def refunds_by_method(report: RefundList) -> list[MethodRefunds]:
    """Gather the refunds under the method the money left by, biggest first.

    The list is what happened, in order. By method it is the bank's question:
    a card refund and a cash refund are the same loss and a different morning's
    work, and one method quietly taking most of it is worth noticing.
    """
    total = report.amount_cents
    gathered: dict[str, MethodRefunds] = {}
    for row in report.rows:
        seen = gathered.get(row.method)
        amount = row.amount_cents + (0 if seen is None else seen.amount_cents)
        gathered[row.method] = MethodRefunds(
            method=row.method,
            refunds=1 if seen is None else seen.refunds + 1,
            amount_cents=amount,
            share_bp=0 if total == 0 else round(10_000 * amount / total),
        )
    return sorted(gathered.values(), key=lambda item: (-item.amount_cents, item.method))


@dataclass(frozen=True)
class RefundList:
    """The refunds asked for, newest first."""

    rows: list[RefundRow]

    @property
    def amount_cents(self) -> int:
        return sum(row.amount_cents for row in self.rows)

    @property
    def by_method(self) -> dict[str, int]:
        """What went back on each method, because the bank sees one total."""
        totals: dict[str, int] = {}
        for row in self.rows:
            totals[row.method] = totals.get(row.method, 0) + row.amount_cents
        return totals


def refunds(
    store: Store,
    *,
    window: Window | None = None,
    customer_id: str | None = None,
    method: str | None = None,
) -> RefundList:
    """Money handed back on invoices that are still live.

    A refund against a void invoice is impossible to write, and one against an
    invoice voided afterwards is left out: the bill it was against never stood,
    so the money it took and gave back was never the book's to keep.
    """
    statement = (
        "SELECT r.paid_on AS paid_on, cu.code AS code, cu.name AS customer,"
        " i.number AS invoice, r.amount_cents AS amount, r.method AS method, r.reason AS reason"
        " FROM refunds r JOIN invoices i ON i.id = r.invoice_id"
        " JOIN customers cu ON cu.id = i.customer_id"
        " WHERE {not_void}"
    )
    statement = fill(statement, not_void=not_void_sql())
    conditions: list[str] = []
    parameters: list[str] = []
    if customer_id is not None:
        conditions.append("i.customer_id = ?")
        parameters.append(customer_id)
    if method is not None:
        conditions.append("r.method = ?")
        parameters.append(method)
    statement += "".join(f" AND {condition}" for condition in conditions)
    statement, bound = narrow(statement, tuple(parameters), window, column="r.paid_on")
    parameters = list(bound)
    statement += " ORDER BY r.paid_on DESC, i.number DESC"
    rows = store.query_all(statement, tuple(parameters))
    return RefundList(
        rows=[
            RefundRow(
                paid_on=row.text("paid_on"),
                customer_code=row.text("code"),
                customer_name=row.text("customer"),
                invoice_number=row.text("invoice"),
                amount_cents=row.integer("amount"),
                method=row.text("method"),
                reason=row.text("reason"),
            )
            for row in rows
        ]
    )


@dataclass(frozen=True)
class MonthRefunds:
    """One month of money handed back, and how many times."""

    month: str
    refunds: int
    amount_cents: int


def refunds_by_month(report: RefundList) -> list[MonthRefunds]:
    """Gather the refunds under the month the money went back, newest first.

    The list is what happened; by month it is whether it is happening more than
    it used to. A month that hands back a fifth of what it took is a month to
    look at the work behind, and no single refund says that. The refunds counted
    are the ones on the list, so the months always add up to it.
    """
    gathered: dict[str, list[RefundRow]] = {}
    for row in report.rows:
        gathered.setdefault(row.paid_on[:7], []).append(row)
    months = [
        MonthRefunds(
            month=month,
            refunds=len(rows),
            amount_cents=sum(row.amount_cents for row in rows),
        )
        for month, rows in gathered.items()
    ]
    return sorted(months, key=lambda item: item.month, reverse=True)
