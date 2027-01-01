"""The numbers a service manager asks for, kept next to the thing they measure."""

from __future__ import annotations

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import Invoice, InvoiceReads
from fieldmark.domain.reporting.money import margin, overdue_invoices, utilisation
from fieldmark.domain.reporting.sla import Reporter
from fieldmark.domain.reporting.window import day_text
from fieldmark.money import format_money


def _section(title: str, header: str, rows: list[str]) -> list[str]:
    """One markdown table: a heading, a header row, a rule, then the rows."""
    columns = max(1, header.count("|") - 1)
    rule = "|" + " --- |" * columns
    return ["", f"## {title}", "", header, rule, *rows]


def monthly_pack(store: Store, customer_id: str, *, month: str) -> str:
    """One page a service manager can send: promises, money, arrears, money back, time.

    ``month`` is ``YYYY-MM``. The pack reads the book as it stands, so it can be
    produced at any time and produced again later without changing anything.
    """
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.reporting.refunds import refunds
    from fieldmark.domain.reporting.window import Window
    from fieldmark.domain.run import month_bounds
    from fieldmark.domain.technicians import TechnicianRepository

    span = Window(*month_bounds(month))

    customer = CustomerRepository(store).get(customer_id)
    contracts = ContractRepository(store).list_for_customer(customer_id)
    technicians = [
        TechnicianRepository(store).get(r.text("technician_id"))
        for r in store.query_all(
            "SELECT DISTINCT l.technician_id FROM work_order_labour l JOIN work_orders w ON "
            "w.id=l.work_order_id JOIN technicians t ON t.id=l.technician_id WHERE "
            "w.customer_id=? AND desk_day(l.started_at) BETWEEN ? AND ? ORDER BY t.code",
            (customer_id, span.since, span.until),
        )
    ]
    lines = [f"# {customer.code} {customer.name} - {month}"]

    promises = []
    for contract in contracts:
        report = Reporter(store).sla(contract.id)
        promises.append(
            f"| {contract.code} | {report.jobs} | {report.answered} | {report.finished}"
            f" | {report.response_met}/{report.response_met + report.response_missed}"
            f" | {report.resolution_met}/{report.resolution_met + report.resolution_missed}"
            f" | {report.worst_resolution_minutes_late} |"
        )
    lines += _section(
        "Promises",
        "| Contract | Jobs | Answered | Finished | Response met | Resolution met"
        " | Worst late (min) |",
        promises or ["| none | 0 | 0 | 0 | 0/0 | 0/0 | 0 |"],
    )

    money = []
    for contract in contracts:
        measured = margin(store, contract.id, window=span)
        money.append(
            f"| {contract.code} | {format_money(measured.billed_cents)}"
            f" | {format_money(measured.parts_cost_cents)}"
            f" | {format_money(measured.labour_cost_cents)}"
            f" | {format_money(measured.margin_cents)}"
            f" | {measured.margin_share:.0%} |"
        )
    lines += _section(
        "Money",
        "| Contract | Billed | Parts cost | Labour cost | Margin | Margin share |",
        money or ["| none | USD 0.00 | USD 0.00 | USD 0.00 | USD 0.00 | 0% |"],
    )

    arrears = [
        f"| {item.number} | {item.due_on} | {item.days_late}"
        f" | {format_money(item.outstanding_cents)} |"
        for item in overdue_invoices(store, customer_id, as_of=span.end)
    ]
    lines += _section(
        "Overdue",
        "| Invoice | Due | Days late | Outstanding |",
        arrears or ["| none | - | 0 | USD 0.00 |"],
    )

    back = [
        f"| {row.paid_on} | {row.invoice_number} | {format_money(row.amount_cents)}"
        f" | {row.method} | {row.reason} |"
        for row in refunds(store, customer_id=customer_id, window=span).rows
    ]
    lines += _section(
        "Money back",
        "| Day | Invoice | Amount | Method | Reason |",
        back or ["| none | - | USD 0.00 | - | - |"],
    )

    time_rows = []
    for technician in technicians:
        worked = utilisation(
            store, technician.id, days=span.end.day, customer_id=customer_id, until=span.end
        )
        time_rows.append(
            f"| {worked.code} | {worked.days} | {worked.capacity_minutes}"
            f" | {worked.booked_minutes} | {worked.billable_share:.0%} | {worked.jobs} |"
        )
    lines += _section(
        "Time",
        "| Technician | Days | Capacity (min) | Booked (min) | Billable share | Jobs |",
        time_rows or ["| none | 0 | 0 | 0 | 0% | 0 |"],
    )
    return "\n".join(lines) + "\n"


