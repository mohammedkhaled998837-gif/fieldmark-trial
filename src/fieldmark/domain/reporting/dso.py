"""How long the money takes to arrive.

A book can bill well and still run short of cash: what matters is the gap
between the day an invoice went out and the day it was paid. The aged debt page
says what is late today; this says how late this trade's customers are on
average, per account, so a slow payer is a fact about them rather than an
impression about the month.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store


@dataclass(frozen=True)
class AccountDays:
    """One account's settled invoices, and how long the money took."""

    customer_code: str
    name: str
    invoices: int
    average_days: int
    slowest_days: int
    late: int
    late_bp: int


@dataclass(frozen=True)
class DsoReport:
    """Every account that settled an invoice in the window, slowest first."""

    since: str
    until: str
    rows: list[AccountDays] = field(default_factory=list)

    @property
    def invoices(self) -> int:
        """Invoices that were paid inside the window."""
        return sum(row.invoices for row in self.rows)

    @property
    def average_days(self) -> int:
        """The window's own average, weighted by the accounts' invoice counts."""
        if self.invoices == 0:
            return 0
        return round(sum(row.average_days * row.invoices for row in self.rows) / self.invoices)


def days_to_pay(store: Store, *, days: int = 365, until: date | None = None) -> DsoReport:
    """Days from the invoice going out to the last payment landing, per account.

    Only invoices that are paid count: an invoice still owed has no answer to
    the question, and putting it in would drag the average towards today rather
    than towards how the customer pays. The average is weighted by what each
    invoice was worth, because one large invoice paid in ninety days is a
    different fact about a customer than ninety small ones paid on time. The
    window is read on the invoice's own day, so a month of billing is one month
    of answers.
    """
    if days <= 0:
        raise ValueError("the window has to be some days")
    end = until or local_day(store.clock.now(), store.zone)
    start = end - timedelta(days=days - 1)
    rows = store.query_all(
        "WITH paid AS (SELECT p.invoice_id AS invoice_id, max(p.received_on) AS last_on"
        " FROM payment_events p WHERE p.amount_cents>0 AND NOT EXISTS (SELECT 1 FROM "
        "payment_events x WHERE x.id=p.id AND x.amount_cents<0) GROUP BY p.invoice_id)"
        " SELECT c.code AS code, c.name AS name, count(*) AS invoices,"
        " cast(round(sum(i.total_cents * (julianday(paid.last_on) - julianday(i.issued_on)))"
        " / sum(i.total_cents)) AS INTEGER) AS average,"
        " cast(round(max(julianday(paid.last_on) - julianday(i.issued_on))) AS INTEGER)"
        " AS slowest,"
        " sum(CASE WHEN paid.last_on > i.due_on THEN 1 ELSE 0 END) AS late"
        " FROM invoices i JOIN customers c ON c.id = i.customer_id"
        " JOIN paid ON paid.invoice_id = i.id"
        " WHERE i.status = 'paid' AND i.issued_on IS NOT NULL"
        " AND i.issued_on BETWEEN ? AND ?"
        " GROUP BY c.code, c.name ORDER BY average DESC, c.code",
        (start.isoformat(), end.isoformat()),
    )
    found = [
        AccountDays(
            customer_code=row.text("code"),
            name=row.text("name"),
            invoices=row.integer("invoices"),
            average_days=row.integer("average") or 0,
            slowest_days=row.integer("slowest") or 0,
            late=row.integer("late"),
            late_bp=(
                0
                if row.integer("invoices") == 0
                else round(10_000 * row.integer("late") / row.integer("invoices"))
            ),
        )
        for row in rows
    ]
    return DsoReport(since=start.isoformat(), until=end.isoformat(), rows=found)
