"""Money against an invoice: what came in, and what went back.

Kept apart from the module that raises the bill because these are the two moves
that change the money rather than the paperwork, and both have to leave the
invoice reading what its balance says. ``BillingService`` takes this in as one
of its halves, so a caller still has one object.
"""

from __future__ import annotations

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import (
    METHODS,
    OPEN_STATUSES,
    Invoice,
    InvoiceReads,
    status_for_balance,
)
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    check_iso_date,
    optional_text,
    require_text,
)
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.ids import INVOICE

#: The entity name every audit row about an invoice carries.
ENTITY = "invoice"


class PaymentsMixin(InvoiceReads):
    """The money moves on an invoice: a payment in, a refund out.

    It reads the invoice through ``InvoiceReads``, so the balance it checks
    against is the same one every report checks against.
    """

    _store: Store

    def record_payment(
        self,
        invoice_id: str,
        *,
        amount_cents: int,
        received_on: str,
        method: str,
        reference: str | None = None,
    ) -> Invoice:
        """Record money received, refusing more than the invoice asks for."""
        invoice = self.get(invoice_id)
        if invoice.status not in OPEN_STATUSES:
            raise ConflictError(
                "only an open invoice can take a payment", id=invoice_id, status=invoice.status
            )
        amount = check_integer(amount_cents, field="amount_cents", minimum=1)
        day = check_iso_date(received_on, field="received_on")
        if day is None:
            raise ValidationError("a payment needs a date", field="received_on")
        if invoice.issued_on is not None and day < invoice.issued_on:
            # A statement for a day skips a bill that had not gone out yet, so
            # money dated before the invoice would be counted nowhere on it.
            raise ValidationError(
                "money cannot arrive before the invoice went out",
                field="received_on",
                issued_on=invoice.issued_on,
            )
        chosen_method = check_choice(method, field="method", allowed=METHODS)
        with self._store.mutate(
            "invoice.payment_received",
            ENTITY,
            invoice_id,
            {"amount_cents": amount},
        ):
            # The settled figure is read inside the write, beside the insert:
            # read outside, two payments could each pass the same reading and
            # the invoice would end up holding more than it asked for.
            settled = self.settled_cents(invoice_id)
            remaining = max(0, invoice.total_cents - settled)
            if amount > remaining:
                raise ConflictError(
                    "that payment would take the invoice above what is still owed",
                    id=invoice_id,
                    outstanding=remaining,
                    offered=amount,
                )
            status = status_for_balance(
                invoice.total_cents, max(0, invoice.total_cents - settled - amount)
            )
            self._store.execute(
                "INSERT INTO payments (id, invoice_id, amount_cents, received_on, method,"
                " reference, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    self._store.ids.new(INVOICE),
                    invoice_id,
                    amount,
                    day,
                    chosen_method,
                    optional_text(reference, field="reference", maximum=80),
                    format_instant(self._store.clock.now()),
                ),
            )
            self._store.execute(
                "UPDATE invoices SET status = ?, updated_at = ? WHERE id = ?",
                (status, format_instant(self._store.clock.now()), invoice_id),
            )
        return self.get(invoice_id)

    def record_refund(
        self,
        invoice_id: str,
        *,
        amount_cents: int,
        paid_on: str,
        method: str,
        reason: str,
        reference: str | None = None,
    ) -> Invoice:
        """Hand money back to the customer, refusing more than is still held."""
        invoice = self.get(invoice_id)
        if invoice.status == "void":
            raise ConflictError("a void invoice holds no money", id=invoice_id)
        amount = check_integer(amount_cents, field="amount_cents", minimum=1)
        day = check_iso_date(paid_on, field="paid_on")
        if day is None:
            raise ValidationError("a refund needs a date", field="paid_on")
        if invoice.issued_on is not None and day < invoice.issued_on:
            # A statement for a day skips a bill that had not gone out yet, so a
            # refund dated before it would leave an account with nothing on it.
            raise ValidationError(
                "a refund cannot be dated before the invoice went out",
                field="paid_on",
                issued_on=invoice.issued_on,
            )
        first = self._store.query_one(
            "SELECT min(received_on) AS first FROM payments WHERE invoice_id = ?", (invoice_id,)
        )
        arrived = first.optional_text("first") if first is not None else None
        if arrived is not None and day < arrived:
            # Money cannot go back on a day before it came in: the cash page
            # would show it leaving before it landed, and a statement for a day
            # between the two would hold a refund it never received.
            raise ValidationError(
                "a refund cannot be dated before the money arrived",
                field="paid_on",
                received_on=arrived,
            )
        chosen_method = check_choice(method, field="method", allowed=METHODS)
        clean_reason = require_text(reason, field="reason", maximum=200)
        with self._store.mutate(
            "invoice.refunded", ENTITY, invoice_id, {"amount_cents": amount, "reason": clean_reason}
        ):
            # Read beside the insert, so two refunds written from one reading
            # cannot hand back more than the invoice holds between them.
            held = self.refundable_cents(invoice_id)
            if amount > held:
                raise ConflictError(
                    "that refund is more than the invoice still holds",
                    id=invoice_id,
                    refundable=held,
                    offered=amount,
                )
            self._store.execute(
                "INSERT INTO refunds (id, invoice_id, amount_cents, paid_on, method, reference,"
                " reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    self._store.ids.new(INVOICE),
                    invoice_id,
                    amount,
                    day,
                    chosen_method,
                    optional_text(reference, field="reference", maximum=80),
                    clean_reason,
                    format_instant(self._store.clock.now()),
                ),
            )
        status = status_for_balance(invoice.total_cents, self.outstanding_cents(invoice_id))
        if invoice.status != status and invoice.status in {"issued", "part_paid", "paid"}:
            with self._store.mutate(
                "invoice.status_from_balance", ENTITY, invoice_id, {"status": status}
            ):
                self._store.execute(
                    "UPDATE invoices SET status = ?, updated_at = ? WHERE id = ?",
                    (status, format_instant(self._store.clock.now()), invoice_id),
                )
        return self.get(invoice_id)
