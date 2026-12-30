"""Invoices: what a customer owes, why, and what has been paid.

An invoice is built from records that already exist, never typed in: the hours
on a completed job, the parts actually issued to it, the fee of a contract
period. That way the paper and the work cannot drift apart, and a job that has
been billed cannot be billed again.
"""

from __future__ import annotations

from datetime import date

from fieldmark.clock import format_instant, local_day
from fieldmark.db.store import Store
from fieldmark.domain.billing_contract import ContractBilling
from fieldmark.domain.billing_payments import PaymentsMixin
from fieldmark.domain.billing_reads import (
    Invoice,
    InvoiceReads,
    not_void_sql,
    status_for_balance,
)
from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.credits import CreditNote, CreditNotes
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.sql import fill
from fieldmark.domain.validation import (
    check_integer,
    check_iso_date,
    normalise_code,
    require_text,
)
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError
from fieldmark.ids import INVOICE
from fieldmark.money import apply_basis_points

ENTITY = "invoice"


class BillingService(ContractBilling, PaymentsMixin, InvoiceReads):
    """Builds invoices from work and contracts, and records what is paid."""

    def __init__(self, store: Store) -> None:
        super().__init__(store)
        self._customers = CustomerRepository(store)
        self._orders = WorkOrderRepository(store)
        self._labour = WorkOrderLabour(store)
        self._inventory = InventoryRepository(store)
        self._contracts = ContractRepository(store)
        self._sites = SiteRepository(store)

    def invoice_work_order(
        self, work_order_id: str, *, number: str, tax_rate_bp: int = 0
    ) -> Invoice:
        """Bill a completed job: its billable hours, and the parts issued to it."""
        order = self._orders.get(work_order_id)
        if order.status != "completed":
            raise ConflictError(
                "only a completed job can be billed", id=work_order_id, status=order.status
            )
        tax = check_integer(tax_rate_bp, field="tax_rate_bp", minimum=0, maximum=10_000)
        coverage = self._coverage_for(order)
        parts_covered = coverage in {"parts_and_labour", "comprehensive"}
        markup = 0 if parts_covered else self._markup_for(order)
        hours_value = self._labour.value_cents(work_order_id)
        lines: list[tuple[str, str, int, int, int, int]] = []
        if hours_value > 0:
            minutes = sum(
                entry.minutes for entry in self._labour.entries(work_order_id) if entry.billable
            )
            description = f"Attended {order.code} ({minutes} min)"
            if coverage is not None:
                description += " (covered)"
                hours_value = 0
            lines.append(
                (
                    "labour",
                    description,
                    1,
                    hours_value,
                    hours_value,
                    0 if coverage is not None else tax,
                )
            )
        for reservation in self._inventory.reservations_for(work_order_id):
            if reservation.status != "issued":
                continue
            part = self._inventory.get(reservation.part_id)
            description = f"{part.sku} {part.name}"
            unit = part.sell_price_cents + apply_basis_points(part.sell_price_cents, markup)
            if parts_covered:
                description += " (covered)"
                unit = 0
            amount = unit * reservation.quantity
            lines.append(
                (
                    "parts",
                    description,
                    reservation.quantity,
                    unit,
                    amount,
                    0 if parts_covered else tax,
                )
            )
        if not lines:
            raise ConflictError(
                "there is nothing to bill on that job", id=work_order_id, status=order.status
            )
        invoice = self._draft(number=number, customer_id=order.customer_id, lines=lines)
        with self._store.write(ENTITY):
            self._store.execute(
                "UPDATE invoice_lines SET work_order_id = ? WHERE invoice_id = ?",
                (work_order_id, invoice.id),
            )
        WorkOrderLifecycle(self._store).mark_invoiced(work_order_id)
        return self.get(invoice.id)

    def _coverage_for(self, order: WorkOrder) -> str | None:
        if order.contract_id is None or order.asset_id is None:
            return None
        reported = local_day(order.reported, self._sites.get(order.site_id).timezone)
        return ContractCoverage(self._store).coverage_on(
            order.contract_id, order.asset_id, reported
        )

    def _markup_for(self, order: WorkOrder) -> int:
        """The parts markup the job's contract allows, when it was still running.

        The markup belongs to an agreement, and an agreement that had already
        ended when the call came in is not one the customer is holding: billing
        its markup charges a price nobody signed for that day. A cancelled
        contract prices nothing either. Everything else bills as it always did.
        """
        if order.contract_id is None:
            return 0
        contract = self._contracts.get(order.contract_id)
        if contract.status == "cancelled":
            return 0
        # The day the call came in is the day where the machine stands, not the
        # UTC day it was written down on: a call at half past ten at night in
        # Cairo is stored as the day before, and the markup it earned read as
        # one from before the contract started.
        reported = local_day(order.reported, self._sites.get(order.site_id).timezone)
        if contract.start_date <= reported <= contract.end_date:
            return contract.parts_markup_bp
        return 0

    def invoice_quote(self, quote_id: str, *, number: str, tax_rate_bp: int = 0) -> Invoice:
        """Bill an accepted quote at the prices it was quoted at."""
        from fieldmark.domain.quotes import Quotes

        quotes = Quotes(self._store)
        quote = quotes.get(quote_id)
        if quote.status != "accepted":
            raise ConflictError(
                "only an accepted quote can be billed", id=quote_id, status=quote.status
            )
        already = self._store.query_one(
            fill(
                "SELECT number FROM invoices i WHERE i.quote_id = ? AND {not_void}",
                not_void=not_void_sql(),
            ),
            (quote_id,),
        )
        if already is not None:
            raise ConflictError(
                "that quote is already on an invoice",
                id=quote_id,
                number=already.text("number"),
            )
        rate = check_integer(tax_rate_bp, field="tax_rate_bp", minimum=0, maximum=10000)
        lines = [
            (
                line.kind,
                line.description,
                line.quantity,
                line.unit_price_cents,
                line.amount_cents,
                rate,
            )
            for line in quotes.lines(quote_id)
        ]
        if not lines:
            raise ConflictError("a quote with no lines has nothing to bill", id=quote_id)
        return self._draft(
            number=number, customer_id=quote.customer_id, lines=lines, quote_id=quote_id
        )

    def _draft(
        self,
        *,
        number: str,
        customer_id: str,
        lines: list[tuple[str, str, int, int, int, int]],
        contract_id: str | None = None,
        quote_id: str | None = None,
    ) -> Invoice:
        """Write a draft invoice with its lines and its totals."""
        customer = self._customers.get(customer_id)
        if customer.tax_exempt:
            # An exemption certificate covers every bill the account gets, so
            # the rate the contract or the caller asked for does not reach the
            # page. Charging it would put money on a bill the customer does not
            # owe and file tax the trade would have to hand back.
            lines = [
                (kind, text, count, unit, amount, 0) for kind, text, count, unit, amount, _ in lines
            ]
        clean_number = normalise_code(number)
        now = format_instant(self._store.clock.now())
        subtotal = sum(line[4] for line in lines)
        tax_total = sum(apply_basis_points(line[4], line[5]) for line in lines)
        with self._store.write(ENTITY):
            if self.find_by_number(clean_number) is not None:
                raise ConflictError(
                    f"invoice {clean_number} already exists", field="number", value=clean_number
                )
            invoice_id = self._store.ids.new(INVOICE)
            self._store.execute(
                "INSERT INTO invoices (id, number, customer_id, status, subtotal_cents,"
                " tax_cents, total_cents, quote_id, created_at, updated_at)"
                " VALUES (?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?)",
                (
                    invoice_id,
                    clean_number,
                    customer_id,
                    subtotal,
                    tax_total,
                    subtotal + tax_total,
                    quote_id,
                    now,
                    now,
                ),
            )
            for position, (kind, description, quantity, unit_price, amount, rate) in enumerate(
                lines
            ):
                self._store.execute(
                    "INSERT INTO invoice_lines (id, invoice_id, kind, description, quantity,"
                    " unit_price_cents, amount_cents, tax_rate_bp, contract_id, position)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        self._store.ids.new(INVOICE),
                        invoice_id,
                        kind,
                        description,
                        quantity,
                        unit_price,
                        amount,
                        rate,
                        contract_id,
                        position,
                    ),
                )
            self._store.audit(
                "invoice.drafted",
                ENTITY,
                invoice_id,
                {"number": clean_number, "total_cents": subtotal + tax_total},
            )
        return self.get(invoice_id)

    def issue(self, invoice_id: str, *, issued_on: str | None = None) -> Invoice:
        """Send the invoice, giving the customer their agreed time to pay."""
        invoice = self.get(invoice_id)
        customer = self._customers.get(invoice.customer_id)
        day = (
            check_iso_date(issued_on, field="issued_on")
            or local_day(self._store.clock.now(), self._store.zone).isoformat()
        )
        due = date.fromisoformat(day).toordinal() + customer.payment_terms_days
        due_on = date.fromordinal(due).isoformat()
        with self._store.mutate("invoice.issued", ENTITY, invoice_id, {"due_on": due_on}):
            # The state is read inside the write that moves it: read first, two
            # issues taken from one reading each passed and the bill went out
            # twice under two due dates.
            invoice = self.get(invoice_id)
            if invoice.status != "draft":
                raise ConflictError(
                    "only a draft can be issued", id=invoice_id, status=invoice.status
                )
            if not self.lines(invoice_id):
                # An invoice with nothing on it asks for nothing and still starts
                # the clock: it lands in the customer's inbox, ages into the
                # arrears page at zero, and the money it should have carried is
                # never billed.
                raise ConflictError("an invoice with no lines cannot be issued", id=invoice_id)
            self._store.execute(
                "UPDATE invoices SET status = 'issued', issued_on = ?, due_on = ?, updated_at = ?"
                " WHERE id = ?",
                (day, due_on, format_instant(self._store.clock.now()), invoice_id),
            )
        return self.get(invoice_id)

    def void(self, invoice_id: str, reason: str) -> Invoice:
        """Withdraw an invoice that should never have been sent."""
        self.get(invoice_id)
        clean = require_text(reason, field="reason", maximum=500)
        with self._store.mutate("invoice.voided", ENTITY, invoice_id, {"reason": clean}):
            # Every guard is read inside the write that voids the bill: read
            # first, a payment or a credit landing between the check and the
            # write left money standing on a bill the book says never existed.
            invoice = self.get(invoice_id)
            if invoice.status == "paid":
                raise ConflictError("a paid invoice cannot be voided", id=invoice_id)
            if invoice.status == "void":
                raise ConflictError("that invoice is already void", id=invoice_id)
            if self.credits(invoice_id):
                # A credit note is counted in the tax filing whichever invoice it
                # corrects, and a void invoice is counted in neither half. Voiding
                # over a standing credit would leave tax handed back on a bill
                # that the book says never existed.
                raise ConflictError(
                    "a credit note stands on that invoice: reverse it before voiding",
                    id=invoice_id,
                )
            settled = self.settled_cents(invoice_id)
            if settled > 0:
                # Voiding would erase the charge and leave the money it already
                # took standing nowhere: the statement skips a void invoice, so
                # the customer's payment would vanish from their balance.
                raise ConflictError(
                    "money has already moved on that invoice: credit it first, then void",
                    id=invoice_id,
                    settled=settled,
                )
            self._store.execute(
                "UPDATE invoices SET status = 'void', notes = ?, voided_at = ?,"
                " updated_at = ? WHERE id = ?",
                (
                    clean,
                    format_instant(self._store.clock.now()),
                    format_instant(self._store.clock.now()),
                    invoice_id,
                ),
            )
        return self.get(invoice_id)

    def credit(
        self,
        invoice_id: str,
        *,
        number: str,
        amount_cents: int,
        reason: str,
        issued_on: str | None = None,
    ) -> CreditNote:
        """Take money off an invoice, without pretending it was never billed.

        The state of the bill and the balance the credit is measured against are
        both read by the writer, in the transaction that writes the note, so a
        second credit cannot be written from the same reading of the balance.
        """
        invoice = self.get(invoice_id)
        note = CreditNotes(self._store).add(
            invoice_id=invoice_id,
            number=number,
            amount_cents=amount_cents,
            reason=reason,
            issued_on=issued_on,
        )
        status = status_for_balance(invoice.total_cents, self.outstanding_cents(invoice_id))
        if invoice.status != status:
            with self._store.mutate(
                "invoice.settled_by_credit", ENTITY, invoice_id, {"credit": note.number}
            ):
                self._store.execute(
                    "UPDATE invoices SET status = ?, updated_at = ? WHERE id = ?",
                    (status, format_instant(self._store.clock.now()), invoice_id),
                )
        return note

    def reverse_credit(self, credit_id: str, *, reason: str) -> CreditNote:
        """Take back a credit note that was entered in error.

        The invoice it was written against goes back to the state its balance
        says it is in, so a note that had settled the invoice does not leave it
        marked paid with nothing behind the figure.
        """
        notes = CreditNotes(self._store)
        note = notes.get(credit_id)
        with self._store.transaction():
            # The reversal and the state the invoice is left in are one move: a
            # note taken back with the bill still reading paid leaves the books
            # saying money was settled that no longer was.
            invoice = self.get(note.invoice_id)
            reversed_note = notes.reverse(credit_id, reason=reason)
            status = status_for_balance(invoice.total_cents, self.outstanding_cents(invoice.id))
            if invoice.status != status and invoice.status in {"issued", "part_paid", "paid"}:
                with self._store.mutate(
                    "invoice.status_from_balance", ENTITY, invoice.id, {"status": status}
                ):
                    self._store.execute(
                        "UPDATE invoices SET status = ?, updated_at = ? WHERE id = ?",
                        (status, format_instant(self._store.clock.now()), invoice.id),
                    )
        return reversed_note
