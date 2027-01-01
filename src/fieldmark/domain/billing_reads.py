"""Reading invoices: what is on them, what has been paid, what is left.

Every figure a caller asks for about money already on paper is answered here,
so the balance rule is written once and the writing side of billing never has
to repeat it. ``BillingService`` inherits these reads.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.contract_terms import prorate_slice
from fieldmark.domain.credits import CreditNote, CreditNotes
from fieldmark.domain.sql import fill
from fieldmark.domain.validation import normalise_code
from fieldmark.errors import NotFoundError

ENTITY = "invoice"
METHODS = ("bank_transfer", "card", "cash", "cheque")
LINE_KINDS = ("labour", "parts", "contract_fee", "adjustment")
STATUSES = ("draft", "issued", "part_paid", "paid", "void")
OPEN_STATUSES = ("issued", "part_paid")


def cash_sql() -> str:
    """Keep cash returned before a dated withdrawal. Flag undated orphans separately."""
    return fill(
        """({live} OR (i.voided_at IS NOT NULL AND
        (SELECT coalesce(sum(amount_cents),0) FROM main.payment_events WHERE invoice_id=i.id)=
        (SELECT coalesce(sum(amount_cents),0) FROM main.refund_events WHERE invoice_id=i.id)))""",
        live=not_void_sql(),
    )


def not_void_sql(alias: str = "i") -> str:
    """The rule that a void invoice is out of the book entirely.

    Voiding is how a wrong bill is taken out, so a void invoice never collected
    money, never owes any, and the period it covered has to be billable again.
    ``alias`` is the query's own name for the invoices table, because a query
    that joins invoices twice needs the rule twice.
    """
    return f"{alias}.status <> 'void'"


#: The invoice statuses that count as money owed. One definition, because a
#: report that drops one of them stops counting money that is really there.
LIVE_INVOICE_SQL = "i.status IN ('issued', 'part_paid', 'paid')"

#: A credit note counts only while it stands: a reversed one was entered in
#: error and taken out again, so no rule may keep counting it.
LIVE_CREDIT_SQL = "c.reversed_at IS NULL"

#: What has been paid on an invoice, and what has been credited off it.
PAID_CENTS_SQL = (
    "coalesce((SELECT sum(p.amount_cents) FROM payment_events p WHERE p.invoice_id = i.id), 0)"
)
CREDITED_CENTS_SQL = fill(
    "coalesce((SELECT sum(c.amount_cents) FROM credit_notes c"
    " WHERE c.invoice_id = i.id AND {live}), 0)",
    live=LIVE_CREDIT_SQL,
)

#: What has been handed back to the customer on an invoice.
REFUNDED_CENTS_SQL = (
    "coalesce((SELECT sum(r.amount_cents) FROM refund_events r WHERE r.invoice_id = i.id), 0)"
)

#: What is still held on an invoice: money in, less money handed back. A credit
#: note is not part of this figure: it says the bill was wrong, not that the
#: customer got their money back, so it cannot fund a refund.
REFUNDABLE_CENTS_SQL = fill(
    "max(0, {paid} - {refunded})", paid=PAID_CENTS_SQL, refunded=REFUNDED_CENTS_SQL
)

#: Money that is still the business's: received, less handed back. A refund
#: gives money back, so it is money the invoice no longer holds, and the balance
#: it settled has to open again by that much.
NET_PAID_CENTS_SQL = fill(
    "max(0, {paid} - {refunded})", paid=PAID_CENTS_SQL, refunded=REFUNDED_CENTS_SQL
)

#: Everything that has counted against an invoice: the money it still holds and
#: the credits taken off it.
SETTLED_CENTS_SQL = fill(
    "({paid} + {credited})", paid=NET_PAID_CENTS_SQL, credited=CREDITED_CENTS_SQL
)

#: The balance rule, written once for SQL: total less payments less credit notes,
#: never below zero. ``BillingService.outstanding_cents`` is the same rule in
#: Python; every report that says "owed" reads this string so the two cannot drift.
ADJUSTMENT_SQL = (
    "coalesce((SELECT sum(a.amount_cents+a.tax_cents) FROM corrections a WHERE "
    "a.invoice_id=i.id),0)"
)
OUTSTANDING_CENTS_SQL = fill(
    "max(0, i.total_cents + {change} - {settled})", change=ADJUSTMENT_SQL, settled=SETTLED_CENTS_SQL
)


#: The invoices that were money on a day: one that went out and had not been
#: voided by then. An invoice voided later stood on the day being read, so a
#: statement re-sent for that month still shows it. The bound is the instant the
#: day ends where the operator is, so a void at half past midnight in Athens is
#: the next day's and not the day being read.
LIVE_INVOICE_AS_OF_SQL = (
    "(i.status IN ('issued', 'part_paid', 'paid')"
    " OR (i.status = 'void' AND (i.voided_at IS NULL OR i.voided_at >= ?)))"
)

#: A credit note as it stood on a day: it counted then unless it was already
#: taken back out. A note reversed later stood on the day being read, so a
#: statement re-sent for that month still shows it.
LIVE_CREDIT_AS_OF_SQL = "(c.reversed_at IS NULL OR c.reversed_at >= ?)"

#: What had counted against an invoice by a day: the money received by then, and
#: the credits issued by then that still stand. A reversed note is not money on
#: any day, so it is left out here as it is everywhere else.
PAID_AS_OF_SQL = (
    "coalesce((SELECT sum(p.amount_cents) FROM payment_events p"
    " WHERE p.invoice_id = i.id AND p.received_on <= ?), 0)"
)
REFUNDED_AS_OF_SQL = (
    "coalesce((SELECT sum(r.amount_cents) FROM refund_events r"
    " WHERE r.invoice_id = i.id AND r.paid_on <= ?), 0)"
)

NET_PAID_AS_OF_SQL = fill(
    "max(0, {paid} - {refunded})", paid=PAID_AS_OF_SQL, refunded=REFUNDED_AS_OF_SQL
)

CREDITED_AS_OF_SQL = fill(
    "coalesce((SELECT sum(c.amount_cents) FROM credit_notes c"
    " WHERE c.invoice_id = i.id AND {live_as_of} AND c.issued_on <= ?), 0)",
    live_as_of=LIVE_CREDIT_AS_OF_SQL,
)

#: Everything that had counted against an invoice by a day. The four ``?`` are
#: that day, in the order they appear here.
SETTLED_AS_OF_SQL = fill(
    "({paid} + {credited})", paid=NET_PAID_AS_OF_SQL, credited=CREDITED_AS_OF_SQL
)

#: The balance rule as it stood on a day, built from the dated settlement above
#: so the money shown as paid and the money shown as owed can never disagree.
OUTSTANDING_AS_OF_SQL = fill(
    "max(0, i.total_cents + coalesce((SELECT sum(a.amount_cents+a.tax_cents) FROM "
    "corrections a WHERE a.invoice_id=i.id AND a.issued_on<=?),0) - {settled})",
    settled=SETTLED_AS_OF_SQL,
)


def balance_sql(template: str, *, as_of: str | None = None) -> str:
    """Fill a query's ``{balance}`` marker with the shared balance rule.

    Reports write ``{balance}`` where an invoice's outstanding money belongs and
    pass the query through here, so the rule stays written once. A report that
    asks what was owed on a past day passes ``as_of`` and binds that day three
    times, in place of the marker, in the order the statement reads.
    """
    if as_of is None:
        return fill(template, balance=OUTSTANDING_CENTS_SQL)
    return fill(template, balance=OUTSTANDING_AS_OF_SQL)


@dataclass(frozen=True)
class InvoiceLine:
    """One reason the customer owes something."""

    id: str
    kind: str
    description: str
    quantity: int
    unit_price_cents: int
    amount_cents: int
    tax_rate_bp: int
    covers_from: str | None = None
    covers_to: str | None = None


@dataclass(frozen=True)
class Payment:
    """Money received against an invoice."""

    id: str
    amount_cents: int
    received_on: str
    method: str
    reference: str | None
    reason: str | None = None

    @classmethod
    def from_row(cls, row: Row) -> Payment:
        return cls(
            id=row.text("id"),
            amount_cents=row.integer("amount_cents"),
            received_on=row.text("received_on"),
            method=row.text("method"),
            reference=row.optional_text("reference"),
            reason=row.optional_text("reason"),
        )


@dataclass(frozen=True)
class Invoice:
    """A demand for money, with its lines and its total."""

    id: str
    number: str
    customer_id: str
    issued_on: str | None
    due_on: str | None
    status: str
    subtotal_cents: int
    tax_cents: int
    total_cents: int
    notes: str | None
    created_at: str
    updated_at: str
    voided_at: str | None = None

    def stood_on(self, day: str, *, zone: str = "UTC") -> bool:
        """Whether the invoice was money on a day: it was until it was voided.

        A statement re-sent for a past month shows the invoices that stood then,
        so an invoice voided since is still on it. The day it was voided is the
        day where the operator is, so a void at half past midnight in Athens is
        not read as the day before.
        """
        if self.status != "void" or self.voided_at is None:
            return True
        return local_day(parse_instant(self.voided_at), zone).isoformat() > day

    @classmethod
    def from_row(cls, row: Row) -> Invoice:
        return cls(
            id=row.text("id"),
            number=row.text("number"),
            customer_id=row.text("customer_id"),
            issued_on=row.optional_text("issued_on"),
            due_on=row.optional_text("due_on"),
            status=row.text("status"),
            subtotal_cents=row.integer("subtotal_cents"),
            tax_cents=row.integer("tax_cents"),
            total_cents=row.integer("total_cents"),
            notes=row.optional_text("notes"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
            voided_at=row.optional_text("voided_at"),
        )


def status_for_balance(total_cents: int, outstanding_cents: int) -> str:
    """The status an invoice's own balance says it is in.

    One rule for every road to a status: a payment, a credit, and a credit taken
    back all leave the invoice reading what its balance says, so a report can
    trust the status instead of recomputing the balance to check it.
    """
    if outstanding_cents <= 0:
        return "paid"
    if outstanding_cents >= total_cents:
        return "issued"
    return "part_paid"


def credit_tax(
    total_cents: int,
    tax_cents: int,
    *,
    amount_cents: int,
    credited_before_cents: int = 0,
) -> int:
    """The tax a credit of ``amount_cents`` takes back off an invoice.

    A credit is a gross figure, so the tax it removes follows the invoice's own
    mix: the same share of tax the invoice charged, applied to the amount.
    ``credited_before_cents`` is what standing notes have already taken off the
    invoice, so the share is measured on the running total rather than on each
    note alone: rounding every note by itself can hand back a cent more than the
    invoice charged, and a full credit has to return exactly the tax.
    """
    if amount_cents <= 0 or total_cents <= 0:
        return 0
    before = min(max(credited_before_cents, 0), total_cents)
    after = min(before + amount_cents, total_cents)
    return prorate_slice(tax_cents, before=before, taken=after - before, total=total_cents)


class InvoiceReads:
    """What the book says about an invoice that already exists."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def paid_cents(self, invoice_id: str) -> int:
        """How much of the invoice has been received."""
        return self._store.count(
            "SELECT coalesce(sum(amount_cents), 0) FROM payment_events WHERE invoice_id = ?",
            (invoice_id,),
        )

    def credited_cents(self, invoice_id: str) -> int:
        """How much of the invoice has been credited back."""
        return CreditNotes(self._store).for_invoice(invoice_id)

    def net_paid_cents(self, invoice_id: str) -> int:
        """Money the invoice still holds: received, less handed back."""
        return max(0, self.paid_cents(invoice_id) - self.refunded_cents(invoice_id))

    def settled_cents(self, invoice_id: str) -> int:
        """Everything that has counted against the invoice: net money and credits.

        One figure, used everywhere, so a payment, a refund and a credit note can
        never be counted against different bases. A refund puts the balance back
        up by what it gave away, because that money is no longer held.
        """
        return self.net_paid_cents(invoice_id) + self.credited_cents(invoice_id)

    def refunded_cents(self, invoice_id: str) -> int:
        """How much of the money received has been handed back."""
        return self._store.count(
            "SELECT coalesce(sum(amount_cents), 0) FROM refund_events WHERE invoice_id = ?",
            (invoice_id,),
        )

    def refundable_cents(self, invoice_id: str) -> int:
        """Cash still available. A paid correction releases only its excess."""
        cash = self.net_paid_cents(invoice_id)
        if self._store.count(
            """WITH reductions(day,seq) AS (
               SELECT issued_on,id FROM corrections WHERE invoice_id=? AND amount_cents<0
               UNION ALL SELECT issued_on,NULL FROM credit_notes
               WHERE invoice_id=? AND reversed_at IS NULL)
            SELECT count(*) FROM reductions a JOIN invoices i ON i.id=?
            WHERE (SELECT coalesce(sum(amount_cents),0) FROM payment_events WHERE invoice_id=i.id
                 AND received_on<=a.day)
             - (SELECT coalesce(sum(amount_cents),0) FROM refund_events WHERE invoice_id=i.id
                 AND paid_on<a.day)
             + (SELECT coalesce(sum(amount_cents),0) FROM credit_events
                WHERE invoice_id=i.id AND issued_on<=a.day)
             > i.total_cents+(SELECT coalesce(sum(b.amount_cents+b.tax_cents),0) FROM corrections b
                WHERE b.invoice_id=i.id AND b.issued_on<=a.day AND (a.seq IS NULL OR
                    b.id<=a.seq))""",
            (invoice_id, invoice_id, invoice_id),
        ):
            return min(cash, self.excess(invoice_id))
        return cash

    def refunds(self, invoice_id: str) -> list[Payment]:
        """The money handed back on one invoice, oldest first."""
        self.get(invoice_id)
        rows = self._store.query_all(
            "SELECT id, amount_cents, paid_on AS received_on, method, reference,reason FROM "
            "refund_events"
            " WHERE invoice_id = ? ORDER BY paid_on",
            (invoice_id,),
        )
        return [Payment.from_row(row) for row in rows]

    def outstanding_cents(self, invoice_id: str) -> int:
        """What is still owed on the invoice, after payments and credits.

        A void invoice owes nothing: voiding is how a wrong bill leaves the
        book, and ``not_void_sql`` says so in every query. This is the same rule
        in Python, so a caller that asks the service gets the figure the reports
        use rather than the total of a bill that no longer exists.
        """
        invoice = self.get(invoice_id)
        if invoice.status == "void":
            return 0
        return max(0, self.adjusted_total(invoice_id) - self.settled_cents(invoice_id))

    def claim_on(self, invoice_id: str, day: str) -> int:
        """The gross claim after all postings up to this day."""
        return self._store.count(
            "SELECT sum(total_cents) FROM charges WHERE id=? AND issued_on<=?", (invoice_id, day)
        )

    def balance_on(self, invoice_id: str, day: str) -> int:
        """Claim less the cash and credits that stood on this business day."""
        return self._store.count(
            """SELECT max(0,?
              -(SELECT coalesce(sum(amount_cents),0) FROM credit_events
                WHERE invoice_id=? AND issued_on<=?)
              -(SELECT coalesce(sum(amount_cents),0) FROM payment_events
                WHERE invoice_id=? AND received_on<=?)
              +(SELECT coalesce(sum(amount_cents),0) FROM refund_events
                WHERE invoice_id=? AND paid_on<=?))""",
            (self.claim_on(invoice_id, day), invoice_id, day, invoice_id, day, invoice_id, day),
        )

    def adjusted_total(self, invoice_id: str) -> int:
        return self._store.count(
            fill(
                "SELECT i.total_cents+{change} FROM invoices i WHERE i.id=?", change=ADJUSTMENT_SQL
            ),
            (invoice_id,),
        )

    def excess(self, invoice_id: str) -> int:
        return max(0, self.settled_cents(invoice_id) - self.adjusted_total(invoice_id))

    def sync_status(self, invoice_id: str) -> None:
        total = self.adjusted_total(invoice_id)
        status = status_for_balance(total, self.outstanding_cents(invoice_id))
        self._store.execute("UPDATE invoices SET status=? WHERE id=?", (status, invoice_id))

    def find_credit(self, number: str) -> CreditNote | None:
        """One credit note by its number, if the book has it."""
        return CreditNotes(self._store).find(number)

    def credits(self, invoice_id: str) -> list[CreditNote]:
        """The credit notes against one invoice, oldest first."""
        return CreditNotes(self._store).listing(invoice_id)

    def lines(self, invoice_id: str) -> list[InvoiceLine]:
        """The lines of an invoice, in the order they were written."""
        self.get(invoice_id)
        rows = self._store.query_all(
            "SELECT id, kind, description, quantity, unit_price_cents, amount_cents,"
            " tax_rate_bp, covers_from, covers_to"
            " FROM invoice_lines WHERE invoice_id = ? ORDER BY position",
            (invoice_id,),
        )
        return [
            InvoiceLine(
                id=row.text("id"),
                kind=row.text("kind"),
                description=row.text("description"),
                quantity=row.integer("quantity"),
                unit_price_cents=row.integer("unit_price_cents"),
                amount_cents=row.integer("amount_cents"),
                tax_rate_bp=row.integer("tax_rate_bp"),
                covers_from=row.optional_text("covers_from"),
                covers_to=row.optional_text("covers_to"),
            )
            for row in rows
        ]

    def payments(self, invoice_id: str) -> list[Payment]:
        self.get(invoice_id)
        rows = self._store.query_all(
            "SELECT id, amount_cents, received_on, method, reference,reason FROM payment_events"
            " WHERE invoice_id = ? ORDER BY received_on",
            (invoice_id,),
        )
        return [Payment.from_row(row) for row in rows]

    def get(self, invoice_id: str) -> Invoice:
        row = self._store.query_one("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
        if row is None:
            raise NotFoundError(f"no invoice with id {invoice_id}", entity=ENTITY, id=invoice_id)
        return Invoice.from_row(row)

    def find_by_number(self, number: str) -> Invoice | None:
        row = self._store.query_one(
            "SELECT * FROM invoices WHERE number = ?", (normalise_code(number),)
        )
        return None if row is None else Invoice.from_row(row)

    def list_for_customer(self, customer_id: str) -> list[Invoice]:
        rows = self._store.query_all(
            "SELECT * FROM invoices WHERE customer_id = ? ORDER BY created_at", (customer_id,)
        )
        return [Invoice.from_row(row) for row in rows]

    def list_all(self) -> list[Invoice]:
        """Every invoice in the book, oldest number first."""
        rows = self._store.query_all("SELECT * FROM invoices ORDER BY number")
        return [Invoice.from_row(row) for row in rows]

    def list_open(self) -> list[Invoice]:
        rows = self._store.query_all(
            "SELECT * FROM invoices WHERE status IN ('issued', 'part_paid') ORDER BY due_on"
        )
        return [Invoice.from_row(row) for row in rows]
