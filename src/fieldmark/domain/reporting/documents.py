"""The numbers a service manager asks for, kept next to the thing they measure."""

from __future__ import annotations

from fieldmark.db.store import Store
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
    from fieldmark.domain.technicians import TechnicianRepository

    customer = CustomerRepository(store).get(customer_id)
    contracts = ContractRepository(store).list_for_customer(customer_id)
    technicians = TechnicianRepository(store).list_active()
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
        measured = margin(store, contract.id)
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
        for item in overdue_invoices(store, customer_id)
    ]
    lines += _section(
        "Overdue",
        "| Invoice | Due | Days late | Outstanding |",
        arrears or ["| none | - | 0 | USD 0.00 |"],
    )

    back = [
        f"| {row.paid_on} | {row.invoice_number} | {format_money(row.amount_cents)}"
        f" | {row.method} | {row.reason} |"
        for row in refunds(store, customer_id=customer_id).rows
    ]
    lines += _section(
        "Money back",
        "| Day | Invoice | Amount | Method | Reason |",
        back or ["| none | - | USD 0.00 | - | - |"],
    )

    time_rows = []
    for technician in technicians:
        worked = utilisation(store, technician.id, days=30)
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

    customer = CustomerRepository(store).get(customer_id)
    billing = BillingService(store)
    entries: list[tuple[str, str, int]] = []
    for invoice in billing.list_for_customer(customer_id):
        if as_of is not None:
            if not invoice.stood_on(as_of, zone=store.zone):
                continue
        elif invoice.status not in {"issued", "part_paid", "paid"}:
            continue
        issued = invoice.issued_on or day_text(store, invoice.created_at)
        entries.append((issued, f"invoice {invoice.number}", invoice.total_cents))
        for payment in billing.payments(invoice.id):
            entries.append(
                (payment.received_on, f"payment for {invoice.number}", -payment.amount_cents)
            )
        for refund in billing.refunds(invoice.id):
            # Money handed back is money the account no longer holds, so it
            # reads as a charge again: the payment it undid and this have to
            # come to what the customer actually paid.
            entries.append((refund.received_on, f"refund on {invoice.number}", refund.amount_cents))
        for note in billing.credits(invoice.id):
            if not (note.stood_on(as_of, zone=store.zone) if as_of is not None else note.stands):
                continue
            entries.append(
                (note.issued_on, f"credit {note.number} on {invoice.number}", -note.amount_cents)
            )
    if as_of is not None:
        entries = [entry for entry in entries if entry[0] <= as_of]
    entries.sort(key=lambda entry: (entry[0], entry[1]))
    lines = [
        f"# {customer.code} {customer.name} - statement of account",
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
