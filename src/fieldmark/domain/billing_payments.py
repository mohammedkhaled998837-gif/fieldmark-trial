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
    ADJUSTMENT_SQL,
    LIVE_INVOICE_SQL,
    METHODS,
    OPEN_STATUSES,
    OUTSTANDING_CENTS_SQL,
    Invoice,
    InvoiceReads,
    status_for_balance,
)
from fieldmark.domain.cash_entries import cash_floor, check_duplicate
from fieldmark.domain.sql import fill
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    check_iso_date,
    event_day,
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
        separate: bool = False,
    ) -> Invoice:
        """Record money received, refusing more than the invoice asks for."""
        invoice = self.get(invoice_id)
        if invoice.status not in (*OPEN_STATUSES, "paid"):
            raise ConflictError(
                f"only an open invoice can take a payment. Use invoice show {invoice.number}",
                id=invoice_id,
                status=invoice.status,
            )
        amount = check_integer(amount_cents, field="amount_cents", minimum=1)
        day = check_iso_date(received_on, field="received_on")
        if day is None:
            raise ValidationError("a date is required: YYYY-MM-DD", field="received_on")
        event_day(day, field="received_on", today=self._store.today())
        if invoice.issued_on is not None and day < invoice.issued_on:
            # A statement for a day skips a bill that had not gone out yet, so
            # money dated before the invoice would be counted nowhere on it.
            raise ValidationError(
                f"money cannot arrive before the invoice went out on {invoice.issued_on}. "
                f"Use invoice show {invoice.number} to verify the issue date",
                field="received_on",
                issued_on=invoice.issued_on,
            )
        chosen_method = check_choice(method, field="method", allowed=METHODS)
        with self._store.mutate(
            "invoice.payment_received",
            ENTITY,
            invoice_id,
            {"amount_cents": amount, "separate": separate},
        ):
            # The settled figure is read inside the write, beside the insert:
            # read outside, two payments could each pass the same reading and
            # the invoice would end up holding more than it asked for.
            invoice = self.get(invoice_id)
            if invoice.status not in (*OPEN_STATUSES, "paid"):
                raise ConflictError(f"Use invoice show {invoice.number} to check the open amount")
            check_duplicate(
                self._store, invoice, "payment", day, amount, chosen_method, reference, separate
            )
            settled = self.settled_cents(invoice_id)
            total = self.adjusted_total(invoice_id)
            # A payment that pre-dates a reduction can leave a customer deposit.
            # Later payments cannot spend the same balance twice.
            remaining = self._payment_room(invoice_id, day)
            if invoice.status == "paid" and remaining == 0:
                raise ConflictError(
                    f"Only an open invoice can take a payment. Check invoice show {invoice.number}"
                )
            if amount > remaining:
                raise ConflictError(
                    f"that payment would take the invoice above what is still owed on {day}. "
                    f"Use invoice show {invoice.number} to check payments and dates",
                    id=invoice_id,
                    outstanding=remaining,
                    offered=amount,
                )
            status = status_for_balance(total, max(0, total - settled - amount))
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

    def _payment_room(self, invoice_id: str, day: str) -> int:
        """A later credit can release a real earlier receipt. A later receipt
        already booked must still fit alongside it, even if since returned.
        """
        return self._store.count(
            """WITH days(day) AS (SELECT ? UNION SELECT received_on FROM payment_events
              WHERE invoice_id=? AND received_on>?)
            SELECT max(0,min(
              (SELECT coalesce(sum(total_cents),0) FROM charges WHERE id=? AND issued_on<=days.day)
              -(SELECT coalesce(sum(amount_cents),0) FROM credit_events
                WHERE invoice_id=? AND issued_on<=days.day)
              -(SELECT coalesce(sum(amount_cents),0) FROM payment_events
                WHERE invoice_id=? AND received_on<=days.day)
              +(SELECT coalesce(sum(amount_cents),0) FROM refund_events
                WHERE invoice_id=? AND paid_on<=days.day))) FROM days""",
            (day, invoice_id, day, invoice_id, invoice_id, invoice_id, invoice_id),
        )

    def _check_return(self, invoice: Invoice, day: str, amount: int, for_void: bool) -> None:
        invoice_id = invoice.id
        cash = self.net_paid_cents(invoice_id)
        if for_void and amount != cash:
            raise ConflictError(
                f"Before a void return all remaining cash. Use invoice show {invoice.number} "
                "to check receipts or omit --for-void for a partial refund"
            )
        available = cash if for_void else self.refundable_cents(invoice_id)
        held = min(available, cash_floor(self._store, invoice_id, day))
        if amount > held:
            raise ConflictError(
                "that refund is more than the invoice still holds. "
                f"Use invoice show {invoice.number} to check what can be returned",
                id=invoice_id,
                refundable=held,
                offered=amount,
            )

    def record_refund(
        self,
        invoice_id: str,
        *,
        amount_cents: int,
        paid_on: str,
        method: str,
        reason: str,
        reference: str | None = None,
        separate: bool = False,
        for_void: bool = False,
    ) -> Invoice:
        """Hand money back to the customer, refusing more than is still held."""
        invoice = self.get(invoice_id)
        if invoice.status == "void":
            raise ConflictError(
                f"a void invoice holds no money. Use invoice show {invoice.number}", id=invoice_id
            )
        amount = check_integer(amount_cents, field="amount_cents", minimum=1)
        day = check_iso_date(paid_on, field="paid_on")
        if day is None:
            raise ValidationError("a date is required: YYYY-MM-DD", field="paid_on")
        event_day(day, field="paid_on", today=self._store.today())
        if invoice.issued_on is not None and day < invoice.issued_on:
            # A statement for a day skips a bill that had not gone out yet, so a
            # refund dated before it would leave an account with nothing on it.
            raise ValidationError(
                f"a refund cannot be dated before the invoice went out on {invoice.issued_on}. "
                f"Use invoice show {invoice.number}",
                field="paid_on",
                issued_on=invoice.issued_on,
            )
        first = self._store.query_one(
            "SELECT min(received_on) AS first FROM payment_events WHERE invoice_id = ?",
            (invoice_id,),
        )
        arrived = first.optional_text("first") if first is not None else None
        if arrived is not None and day < arrived:
            # Money cannot go back on a day before it came in: the cash page
            # would show it leaving before it landed, and a statement for a day
            # between the two would hold a refund it never received.
            raise ValidationError(
                f"a refund cannot be dated before the money arrived on {arrived}. "
                f"Use invoice show {invoice.number}",
                field="paid_on",
                received_on=arrived,
            )
        chosen_method = check_choice(method, field="method", allowed=METHODS)
        clean_reason = require_text(reason, field="reason", maximum=200)
        with self._store.mutate(
            "invoice.refunded",
            ENTITY,
            invoice_id,
            {
                "amount_cents": amount,
                "reason": clean_reason,
                "for_void": for_void,
                "separate": separate,
            },
        ):
            # Read beside the insert, so two refunds written from one reading
            # cannot hand back more than the invoice holds between them.
            check_duplicate(
                self._store, invoice, "refund", day, amount, chosen_method, reference, separate
            )
            self._check_return(invoice, day, amount, for_void)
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
            # Still inside the refund: a stop between the two would leave the
            # bill reading paid with the money already gone back.
            self._follow_balance(invoice_id)
        return self.get(invoice_id)

    def _follow_balance(
        self,
        invoice_id: str,
        *,
        action: str = "invoice.status_from_balance",
        detail: dict[str, object] | None = None,
    ) -> None:
        """Leave a sent bill in the status its balance says, if it is not there yet.

        The caller holds the transaction of the money move, so the move and the
        status it leads to are kept or lost together.
        """
        invoice = self.get(invoice_id)
        status = status_for_balance(
            self.adjusted_total(invoice_id), self.outstanding_cents(invoice_id)
        )
        if invoice.status == status or invoice.status not in (*OPEN_STATUSES, "paid"):
            return
        with self._store.mutate(action, ENTITY, invoice_id, detail or {"status": status}):
            self._store.execute(
                "UPDATE invoices SET status = ?, updated_at = ? WHERE id = ?",
                (status, format_instant(self._store.clock.now()), invoice_id),
            )

    def repair_statuses(self) -> None:
        """Put right the bills an interrupted refund or credit left half written.

        Up to 0.106.0 the status followed in a second write, so a stop between
        the two left a bill reading paid with money owed, or open with none.
        Only bills with a refund or a credit can hold that. A book without one
        is read once and not written to.
        """
        rows = self._store.query_all(
            fill(
                "SELECT i.id, i.status, i.total_cents + {change} AS total, {balance} AS owed"
                " FROM invoices i WHERE {live} AND"
                " (EXISTS (SELECT 1 FROM refunds r WHERE r.invoice_id = i.id)"
                " OR EXISTS (SELECT 1 FROM credit_notes c WHERE c.invoice_id = i.id))",
                change=ADJUSTMENT_SQL,
                balance=OUTSTANDING_CENTS_SQL,
                live=LIVE_INVOICE_SQL,
            )
        )
        stale = [
            row.text("id")
            for row in rows
            if row.text("status") != status_for_balance(row.integer("total"), row.integer("owed"))
        ]
        if stale:
            with self._store.transaction():
                for invoice_id in stale:
                    self._follow_balance(invoice_id)
