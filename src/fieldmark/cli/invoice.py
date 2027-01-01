"""Commands for invoices and the money that follows them."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.desk_text import change_text, warn_cover, warn_quote
from fieldmark.cli.options import customer_option
from fieldmark.cli.output import emit_record, emit_table, render_table
from fieldmark.cli.resolve import contract as resolve_contract
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import invoice as resolve_invoice
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.domain.billing import BillingService
from fieldmark.domain.billing_reads import Payment
from fieldmark.domain.quotes import Quotes
from fieldmark.money import format_money, parse_basis_points

HEADERS = ("NUMBER", "STATUS", "SUBTOTAL", "TAX", "TOTAL", "DUE", "ID")


@click.group(name="invoice")
def group() -> None:
    """Raise invoices and record what is paid."""


@group.command("workorder")
@click.argument("reference")
@click.option("--number", required=True, help="Invoice number, unique in the database.")
@click.option("--tax-rate", default="0", show_default=True, help="Tax percentage.")
@click.pass_obj
def from_work_order(context: CliContext, reference: str, number: str, tax_rate: str) -> int:
    """Bill a completed job from its hours and the parts issued to it."""
    store = context.store(write=True)
    job = resolve_workorder(store, reference)
    warn_cover(store, job.code)
    invoice = BillingService(store).invoice_work_order(
        job.id, number=number, tax_rate_bp=parse_basis_points(tax_rate, field="tax_rate")
    )
    sentence = f"drafted {invoice.number} for {format_money(invoice.total_cents)}"
    emit_record(context, data=asdict(invoice), sentence=sentence)
    warn_quote(store, job.id, invoice.number, tax_rate)
    return 0


@group.command("contract")
@customer_option()
@click.argument("reference")
@click.option("--number", required=True, help="Invoice number, unique in the database.")
@click.option("--from", "first", required=True, help="First day of the range, YYYY-MM-DD.")
@click.option("--to", "last", required=True, help="Last day of the range, YYYY-MM-DD.")
@click.pass_obj
def from_contract(
    context: CliContext,
    customer_reference: str,
    reference: str,
    number: str,
    first: str,
    last: str,
) -> int:
    """Bill the fee of every contract period inside a range."""
    store = context.store(write=True)
    account = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, account.id, reference)
    invoice = BillingService(store).invoice_contract_period(
        contract.id, number=number, first=first, last=last
    )
    sentence = f"drafted {invoice.number} for {format_money(invoice.total_cents)}"
    emit_record(context, data=asdict(invoice), sentence=sentence)
    return 0


@group.command("issue")
@click.argument("reference")
@click.option("--on", "issued_on", default=None, help="Issue date, YYYY-MM-DD.")
@click.pass_obj
def issue(context: CliContext, reference: str, issued_on: str | None) -> int:
    """Send an invoice and give the customer their agreed time to pay."""
    store = context.store(write=True)
    invoice = resolve_invoice(store, reference)
    updated = BillingService(store).issue(invoice.id, issued_on=issued_on)
    sentence = f"{updated.number} is issued, due {updated.due_on}"
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0


@group.command("show")
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, reference: str) -> int:
    """Show one invoice with its lines and payments."""
    store = context.store()
    invoice = resolve_invoice(store, reference)
    billing = BillingService(store)
    lines = billing.lines(invoice.id)
    payments = billing.payments(invoice.id)
    refunds = billing.refunds(invoice.id)
    notes = billing.credits(invoice.id)
    from fieldmark.domain.corrections import history

    changes = history(store, invoice_id=invoice.id)
    if context.json_output:
        payload = dict(asdict(invoice))
        payload["lines"] = [asdict(line) for line in lines]
        payload["payments"] = [asdict(payment) for payment in payments]
        payload["refunds"] = [asdict(refund) for refund in refunds]
        payload["credits"] = [asdict(note) for note in notes]
        payload["credited_cents"] = billing.credited_cents(invoice.id)
        payload["outstanding_cents"] = billing.outstanding_cents(invoice.id)
        payload["adjusted_total_cents"] = billing.adjusted_total(invoice.id)
        payload["held_cents"] = billing.excess(invoice.id)
        payload["corrections"] = changes
        payload["refundable_cents"] = billing.refundable_cents(invoice.id)
        emit_record(context, data=payload, sentence="")
        return 0
    click.echo(
        f"Invoice {invoice.number}  {invoice.status}  Issued {invoice.issued_on or '-'}  Due "
        f"{invoice.due_on or '-'}"
    )
    click.echo(
        f"Subtotal {format_money(invoice.subtotal_cents)}  Tax "
        f"{format_money(invoice.tax_cents)}  Total {format_money(invoice.total_cents)}"
    )
    if invoice.notes:
        click.echo(invoice.notes)
    for change in changes:
        click.echo(change_text(store, change))
    _adjustments(changes, billing, invoice.id)
    click.echo("")
    click.echo(
        render_table(
            ("KIND", "DESCRIPTION", "QTY", "UNIT", "AMOUNT", "TAX %"),
            [
                (
                    line.kind,
                    line.description,
                    str(line.quantity),
                    format_money(line.unit_price_cents),
                    format_money(line.amount_cents),
                    f"{line.tax_rate_bp / 100:.2f}",
                )
                for line in lines
            ],
            empty="no lines",
        )
    )
    click.echo("")
    _show_cash(payments, "RECEIVED")
    if refunds:
        click.echo("")
        _show_cash(refunds, "PAID BACK")
    if notes:
        click.echo("")
        click.echo(
            render_table(
                ("CREDIT NOTE", "ISSUED", "AMOUNT", "TAX", "REASON"),
                [
                    (
                        note.number,
                        note.issued_on,
                        format_money(note.amount_cents),
                        format_money(note.tax_cents),
                        note.reason,
                    )
                    for note in notes
                ],
                empty="nothing credited",
            )
        )
    click.echo("")
    click.echo(f"credited: {format_money(billing.credited_cents(invoice.id))}")
    click.echo(f"outstanding: {format_money(billing.outstanding_cents(invoice.id))}")
    click.echo(f"still held: {format_money(billing.refundable_cents(invoice.id))}")
    return 0


@group.command("list")
@customer_option()
@click.option(
    "--open", "open_only", is_flag=True, default=False, help="Only invoices that are still owed."
)
@click.pass_obj
def list_invoices(context: CliContext, customer_reference: str, open_only: bool) -> int:
    """List an account's invoices."""
    store = context.store()
    account = resolve_customer(store, customer_reference)
    invoices = BillingService(store).list_for_customer(account.id)
    if open_only:
        invoices = [item for item in invoices if item.status in {"issued", "part_paid"}]
    emit_table(
        context,
        invoices,
        HEADERS,
        lambda item: (
            item.number,
            item.status,
            format_money(item.subtotal_cents),
            format_money(item.tax_cents),
            format_money(item.total_cents),
            item.due_on or "-",
            item.id,
        ),
        f"{account.code} has no invoices yet",
    )
    return 0


