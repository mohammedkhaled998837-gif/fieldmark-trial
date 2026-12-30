"""What the business billed and what it collected, month by month.

A single total hides the only thing worth knowing: whether this month is better
or worse than the one before. These rows line the months up so the shape of the
year is visible at a glance.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import LIVE_CREDIT_SQL, LIVE_INVOICE_SQL, not_void_sql
from fieldmark.domain.reporting.cash import months_ago
from fieldmark.domain.sql import fill
from fieldmark.money import allocate


@dataclass(frozen=True)
class MonthRevenue:
    """One month of billing and collection."""

    month: str
    billed_cents: int
    credited_cents: int
    collected_cents: int
    refunded_cents: int = 0
    cash_cents: int = 0

    @property
    def net_cents(self) -> int:
        """What the month billed, less what it credited off the bills."""
        return self.billed_cents - self.credited_cents


def revenue_by_month(store: Store, *, months: int = 6) -> list[MonthRevenue]:
    """The last ``months`` months, oldest first, with billing and collection.

    Billing is counted on the day the invoice went out, not when it was drafted,
    because a draft is not money owed. Collection is counted on the day the
    payment was received, which is the month the bank saw it.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        fill(
            "WITH months AS ("
            " SELECT strftime('%Y-%m', i.issued_on) AS month FROM invoices i"
            " WHERE {live} AND i.issued_on IS NOT NULL"
            " UNION SELECT substr(c.issued_on, 1, 7) FROM credit_notes c"
            " JOIN invoices i ON i.id = c.invoice_id"
            " WHERE {live} AND {live_credit}"
            " UNION SELECT substr(p.received_on, 1, 7) FROM payments p"
            " JOIN invoices i ON i.id = p.invoice_id WHERE {not_void}"
            " UNION SELECT substr(r.paid_on, 1, 7) FROM refunds r"
            " JOIN invoices i ON i.id = r.invoice_id WHERE {not_void}),"
            " billing_months AS ("
            " SELECT strftime('%Y-%m', i.issued_on) AS month,"
            " coalesce(sum(i.total_cents), 0) AS billed"
            " FROM invoices i WHERE {live}"
            " AND i.issued_on IS NOT NULL GROUP BY month),"
            " credit_months AS ("
            " SELECT substr(c.issued_on, 1, 7) AS month,"
            " coalesce(sum(c.amount_cents), 0) AS credited"
            " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
            " WHERE {live} AND {live_credit} GROUP BY month),"
            " collected_months AS ("
            " SELECT substr(p.received_on, 1, 7) AS month, coalesce(sum(p.amount_cents), 0) AS paid"
            " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} GROUP BY month),"
            " refund_months AS ("
            " SELECT substr(r.paid_on, 1, 7) AS month, coalesce(sum(r.amount_cents), 0) AS refunded"
            " FROM refunds r JOIN invoices i ON i.id = r.invoice_id"
            " WHERE {not_void} GROUP BY month)"
            " SELECT m.month AS month, coalesce(b.billed, 0) AS billed,"
            " coalesce(c.credited, 0) AS credited, coalesce(p.paid, 0) AS paid,"
            " coalesce(r.refunded, 0) AS refunded FROM months m"
            " LEFT JOIN billing_months b ON b.month = m.month"
            " LEFT JOIN credit_months c ON c.month = m.month"
            " LEFT JOIN collected_months p ON p.month = m.month"
            " LEFT JOIN refund_months r ON r.month = m.month"
            " ORDER BY m.month DESC LIMIT ?",
            live=LIVE_INVOICE_SQL,
            live_credit=LIVE_CREDIT_SQL,
            not_void=not_void_sql(),
        ),
        (months,),
    )
    return [
        MonthRevenue(
            month=row.text("month"),
            billed_cents=row.integer("billed"),
            credited_cents=row.integer("credited"),
            collected_cents=row.integer("paid"),
            refunded_cents=row.integer("refunded"),
            cash_cents=row.integer("paid") - row.integer("refunded"),
        )
        for row in reversed(rows)
    ]


@dataclass(frozen=True)
class MonthEarned:
    """One month's billing, what it earned, and what was credited off it."""

    month: str
    invoiced_cents: int
    earned_cents: int
    credited_cents: int = 0

    @property
    def net_earned_cents(self) -> int:
        """What the month keeps: the fee it earned, less the credits it gave.

        A credit note cancels revenue that was booked, so it comes off the
        earning as well as off the bill, in the month the note was issued: that
        is the month the correction reached the books, whichever month the
        invoice it corrects belongs to.
        """
        return self.earned_cents - self.credited_cents

    @property
    def deferred_cents(self) -> int:
        """Money billed in the month that belongs to the months after it."""
        return self.invoiced_cents - self.earned_cents


def _month_slices(first: date, last: date) -> list[tuple[str, int]]:
    """Every month a day range touches, with how many of its days are inside."""
    slices: list[tuple[str, int]] = []
    day = first
    while day < last:
        month_end = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
        edge = min(month_end, last)
        slices.append((day.strftime("%Y-%m"), (edge - day).days))
        day = edge
    return slices


