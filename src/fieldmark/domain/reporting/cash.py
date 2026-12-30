"""Money in, money out, and what the month kept.

The revenue report answers an accountant's question: what was billed, what was
credited, what was collected. This answers the bank's: how much actually moved,
in which direction, in which month. A refund is the difference between the two,
and a month can look good on paper and be down at the bank.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.sql import fill


@dataclass(frozen=True)
class MonthCash:
    """One month of money that moved.

    The net is a field rather than a property so that a JSON reader sees it: a
    property is not in the record the command prints.
    """

    month: str
    in_cents: int
    out_cents: int
    net_cents: int


def cash_by_month(store: Store, *, months: int = 6) -> list[MonthCash]:
    """The last ``months`` months that saw money move, newest first.

    A payment is counted on the day it was received and a refund on the day it
    went back, which are the days the bank saw them. A void invoice is left out
    of both, because the charge it took money against never stood.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        fill(
            "WITH moved AS ("
            " SELECT substr(p.received_on, 1, 7) AS month,"
            " coalesce(sum(p.amount_cents), 0) AS money_in, 0 AS money_out"
            " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} GROUP BY month"
            " UNION ALL SELECT substr(r.paid_on, 1, 7) AS month, 0 AS money_in,"
            " coalesce(sum(r.amount_cents), 0) AS money_out"
            " FROM refunds r JOIN invoices i ON i.id = r.invoice_id"
            " WHERE {not_void} GROUP BY month)"
            " SELECT month, sum(money_in) AS money_in, sum(money_out) AS money_out"
            " FROM moved GROUP BY month ORDER BY month DESC LIMIT ?",
            not_void=not_void_sql(),
        ),
        (months,),
    )
    return [
        MonthCash(
            month=row.text("month"),
            in_cents=row.integer("money_in"),
            out_cents=row.integer("money_out"),
            net_cents=row.integer("money_in") - row.integer("money_out"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class MethodCash:
    """One way money arrives, and what came in and went back out that way."""

    method: str
    in_cents: int
    out_cents: int
    net_cents: int


def cash_by_method(store: Store, *, months: int = 6) -> list[MethodCash]:
    """What moved on each method in the last ``months`` months.

    The same two rules as the month view: a payment counts on the day it was
    received, a refund on the day it went back, and a void invoice is out of
    both. The methods are the ones the book allows, so a reconciliation against
    a bank statement can go down the page one line at a time.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        fill(
            "WITH moved AS ("
            " SELECT p.method AS method, coalesce(sum(p.amount_cents), 0) AS money_in,"
            " 0 AS money_out FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} AND substr(p.received_on, 1, 7) >= ? GROUP BY p.method"
            " UNION ALL SELECT r.method AS method, 0 AS money_in,"
            " coalesce(sum(r.amount_cents), 0) AS money_out"
            " FROM refunds r JOIN invoices i ON i.id = r.invoice_id"
            " WHERE {not_void} AND substr(r.paid_on, 1, 7) >= ? GROUP BY r.method)"
            " SELECT method, sum(money_in) AS money_in, sum(money_out) AS money_out"
            " FROM moved GROUP BY method ORDER BY sum(money_in) DESC, method",
            not_void=not_void_sql(),
        ),
        (months_ago(store, months), months_ago(store, months)),
    )
    return [
        MethodCash(
            method=row.text("method"),
            in_cents=row.integer("money_in"),
            out_cents=row.integer("money_out"),
            net_cents=row.integer("money_in") - row.integer("money_out"),
        )
        for row in rows
    ]


def months_ago(store: Store, months: int) -> str:
    """The first day of the month ``months`` back, as the month view counts it."""
    today = local_day(store.clock.now(), store.zone)
    month_index = today.year * 12 + (today.month - 1) - (months - 1)
    year, month = divmod(month_index, 12)
    return f"{year:04d}-{month + 1:02d}"


@dataclass(frozen=True)
class MonthMethodCash:
    """One way of paying, in one month, and what moved on it."""

    month: str
    method: str
    in_cents: int
    out_cents: int
    net_cents: int


def cash_by_month_and_method(store: Store, *, months: int = 6) -> list[MonthMethodCash]:
    """What moved on each method, month by month, newest month first.

    The method view answers a reconciliation question and the month view answers
    a trend question; a book that had a good month on one method and a bad one on
    another cannot be read from either alone. Every row is one method in one
    month, on the same two rules as both views: a payment counts on the day it
    was received, a refund on the day it went back, and a void invoice is in
    neither. A month with nothing on a method simply has no row for it.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        fill(
            "WITH moved AS ("
            " SELECT substr(p.received_on, 1, 7) AS month, p.method AS method,"
            " coalesce(sum(p.amount_cents), 0) AS money_in, 0 AS money_out"
            " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} AND substr(p.received_on, 1, 7) >= ?"
            " GROUP BY month, method"
            " UNION ALL SELECT substr(r.paid_on, 1, 7) AS month, r.method AS method,"
            " 0 AS money_in, coalesce(sum(r.amount_cents), 0) AS money_out"
            " FROM refunds r JOIN invoices i ON i.id = r.invoice_id"
            " WHERE {not_void} AND substr(r.paid_on, 1, 7) >= ?"
            " GROUP BY month, method)"
            " SELECT month, method, sum(money_in) AS money_in, sum(money_out) AS money_out"
            " FROM moved GROUP BY month, method"
            " ORDER BY month DESC, sum(money_in) DESC, method",
            not_void=not_void_sql(),
        ),
        (months_ago(store, months), months_ago(store, months)),
    )
    return [
        MonthMethodCash(
            month=row.text("month"),
            method=row.text("method"),
            in_cents=row.integer("money_in"),
            out_cents=row.integer("money_out"),
            net_cents=row.integer("money_in") - row.integer("money_out"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class CustomerCash:
    """One account, what it paid and what was handed back to it, and by which way."""

    customer_code: str
    method: str
    in_cents: int
    out_cents: int
    net_cents: int


def cash_by_customer(store: Store, *, months: int = 6) -> list[CustomerCash]:
    """Gather the money that moved under the account it moved for, biggest first.

    The method view is the reconciliation: one line per way of paying, against
    the bank. The account view is the collection one: an account that pays by
    transfer a month late and one that pays cash on the day are different
    customers, and a single line per method cannot tell them apart. The rules are
    the month view's rules: a payment counts on the day it arrived, a refund on
    the day it went back, and a void invoice is in neither half.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        fill(
            "WITH moved AS ("
            " SELECT c.code AS code, p.method AS method,"
            " coalesce(sum(p.amount_cents), 0) AS money_in, 0 AS money_out"
            " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " JOIN customers c ON c.id = i.customer_id"
            " WHERE {not_void} AND substr(p.received_on, 1, 7) >= ?"
            " GROUP BY c.code, p.method"
            " UNION ALL SELECT c.code AS code, r.method AS method, 0 AS money_in,"
            " coalesce(sum(r.amount_cents), 0) AS money_out"
            " FROM refunds r JOIN invoices i ON i.id = r.invoice_id"
            " JOIN customers c ON c.id = i.customer_id"
            " WHERE {not_void} AND substr(r.paid_on, 1, 7) >= ?"
            " GROUP BY c.code, r.method)"
            " SELECT code, method, sum(money_in) AS money_in, sum(money_out) AS money_out"
            " FROM moved GROUP BY code, method"
            " ORDER BY sum(money_in) - sum(money_out) DESC, code, method",
            not_void=not_void_sql(),
        ),
        (months_ago(store, months), months_ago(store, months)),
    )
    return [
        CustomerCash(
            customer_code=row.text("code"),
            method=row.text("method"),
            in_cents=row.integer("money_in"),
            out_cents=row.integer("money_out"),
            net_cents=row.integer("money_in") - row.integer("money_out"),
        )
        for row in rows
    ]