@group.command("outstanding")
@click.argument("reference")
@click.pass_obj
def outstanding(context: CliContext, reference: str) -> int:
    """What is still owed on one invoice."""
    store = context.store()
    invoice = resolve_invoice(store, reference)
    billing = BillingService(store)
    amount = billing.outstanding_cents(invoice.id)
    held = billing.excess(invoice.id)
    emit_record(
        context,
        data={"invoice": invoice.number, "outstanding_cents": amount, "held_cents": held},
        sentence=f"{invoice.number} has {format_money(amount)} outstanding"
        + (f", {format_money(held)} held" if held else ""),
    )
    return 0


@group.command("from-quote")
@click.argument("number")
@click.option("--number", "invoice_number", required=True, help="Invoice number to give the draft.")
@click.option("--tax-rate", default="0", show_default=True, help="Tax rate in percent.")
@click.pass_obj
def from_quote(context: CliContext, number: str, invoice_number: str, tax_rate: str) -> int:
    """Bill an accepted quote at the prices it was quoted at."""
    store = context.store(write=True)
    found = Quotes(store).find(number)
    if found is None:
        raise click.UsageError(f"no quote with number {number}")
    invoice = BillingService(store).invoice_quote(
        found.id, number=invoice_number, tax_rate_bp=parse_basis_points(tax_rate, field="tax-rate")
    )
    sentence = f"drafted {invoice.number} for {format_money(invoice.total_cents)} from {number}"
    emit_record(context, data=asdict(invoice), sentence=sentence)
    return 0


def _adjustments(
    changes: list[dict[str, object]], billing: BillingService, invoice_id: str
) -> None:
    if changes or billing.excess(invoice_id):
        click.echo(
            f"Adjusted {format_money(billing.adjusted_total(invoice_id))}, held for customer "
            f"{format_money(billing.excess(invoice_id))}"
        )


def _show_cash(entries: list[Payment], heading: str) -> None:
    click.echo(
        render_table(
            ("ENTRY", heading, "METHOD", "AMOUNT", "REFERENCE", "REASON"),
            [
                (
                    item.id,
                    item.received_on,
                    item.method,
                    format_money(item.amount_cents),
                    item.reference or "-",
                    f"Reversal: {item.reason}" if item.amount_cents < 0 else item.reason or "-",
                )
                for item in entries
            ],
            empty="nothing paid yet",
        )
    )
