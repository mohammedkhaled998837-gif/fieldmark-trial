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
    event_day,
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
        with self._store.transaction():
            return self._bill_job(work_order_id, number, tax_rate_bp)

    def _bill_job(self, work_order_id: str, number: str, tax_rate_bp: int) -> Invoice:
        order = self._orders.get(work_order_id)
        self._orders.check_unbilled(order)
        if order.status != "completed":
            raise ConflictError(
                "only a completed job can be billed. "
                f"Use workorder show {order.code} to check its status and "
                f"workorder entries {order.code} for corrections",
                id=work_order_id,
                status=order.status,
            )
        tax = check_integer(tax_rate_bp, field="tax_rate_bp", minimum=0, maximum=10_000)
        lines, parts = self.job_lines(order, tax)
        if not lines:
            raise ConflictError(
                f"there is nothing to bill on that job. Use workorder entries {order.code}",
                id=work_order_id,
            )
        invoice = self._draft(number=number, customer_id=order.customer_id, lines=lines)
        self._store.execute(
            "UPDATE invoice_lines SET work_order_id=? WHERE invoice_id=?",
            (work_order_id, invoice.id),
        )
        for line, reservation in zip(
            (line for line in self.lines(invoice.id) if line.kind == "parts"), parts, strict=True
        ):
            self._store.execute(
                "UPDATE invoice_lines SET reservation_id=? WHERE id=?", (reservation, line.id)
            )
        cover = self._coverage_for(order)
        self._store.execute(
            "UPDATE invoices SET labour_tax_bp=?,labour_covered=?,parts_markup_bp=?,"
            "parts_covered=? WHERE id=?",
            (
                0 if self._customers.get(order.customer_id).tax_exempt else tax,
                int(cover is not None),
                self._markup_for(order),
                int(cover in {"parts_and_labour", "comprehensive"}),
                invoice.id,
            ),
        )
        WorkOrderLifecycle(self._store).mark_invoiced(work_order_id)
        return self.get(invoice.id)

    def job_lines(
        self, order: WorkOrder, tax: int = 0
    ) -> tuple[list[tuple[str, str, int, int, int, int]], list[str]]:
        """The same pre-tax selling figures for the desk and the bill."""
        work_order_id = order.id
        parts = []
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
            if reservation.status != "issued" or not reservation.quantity:
                continue
            part = self._inventory.get(reservation.part_id)
            description = f"{part.sku} {part.name}"
            parts.append(reservation.id)
            price = self._store.count(
                "SELECT coalesce(sale_cents,(SELECT cents FROM price_history WHERE"
                " subject=part_id AND kind='sale' AND starts_on<=desk_day(resolved_at)"
                " ORDER BY starts_on DESC LIMIT 1),?) FROM part_reservations WHERE id=?",
                (part.sell_price_cents, reservation.id),
            )
            unit = price + apply_basis_points(price, markup)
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
        return lines, parts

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
        from fieldmark.domain.terms import in_force

        # The day the call came in is the day where the machine stands, not the
        # UTC day it was written down on: a call at half past ten at night in
        # Athens is stored as the day before, and the markup it earned read as
        # one from before the contract started.
        reported = local_day(order.reported, self._sites.get(order.site_id).timezone)
        if in_force(
            self._store,
            contract.id,
            reported,
            contract.status,
            start=contract.starts_on,
            end=contract.ends_on,
        ):
            return contract.parts_markup_bp
        return 0

    def invoice_quote(self, quote_id: str, *, number: str, tax_rate_bp: int = 0) -> Invoice:
        """Bill an accepted quote at the prices it was quoted at."""
        with self._store.transaction():
            return self._bill_quote(quote_id, number, tax_rate_bp)

    def _bill_quote(self, quote_id: str, number: str, tax_rate_bp: int) -> Invoice:
        from fieldmark.domain.quotes import Quotes

        quotes = Quotes(self._store)
        quote = quotes.get(quote_id)
        if quote.status != "accepted":
            raise ConflictError(
                "only an accepted quote can be billed", id=quote_id, status=quote.status
            )
        order = self._orders.get(quote.work_order_id) if quote.work_order_id else None
        if order:
            self._orders.check_unbilled(order)
        already = self._store.query_one(
            fill(
                "SELECT number FROM invoices i WHERE i.quote_id = ? AND {not_void}",
                not_void=not_void_sql(),
            ),
            (quote_id,),
        )
        if already is not None:
            raise ConflictError(
                f"that quote is already on an invoice. Use invoice show {already.text('number')}",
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
        invoice = self._draft(
            number=number, customer_id=quote.customer_id, lines=lines, quote_id=quote_id
        )
        self._store.execute(
            "UPDATE invoice_lines SET work_order_id=? WHERE invoice_id=?",
            (quote.work_order_id, invoice.id),
        )
        if order and order.status == "completed":
            WorkOrderLifecycle(self._store).mark_invoiced(order.id)
        return invoice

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
        day = event_day(issued_on, field="issued_on", today=self._store.today())
        due = date.fromisoformat(day).toordinal() + customer.payment_terms_days
        due_on = date.fromordinal(due).isoformat()
        with self._store.mutate("invoice.issued", ENTITY, invoice_id, {"due_on": due_on}):
            # The state is read inside the write that moves it: read first, two
            # issues taken from one reading each passed and the bill went out
            # twice under two due dates.
            invoice = self.get(invoice_id)
            if invoice.status != "draft":
                raise ConflictError(
                    f"only a draft can be issued. Use invoice show {invoice.number}",
                    id=invoice_id,
                    status=invoice.status,
                )
            from fieldmark.domain.fee_end import excess_fees

            fees = excess_fees(self._store, invoice=invoice_id)
            if fees:
                raise ConflictError(" ".join(fee.action for fee in fees.values()))
            # Files predating the shared job link can contain both drafts.
            for linked in self._store.query_all(
                "SELECT DISTINCT work_order_id FROM invoice_lines WHERE invoice_id=? "
                "AND work_order_id IS NOT NULL",
                (invoice_id,),
            ):
                order = self._orders.get(linked.text("work_order_id"))
                self._orders.check_unbilled(order, excluding=invoice_id)
            self._check_reissue(invoice_id, day)
            self._check_completion(invoice, day)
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

    def _check_completion(self, invoice: Invoice, day: str) -> None:
        row = self._store.query_one(
            """SELECT w.code,desk_day(w.completed_at) AS finished FROM invoice_lines l
            JOIN work_orders w ON w.id=l.work_order_id WHERE l.invoice_id=?
            AND desk_day(w.completed_at)>? ORDER BY finished DESC LIMIT 1""",
            (invoice.id, day),
        )
        if row:
            finished = row.text("finished")
            raise ConflictError(
                f"Job {row.text('code')} was completed on {finished}. "
                f"Use invoice issue {invoice.number} --on {finished} or a later day"
            )

    def _check_reissue(self, invoice_id: str, day: str) -> None:
        """A replacement can only follow the withdrawal of the same work."""
        row = self._store.query_one(
            """
            SELECT max(desk_day(old.voided_at)) AS withdrawn FROM invoices old
            JOIN invoices new ON new.id=?
            WHERE old.status='void' AND old.issued_on IS NOT NULL AND
             (old.quote_id=new.quote_id OR EXISTS(
              SELECT 1 FROM invoice_lines a JOIN invoice_lines b
              ON a.work_order_id=b.work_order_id OR
              (a.contract_id=b.contract_id AND a.covers_from<b.covers_to AND
                  b.covers_from<a.covers_to)
              WHERE a.invoice_id=old.id AND b.invoice_id=new.id))""",
            (invoice_id,),
        )
        withdrawn = row.optional_text("withdrawn") if row else None
        if withdrawn and day < withdrawn:
            raise ConflictError(
                f"That work was voided on {withdrawn}. Use invoice issue "
                f"{self.get(invoice_id).number} --on {withdrawn}"
            )

    def _cash_blocker(self, invoice: Invoice) -> str:
        cash = self.net_paid_cents(invoice.id)
        return (
            f"money has already moved on this paid invoice. After returning all remaining cash "
            f"use invoice refund {invoice.number} --for-void "
            f"--amount {cash // 100}.{cash % 100:02} "
            "--method METHOD --on YYYY-MM-DD --reason TEXT with the actual method and day. "
            f"For a mistaken payment use invoice show {invoice.number} then "
            f"invoice reverse {invoice.number} ENTRY --reason TEXT"
        )

    def void(self, invoice_id: str, reason: str) -> Invoice:
        """Withdraw an invoice that should never have been sent."""
        self.get(invoice_id)
        clean = require_text(reason, field="reason", maximum=500)
        with self._store.mutate("invoice.voided", ENTITY, invoice_id, {"reason": clean}):
            # Every guard is read inside the write that voids the bill: read
            # first, a payment or a credit landing between the check and the
            # write left money standing on a bill the book says never existed.
            invoice = self.get(invoice_id)
            blockers = []
            if invoice.status == "void":
                blockers.append(f"already void. Use invoice show {invoice.number}")
            for note in self.credits(invoice_id):
                if note.stands:
                    blockers.append(
                        f"credit note stands. Use invoice reverse-credit {note.number} "
                        "--reason TEXT"
                    )
            if self.net_paid_cents(invoice_id):
                blockers.append(self._cash_blocker(invoice))
            if blockers:
                raise ConflictError(". ".join(blockers), id=invoice_id)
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
            for row in self._store.query_all(
                "SELECT DISTINCT work_order_id FROM invoice_lines WHERE invoice_id=? AND "
                "work_order_id IN (SELECT id FROM work_orders WHERE status='invoiced') "
                "AND NOT EXISTS (SELECT 1 FROM invoice_lines l JOIN invoices i "
                "ON i.id=l.invoice_id WHERE l.work_order_id=invoice_lines.work_order_id "
                "AND i.status!='void')",
                (invoice_id,),
            ):
                job = row.text("work_order_id")
                with self._store.mutate(
                    "work_order.unbilled", "work_order", job, {"invoice": invoice.number}
                ):
                    self._store.execute(
                        "UPDATE work_orders SET status='completed',updated_at=? WHERE id=? "
                        "AND status='invoiced'",
                        (format_instant(self._store.clock.now()), job),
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
        separate: bool = False,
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
            separate=separate,
        )
        status = status_for_balance(
            self.adjusted_total(invoice.id), self.outstanding_cents(invoice_id)
        )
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
            status = status_for_balance(
                self.adjusted_total(invoice.id), self.outstanding_cents(invoice.id)
            )
            if invoice.status != status and invoice.status in {"issued", "part_paid", "paid"}:
                with self._store.mutate(
                    "invoice.status_from_balance", ENTITY, invoice.id, {"status": status}
                ):
                    self._store.execute(
                        "UPDATE invoices SET status = ?, updated_at = ? WHERE id = ?",
                        (status, format_instant(self._store.clock.now()), invoice.id),
                    )
        return reversed_note
