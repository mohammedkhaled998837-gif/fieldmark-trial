"""What the business billed and what it collected, month by month.

A single total hides the only thing worth knowing: whether this month is better
or worse than the one before. These rows line the months up so the shape of the
year is visible at a glance.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import cash_sql
from fieldmark.domain.fee_end import fee_balance, shares
from fieldmark.domain.reporting.cash import months_ago
from fieldmark.domain.sql import fill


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
            """WITH movements AS (
      SELECT issued_on AS day,total_cents AS billed,0 AS credited,0 AS paid,0 AS refunded,
          id AS source FROM charges
      UNION ALL SELECT issued_on,0,amount_cents,0,0,invoice_id FROM credit_events
      UNION ALL SELECT received_on,0,0,amount_cents,0,p.invoice_id
        FROM payment_events p JOIN invoices
          i ON
          i.id=p.invoice_id WHERE {cash}
      UNION ALL SELECT paid_on,0,0,0,amount_cents,r.invoice_id
        FROM refund_events r JOIN invoices i ON
          i.id=r.invoice_id WHERE {cash})
      SELECT substr(day,1,7) AS month,sum(billed) AS billed,sum(credited) AS credited,
       sum(paid) AS paid,sum(refunded) AS refunded FROM movements GROUP BY month HAVING
           sum(billed)!=0 OR sum(credited)!=0 OR sum(paid)!=0 OR sum(refunded)!=0
           OR count(DISTINCT source)>1 ORDER BY month
           DESC LIMIT ?""",
            cash=cash_sql(),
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
    credited_tax_cents: int = 0

    @property
    def net_earned_cents(self) -> int:
        """What the month keeps: the fee it earned, less the credits it gave.

        A credit note cancels revenue that was booked, so it comes off the
        earning as well as off the bill, in the month the note was issued: that
        is the month the correction reached the books, whichever month the
        invoice it corrects belongs to.
        """
        return self.earned_cents - (self.credited_cents - self.credited_tax_cents)

    @property
    def deferred_cents(self) -> int:
        """Money billed in the month that belongs to the months after it."""
        return self.invoiced_cents - self.earned_cents


@dataclass(frozen=True)
class AdjustedMonth(MonthEarned):
    """A cancellation credit clears deferred fees without a second loss of income."""

    applied_ahead_cents: int = 0

    @property
    def net_earned_cents(self) -> int:
        return super().net_earned_cents + self.applied_ahead_cents

    @property
    def deferred_cents(self) -> int:
        return super().deferred_cents - self.applied_ahead_cents


def earned_by_month(
    store: Store,
    *,
    months: int = 6,
    contract_id: str | None = None,
    until: date | None = None,
    customer_id: str | None = None,
    applied_ahead: dict[str, int] | None = None,
) -> list[MonthEarned]:
    """What each month earned, as against what it billed.

    A bill is money owed; the fee on it is earned over the days it pays for. A
    year of cover billed in March is a year of earning, so recognising all of it
    in March would make one month look like twelve and the eleven after it look
    empty. Each line that says which days it covers is spread over those days,
    a month at a time, and the cents are divided so that the parts add back up
    to the line: the last month never carries a rounding penny on its own.

    Credits on a cancelled fee first clear the unused portion. Reclassify
    earlier credits in the closing month so the earlier months stay intact.
    """
    if months <= 0:
        raise ValueError("months must be positive")
    rows = store.query_all(
        """SELECT substr(l.issued_on,1,7) AS issued_month, l.amount_cents AS amount,
           l.covers_from,l.covers_to,s.cancelled_on FROM charge_lines l
           LEFT JOIN service_contracts s ON s.id=l.contract_id
           LEFT JOIN work_orders w ON w.id=l.work_order_id
           WHERE (? IS NULL OR l.customer_id=?) AND (? IS NULL OR coalesce(l.contract_id,
           w.contract_id)=?)""",
        (customer_id, customer_id, contract_id, contract_id),
    )
    invoiced, earned = _earnings(rows)
    offsets = applied_ahead
    if offsets is None:
        _, offsets = fee_balance(store, contract_id, customer_id)
    credited_by_month: dict[str, int] = {}
    tax_by_month: dict[str, int] = {}
    for row in store.query_all(
        """SELECT substr(c.issued_on,1,7) AS month,sum(c.amount_cents) AS credited,
           sum(c.tax_cents) AS tax FROM credit_events c WHERE (? IS NULL OR c.customer_id=?)
           AND (? IS NULL OR EXISTS (SELECT 1 FROM invoice_lines l
            LEFT JOIN work_orders w ON w.id=l.work_order_id WHERE l.invoice_id=c.invoice_id
             AND coalesce(l.contract_id,w.contract_id)=?)) GROUP BY month""",
        (customer_id, customer_id, contract_id, contract_id),
    ):
        credited_by_month[row.text("month")] = row.integer("credited")
        tax_by_month[row.text("month")] = row.integer("tax")
    candidates = set(invoiced) | set(earned) | set(credited_by_month)
    if until is not None:
        lower = months_ago(store, months)
        candidates = {m for m in candidates if lower <= m <= until.isoformat()[:7]}
    wanted = sorted(candidates, reverse=True)[:months]
    result: list[MonthEarned] = []
    for month in wanted:
        base = MonthEarned(
            month=month,
            invoiced_cents=invoiced.get(month, 0),
            earned_cents=earned.get(month, 0),
            credited_cents=credited_by_month.get(month, 0),
            credited_tax_cents=tax_by_month.get(month, 0),
        )
        offset = offsets.get(month, 0)
        result.append(
            AdjustedMonth(
                month,
                base.invoiced_cents,
                base.earned_cents,
                base.credited_cents,
                base.credited_tax_cents,
                offset,
            )
            if offset
            else base
        )
    return result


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
    refunded_cents: int
    cash_cents: int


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
            " FROM charges i WHERE i.issued_on IS NOT NULL"
            " AND substr(i.issued_on, 1, 7) >= ? GROUP BY i.customer_id),"
            " credited AS ("
            " SELECT i.customer_id AS cid, coalesce(sum(c.amount_cents), 0) AS credited"
            " FROM credit_events c JOIN invoices i ON i.id = c.invoice_id"
            " WHERE c.issued_on IS NOT NULL AND substr(c.issued_on, 1, 7) >= ?"
            " GROUP BY i.customer_id),"
            " collected AS ("
            " SELECT i.customer_id AS cid, coalesce(sum(p.amount_cents), 0) AS paid"
            " FROM payment_events p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} AND substr(p.received_on, 1, 7) >= ?"
            " GROUP BY i.customer_id),"
            " returned AS (SELECT i.customer_id AS cid, sum(r.amount_cents) AS refunded"
            " FROM refund_events r JOIN invoices i ON i.id=r.invoice_id"
            " WHERE {not_void} AND substr(r.paid_on,1,7)>=? GROUP BY i.customer_id),"
            " accounts AS (SELECT cid FROM billed UNION SELECT cid FROM credited"
            " UNION SELECT cid FROM returned"
            " UNION SELECT cid FROM collected)"
            " SELECT c.code AS code, c.name AS name, coalesce(b.billed, 0) AS billed,"
            " coalesce(cr.credited, 0) AS credited, coalesce(p.paid, 0) AS paid"
            " ,coalesce(r.refunded,0) AS refunded FROM accounts a JOIN customers c ON c.id=a.cid"
            " LEFT JOIN returned r ON r.cid=a.cid"
            " LEFT JOIN billed b ON b.cid = a.cid"
            " LEFT JOIN credited cr ON cr.cid = a.cid"
            " LEFT JOIN collected p ON p.cid = a.cid"
            " ORDER BY billed DESC, c.code",
            not_void=cash_sql(),
        ),
        (first, first, first, first),
    )
    return [
        CustomerRevenue(
            code=row.text("code"),
            name=row.text("name"),
            billed_cents=row.integer("billed"),
            credited_cents=row.integer("credited"),
            collected_cents=row.integer("paid"),
            net_cents=row.integer("billed") - row.integer("credited"),
            refunded_cents=row.integer("refunded"),
            cash_cents=row.integer("paid") - row.integer("refunded"),
        )
        for row in rows
    ]


def _earnings(rows: Sequence[Row]) -> tuple[dict[str, int], dict[str, int]]:
    """Spread each fee, including the opposite slices on withdrawal."""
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
        portions = shares(abs(amount), first, last, row.optional_text("cancelled_on"))
        for slice_month, share in portions.items():
            # Close past slices in the posting month. Future slices cancel in
            # their own months when a prepaid agreement is withdrawn.
            posted = max(slice_month, month)
            earned[posted] = earned.get(posted, 0) + (share if amount >= 0 else -share)
    return invoiced, earned
