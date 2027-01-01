"""Money taken off an invoice that has already gone out.

A credit note is not a payment: the customer never handed anything over, the
business decided some of the bill was wrong. Keeping it in its own record is
what lets a statement show both, and lets the books say why a figure changed.

The amount is the gross figure taken off the invoice, tax included: it reduces
the balance by exactly what the customer was charged, and the tax on the
credited line is not recomputed. An invoice for 100 plus 19% tax credited 119
comes to zero, and one credited 100 still owes the 19.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fieldmark.clock import format_instant, local_day, parse_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.validation import (
    check_integer,
    event_day,
    normalise_code,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError, ValidationError

if TYPE_CHECKING:
    from fieldmark.domain.billing_reads import Invoice

ENTITY = "invoice"
#: The states a bill is in once it has gone out: the only ones money comes off.
CREDITABLE_STATUSES = frozenset({"issued", "part_paid", "paid"})


@dataclass(frozen=True)
class CreditNote:
    """Money taken off an invoice, and why."""

    id: str
    number: str
    invoice_id: str
    customer_id: str
    amount_cents: int
    tax_cents: int
    reason: str
    issued_on: str
    created_at: str
    reversed_at: str | None = None

    @property
    def stands(self) -> bool:
        """Whether the note still counts, which is what ``LIVE_CREDIT_SQL`` says.

        A note entered in error and taken back out is not money on any day, in
        any report. The SQL rule and this property are the same rule in two
        languages, so a report that works in Python filters with this one.
        """
        return self.reversed_at is None

    def stood_on(self, day: str, *, zone: str = "UTC") -> bool:
        """Whether the note counted on a day: it did until it was taken back out.

        A statement re-sent for a past month has to show the notes that stood
        then, so the reversal is compared with the day being read rather than
        with today, and the day it was taken back out is the day where the
        operator is.
        """
        if self.reversed_at is None:
            return True
        return local_day(parse_instant(self.reversed_at), zone).isoformat() > day

    @classmethod
    def from_row(cls, row: Row) -> CreditNote:
        return cls(
            id=row.text("id"),
            number=row.text("number"),
            invoice_id=row.text("invoice_id"),
            customer_id=row.text("customer_id"),
            amount_cents=row.integer("amount_cents"),
            tax_cents=row.integer("tax_cents"),
            reason=row.text("reason"),
            issued_on=row.text("issued_on"),
            created_at=row.text("created_at"),
            reversed_at=row.optional_text("reversed_at"),
        )


class CreditNotes:
    """Reading and writing the credit notes against invoices."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def for_invoice(self, invoice_id: str) -> int:
        """How much of the invoice has been credited back.

        A reversed note is not a credit any more: it was entered in error and
        taken out again, so it counts nowhere.
        """
        return self._store.count(
            "SELECT coalesce(sum(amount_cents), 0) FROM credit_notes"
            " WHERE invoice_id = ? AND reversed_at IS NULL",
            (invoice_id,),
        )

    def reverse(self, credit_id: str, *, reason: str) -> CreditNote:
        """Take a credit note back out of the book, because it was wrong."""
        self.get(credit_id)
        clean = require_text(reason, field="reason", maximum=200)
        with self._store.mutate("invoice.credit_reversed", ENTITY, credit_id, {"reason": clean}):
            # The flag is read inside the write that sets it: read first, two
            # reversals from one reading each passed and the second wrote over
            # the reason the first was reversed for.
            note = self.get(credit_id)
            if note.reversed_at is not None:
                raise ConflictError(
                    "that credit note is already reversed. Use report credits --include-reversed",
                    id=credit_id,
                )
            self._store.execute(
                "UPDATE credit_notes SET reversed_at = ?, reversal_reason = ? WHERE id = ?",
                (format_instant(self._store.clock.now()), clean, credit_id),
            )
        return self.get(credit_id)

    def add(
        self,
        *,
        invoice_id: str,
        number: str,
        amount_cents: int,
        reason: str,
        issued_on: str | None = None,
        separate: bool = False,
    ) -> CreditNote:
        """Write a credit note, refusing one larger than what is still owed.

        The balance the note is measured against is read here, in the same
        transaction that writes it. It used to arrive as an argument, so a
        caller read the balance, and two credits written from the same reading
        each passed the check: the invoice came out owed less than nothing and
        the credit page counted money the business never had.
        """
        amount = check_integer(amount_cents, field="amount_cents", minimum=1)
        clean_reason = require_text(reason, field="reason", maximum=200)
        clean_number = normalise_code(number)
        credit_id = self._store.ids.new("crn")
        now = format_instant(self._store.clock.now())
        from fieldmark.domain.billing_reads import InvoiceReads, credit_tax

        with self._store.transaction():
            invoice = self._creditable(invoice_id, issued_on, amount)
            reads = InvoiceReads(self._store)
            day = event_day(issued_on, field="issued_on", today=self._store.today())
            duplicate = self._store.query_one(
                """SELECT number FROM credit_notes WHERE invoice_id=?
              AND issued_on=? AND amount_cents=? AND reason=? AND reversed_at IS NULL LIMIT 1""",
                (invoice_id, day, amount, clean_reason),
            )
            if duplicate and not separate:
                raise ConflictError(
                    f"Credit {duplicate.text('number')} already recorded for "
                    f"{invoice.number} on {day}. Repeat invoice credit {invoice.number} "
                    "with --separate for a distinct credit."
                )
            outstanding = credit_room(self._store, invoice_id, day)
            # The tax the note takes back follows the bill's own mix, worked out
            # here from the bill: a caller that passed its own figure could hand
            # back more tax than the invoice ever charged.
            tax = credit_tax(
                reads.adjusted_total(invoice_id),
                invoice.tax_cents
                + self._store.count(
                    "SELECT sum(tax_cents) FROM corrections WHERE invoice_id=?", (invoice_id,)
                ),
                amount_cents=amount,
                credited_before_cents=reads.credited_cents(invoice_id),
            )
            if amount + reads.credited_cents(invoice_id) == reads.adjusted_total(invoice_id):
                # A change in the taxable mix or reversal of a rounded slice
                # must not strand a penny on a fully credited document.
                tax = (
                    invoice.tax_cents
                    + self._store.count(
                        "SELECT sum(tax_cents) FROM corrections WHERE invoice_id=?", (invoice_id,)
                    )
                    - self._store.count(
                        "SELECT sum(tax_cents) FROM credit_notes WHERE invoice_id=? AND "
                        "reversed_at IS NULL",
                        (invoice_id,),
                    )
                )
            if amount > outstanding:
                raise ConflictError(
                    f"a credit cannot be more than is still owed before payments on {day}. "
                    f"Check invoice show {invoice.number} and retry invoice credit "
                    f"{invoice.number} with the remaining creditable amount",
                    id=invoice_id,
                    outstanding=outstanding,
                    requested=amount,
                )
            # The account the note lands on is the one the bill was sent to,
            # read off the bill: a caller that passed its own would file money
            # taken off one customer's invoice against another's books.
            self._write(
                credit_id=credit_id,
                invoice_id=invoice_id,
                customer_id=invoice.customer_id,
                number=clean_number,
                amount=amount,
                tax=tax,
                reason=clean_reason,
                issued_on=day,
                now=now,
            )
        return self.get(credit_id)

    def _creditable(self, invoice_id: str, issued_on: str | None, amount: int) -> Invoice:
        """The invoice, once it is one money may still come off.

        A bill that never went out - a draft - is not money owed yet, and a void
        one has left the book. Crediting either takes money off a figure the
        customer never saw, so the rule lives with the write rather than with
        the one caller that used to ask it.
        """
        from fieldmark.domain.billing_reads import InvoiceReads

        invoice = InvoiceReads(self._store).get(invoice_id)
        if invoice.status not in CREDITABLE_STATUSES:
            raise ConflictError(
                f"only an invoice that went out can be credited. Use invoice show {invoice.number}",
                id=invoice_id,
                status=invoice.status,
            )
        day = event_day(issued_on, field="issued_on", today=self._store.today())
        if day is not None and invoice.issued_on is not None and day < invoice.issued_on:
            raise ValidationError(
                f"a credit cannot be dated before the invoice went out on {invoice.issued_on}. "
                f"Use invoice show {invoice.number}",
                field="issued_on",
                issued_on=invoice.issued_on,
            )
        latest = self._store.query_one(
            "SELECT max(desk_day(reversed_at)) AS day FROM credit_notes WHERE invoice_id=? "
            "AND amount_cents=?",
            (invoice_id, amount),
        )
        last = latest.optional_text("day") if latest else None
        if last and day < last:
            raise ConflictError(
                f"A matching credit was reversed on {last}. Use invoice credit "
                f"{invoice.number} --issued {last} with the new reason and number"
            )
        return invoice

    def _write(
        self,
        *,
        credit_id: str,
        invoice_id: str,
        customer_id: str,
        number: str,
        amount: int,
        tax: int,
        reason: str,
        issued_on: str,
        now: str,
    ) -> None:
        """The row itself, always written inside the caller's transaction."""
        if self.find(number) is not None:
            raise ConflictError(
                f"credit note {number} already exists", field="number", value=number
            )
        with self._store.mutate(
            "invoice.credited", ENTITY, credit_id, {"invoice_id": invoice_id, "amount": amount}
        ):
            self._store.execute(
                "INSERT INTO credit_notes (id, number, invoice_id, customer_id, amount_cents,"
                " tax_cents, reason, issued_on, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    credit_id,
                    number,
                    invoice_id,
                    customer_id,
                    amount,
                    tax,
                    reason,
                    issued_on,
                    now,
                ),
            )

    def get(self, credit_id: str) -> CreditNote:
        """One credit note by id."""
        row = self._store.query_one("SELECT * FROM credit_notes WHERE id = ?", (credit_id,))
        if row is None:
            raise NotFoundError(
                f"no credit note with id {credit_id}", entity="credit_note", id=credit_id
            )
        return CreditNote.from_row(row)

    def find(self, number: str) -> CreditNote | None:
        """One credit note by its number, or nothing."""
        row = self._store.query_one(
            "SELECT * FROM credit_notes WHERE number = ?", (normalise_code(number),)
        )
        return None if row is None else CreditNote.from_row(row)

    def listing(self, invoice_id: str) -> list[CreditNote]:
        """The credit notes against one invoice, oldest first."""
        rows = self._store.query_all(
            "SELECT * FROM credit_notes WHERE invoice_id = ? ORDER BY issued_on, number",
            (invoice_id,),
        )
        return [CreditNote.from_row(row) for row in rows]


def credit_room(store: Store, invoice_id: str, day: str) -> int:
    """A backdated credit must fit the claim on every subsequent posting day."""
    return store.count(
        """WITH movements(day, amount) AS (
        SELECT issued_on,total_cents FROM charges WHERE id=?
        UNION ALL SELECT issued_on,-amount_cents FROM credit_events WHERE invoice_id=?
        UNION ALL SELECT ?,0), balances AS (
        SELECT day,sum(sum(amount)) OVER (ORDER BY day) AS room FROM movements GROUP BY day)
        SELECT min(room) FROM balances WHERE day>=?""",
        (invoice_id, invoice_id, day, day),
    )