def statement(store: Store, customer_id: str, *, as_of: str | None = None) -> str:
    """A customer's account: what was billed, what was paid, and the balance.

    Every invoice that went out and every payment against it appears in date
    order with a running balance, so the customer can check the figure rather
    than take it on trust. ``as_of`` stops the account at that day, which is what
    a statement sent at the end of a month has to do: what happened afterwards
    belongs on the next one.
    """
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.validation import check_iso_date

    check_iso_date(as_of, field="until")
    customer = CustomerRepository(store).get(customer_id)
    billing = BillingService(store)
    entries: list[tuple[str, str, int]] = []
    for invoice in billing.list_for_customer(customer_id):
        if invoice.issued_on is None or (as_of is None and invoice.status == "void"):
            continue
        entries.append((invoice.issued_on, f"invoice {invoice.number}", invoice.total_cents))
        if invoice.voided_at:
            entries.append(
                (
                    day_text(store, invoice.voided_at),
                    f"void {invoice.number}",
                    -billing.adjusted_total(invoice.id),
                )
            )
        for change in store.query_all(
            "SELECT issued_on,kind,amount_cents+tax_cents AS gross FROM corrections WHERE "
            "invoice_id=? ORDER BY id",
            (invoice.id,),
        ):
            entries.append(
                (
                    change.text("issued_on"),
                    f"correction {change.text('kind')} on {invoice.number}",
                    change.integer("gross"),
                )
            )
        entries.extend(_cash_entries(billing, invoice))
        for note in billing.credits(invoice.id):
            if as_of is None and not note.stands:
                continue
            if note.reversed_at:
                entries.append(
                    (
                        day_text(store, note.reversed_at),
                        f"reversal {note.number} on {invoice.number}",
                        note.amount_cents,
                    )
                )
            entries.append(
                (note.issued_on, f"credit {note.number} on {invoice.number}", -note.amount_cents)
            )
    if as_of is not None:
        entries = [entry for entry in entries if entry[0] <= as_of]
    return _statement_page(f"{customer.code} {customer.name}", entries)


def _statement_page(account: str, entries: list[tuple[str, str, int]]) -> str:
    entries.sort(key=lambda entry: (entry[0], entry[1]))
    lines = [
        f"# {account} - statement of account",
        "",
        "| Date | Document | Amount | Balance |",
        "| --- | --- | --- | --- |",
    ]
    balance = 0
    for when, document, amount in entries:
        balance += amount
        lines.append(f"| {when} | {document} | {format_money(amount)} | {format_money(balance)} |")
    if not entries:
        lines.append("| - | nothing billed yet | USD 0.00 | USD 0.00 |")
    lines += ["", f"Balance due: {format_money(balance)}"]
    return "\n".join(lines) + "\n"


def _cash_entries(billing: InvoiceReads, invoice: Invoice) -> list[tuple[str, str, int]]:
    entries = []
    for payment in billing.payments(invoice.id):
        entries.append(
            (
                payment.received_on,
                ("payment reversal for " if payment.amount_cents < 0 else "payment for ")
                + invoice.number,
                -payment.amount_cents,
            )
        )
    for refund in billing.refunds(invoice.id):
        # Money handed back is money the account no longer holds, so it
        # reads as a charge again: the payment it undid and this have to
        # come to what the customer actually paid.
        entries.append(
            (
                refund.received_on,
                ("refund reversal on " if refund.amount_cents < 0 else "refund on ")
                + invoice.number,
                refund.amount_cents,
            )
        )
    return entries