def earned_by_month(
    store: Store, *, months: int = 6, contract_id: str | None = None
) -> list[MonthEarned]:
    """What each month earned, as against what it billed.

    A bill is money owed; the fee on it is earned over the days it pays for. A
    year of cover billed in March is a year of earning, so recognising all of it
    in March would make one month look like twelve and the eleven after it look
    empty. Each line that says which days it covers is spread over those days,
    a month at a time, and the cents are divided so that the parts add back up
    to the line: the last month never carries a rounding penny on its own.

    A credit note is not part of this figure. A credit says the bill was wrong,
    so it comes off what the month billed; the days of cover it was given for
    were still served, and the earning for them does not move.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        fill(
            "SELECT strftime('%Y-%m', i.issued_on) AS issued_month,"
            " l.amount_cents AS amount, l.covers_from AS covers_from, l.covers_to AS covers_to"
            " FROM invoice_lines l JOIN invoices i ON i.id = l.invoice_id"
            " WHERE {live} AND i.issued_on IS NOT NULL{only_contract}",
            live=LIVE_INVOICE_SQL,
            only_contract=" AND l.contract_id = ?" if contract_id is not None else "",
        ),
        (contract_id,) if contract_id is not None else (),
    )
    invoiced: dict[str, int] = {}
    earned: dict[str, int] = {}
    for row in rows:
        amount = row.integer("amount")
        month = row.text("issued_month")
        invoiced[month] = invoiced.get(month, 0) + amount
        first = row.optional_text("covers_from")
        last = row.optional_text("covers_to")
        if first is None or last is None or first >= last:
            earned[month] = earned.get(month, 0) + amount
            continue
        slices = _month_slices(date.fromisoformat(first), date.fromisoformat(last))
        for (slice_month, _days), share in zip(
            slices, allocate(amount, [days for _, days in slices]), strict=True
        ):
            earned[slice_month] = earned.get(slice_month, 0) + share
    credited_by_month: dict[str, int] = {}
    for row in store.query_all(
        fill(
            "SELECT substr(c.issued_on, 1, 7) AS month,"
            " coalesce(sum(c.amount_cents), 0) AS credited"
            " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
            " WHERE {live} AND {live_credit}{only_contract} GROUP BY month",
            live=LIVE_INVOICE_SQL,
            live_credit=LIVE_CREDIT_SQL,
            only_contract=(
                " AND EXISTS (SELECT 1 FROM invoice_lines l"
                " WHERE l.invoice_id = i.id AND l.contract_id = ?)"
                if contract_id is not None
                else ""
            ),
        ),
        (contract_id,) if contract_id is not None else (),
    ):
        credited_by_month[row.text("month")] = row.integer("credited")
    wanted = sorted(set(invoiced) | set(earned) | set(credited_by_month), reverse=True)[:months]
    return [
        MonthEarned(
            month=month,
            invoiced_cents=invoiced.get(month, 0),
            earned_cents=earned.get(month, 0),
            credited_cents=credited_by_month.get(month, 0),
        )
        for month in wanted
    ]


@dataclass(frozen=True)
class CustomerRevenue:
    """One account's billing and collection over the months the report covers.

    Every figure is a field, including the net, so that a reader of the JSON
    sees the same numbers the table prints.
    """

    code: str
    name: str
    billed_cents: int
    credited_cents: int
    collected_cents: int
    net_cents: int


def revenue_by_customer(store: Store, *, months: int = 6) -> list[CustomerRevenue]:
    """Who the last ``months`` months of billing came from, biggest biller first.

    The month view answers whether this month beat the one before it. This one
    answers who is carrying the book, which is the question before a price rise
    or a collections call. An account that bills a lot and pays none of it is
    the one worth ringing, so what was collected sits beside what was billed
    rather than only under it, and the net is the bill less the credit notes
    given against it, counted on the same months as the month view.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    first = months_ago(store, months)
    rows = store.query_all(
        fill(
            "WITH billed AS ("
            " SELECT i.customer_id AS cid, coalesce(sum(i.total_cents), 0) AS billed"
            " FROM invoices i WHERE {live} AND i.issued_on IS NOT NULL"
            " AND substr(i.issued_on, 1, 7) >= ? GROUP BY i.customer_id),"
            " credited AS ("
            " SELECT i.customer_id AS cid, coalesce(sum(c.amount_cents), 0) AS credited"
            " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
            " WHERE {live} AND {live_credit} AND substr(c.issued_on, 1, 7) >= ?"
            " GROUP BY i.customer_id),"
            " collected AS ("
            " SELECT i.customer_id AS cid, coalesce(sum(p.amount_cents), 0) AS paid"
            " FROM payments p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} AND substr(p.received_on, 1, 7) >= ?"
            " GROUP BY i.customer_id),"
            " accounts AS (SELECT cid FROM billed UNION SELECT cid FROM credited"
            " UNION SELECT cid FROM collected)"
            " SELECT c.code AS code, c.name AS name, coalesce(b.billed, 0) AS billed,"
            " coalesce(cr.credited, 0) AS credited, coalesce(p.paid, 0) AS paid"
            " FROM accounts a JOIN customers c ON c.id = a.cid"
            " LEFT JOIN billed b ON b.cid = a.cid"
            " LEFT JOIN credited cr ON cr.cid = a.cid"
            " LEFT JOIN collected p ON p.cid = a.cid"
            " ORDER BY billed DESC, c.code",
            live=LIVE_INVOICE_SQL,
            live_credit=LIVE_CREDIT_SQL,
            not_void=not_void_sql(),
        ),
        (first, first, first),
    )
    return [
        CustomerRevenue(
            code=row.text("code"),
            name=row.text("name"),
            billed_cents=row.integer("billed"),
            credited_cents=row.integer("credited"),
            collected_cents=row.integer("paid"),
            net_cents=row.integer("billed") - row.integer("credited"),
        )
        for row in rows
    ]
