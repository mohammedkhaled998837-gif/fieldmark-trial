"""Commands that record money against an invoice: payments, voids and credits."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.invoice import group
from fieldmark.cli.output import emit_record
from fieldmark.cli.resolve import invoice as resolve_invoice
from fieldmark.domain.billing import BillingService
from fieldmark.domain.billing_reads import METHODS
from fieldmark.money import format_money, parse_cents


@group.command("pay")
@click.argument("reference")
@click.option("--amount", required=True, help="Amount received, for example 250.00.")
@click.option("--on", "received_on", required=True, help="Date received, YYYY-MM-DD.")
@click.option("--method", required=True, type=click.Choice(METHODS))
@click.option(
    "--separate", is_flag=True, help="Confirm a separate payment despite matching details."
)
@click.option("--reference", "payment_reference", default=None, help="Bank or card reference.")
@click.pass_obj
def pay(
    context: CliContext,
    reference: str,
    amount: str,
    received_on: str,
    method: str,
    payment_reference: str | None,
    separate: bool,
) -> int:
    """Record money received against an invoice."""
    store = context.store(write=True)
    invoice = resolve_invoice(store, reference)
    updated = BillingService(store).record_payment(
        invoice.id,
        amount_cents=parse_cents(amount, field="amount"),
        received_on=received_on,
        method=method,
        reference=payment_reference,
        separate=separate,
    )
    emit_record(context, data=asdict(updated), sentence=f"{updated.number} is now {updated.status}")
    return 0


@group.command("refund")
@click.argument("reference")
@click.option("--amount", required=True, help="Amount handed back, for example 250.00.")
@click.option("--on", "paid_on", required=True, help="Date the money went back, YYYY-MM-DD.")
@click.option("--method", required=True, type=click.Choice(METHODS))
@click.option("--reason", required=True, help="Why the money is going back.")
@click.option(
    "--for-void", is_flag=True, help="Record the full remaining cash return before a void."
)
@click.option(
    "--separate", is_flag=True, help="Confirm a separate refund despite matching details."
)
@click.option("--reference", "refund_reference", default=None, help="Bank or card reference.")
@click.pass_obj
def refund(
    context: CliContext,
    reference: str,
    amount: str,
    paid_on: str,
    method: str,
    reason: str,
    refund_reference: str | None,
    separate: bool,
    for_void: bool,
) -> int:
    """Hand money back to a customer who has paid it."""
    store = context.store(write=True)
    invoice = resolve_invoice(store, reference)
    billing = BillingService(store)
    updated = billing.record_refund(
        invoice.id,
        amount_cents=parse_cents(amount, field="amount"),
        paid_on=paid_on,
        method=method,
        reason=reason,
        reference=refund_reference,
        separate=separate,
        for_void=for_void,
    )
    refunded = parse_cents(amount, field="amount")
    still_held = billing.refundable_cents(invoice.id)
    sentence = (
        f"refunded {format_money(refunded)} on {updated.number};"
        f" {format_money(still_held)} still held"
    )
    emit_record(
        context,
        data={**asdict(updated), "refunded_cents": refunded, "still_held_cents": still_held},
        sentence=sentence,
    )
    return 0


@group.command("void")
@click.argument("reference")
@click.option("--reason", required=True, help="Why the invoice is withdrawn.")
@click.pass_obj
def void(context: CliContext, reference: str, reason: str) -> int:
    """Withdraw an invoice that should not have been sent."""
    store = context.store(write=True)
    invoice = resolve_invoice(store, reference)
    updated = BillingService(store).void(invoice.id, reason)
    emit_record(context, data=asdict(updated), sentence=f"{updated.number} is void")
    return 0


@group.command("credit")
@click.argument("number")
@click.option("--credit-number", required=True, help="Number for the credit note, unique.")
@click.option("--amount", required=True, help="How much to take off, for example 120.00.")
@click.option("--reason", required=True, help="Why the customer is being credited.")
@click.option("--issued", default=None, help="Date the credit is given, YYYY-MM-DD.")
@click.option("--separate", is_flag=True, help="Confirm a distinct matching credit.")
@click.pass_obj
def credit(
    context: CliContext,
    number: str,
    credit_number: str,
    amount: str,
    reason: str,
    issued: str | None,
    separate: bool,
) -> int:
    """Take money off an invoice that already went out."""
    store = context.store(write=True)
    billing = BillingService(store)
    invoice = billing.find_by_number(number)
    if invoice is None:
        raise click.UsageError(f"no invoice with number {number}")
    note = billing.credit(
        invoice.id,
        number=credit_number,
        amount_cents=parse_cents(amount, field="amount"),
        reason=reason,
        issued_on=issued,
        separate=separate,
    )
    sentence = (
        f"credited {format_money(note.amount_cents)} on {invoice.number}"
        f" as {note.number}; {format_money(billing.outstanding_cents(invoice.id))} still owed"
    )
    held = billing.excess(invoice.id)
    if held:
        sentence += f". Held for customer {format_money(held)}"
    emit_record(context, data=asdict(note), sentence=sentence)
    return 0


@group.command("reverse-credit")
@click.argument("credit_number")
@click.option("--reason", required=True, help="Why the credit note was wrong.")
@click.pass_obj
def reverse_credit(context: CliContext, credit_number: str, reason: str) -> int:
    """Take a credit note back out of the book, because it was entered in error."""
    store = context.store(write=True)
    billing = BillingService(store)
    note = billing.find_credit(credit_number)
    if note is None:
        raise click.UsageError(f"no credit note with number {credit_number}")
    reversed_note = billing.reverse_credit(note.id, reason=reason)
    invoice = billing.get(note.invoice_id)
    sentence = (
        f"reversed {reversed_note.number}; {invoice.number} is {invoice.status}"
        f" with {format_money(billing.outstanding_cents(invoice.id))} still owed"
    )
    emit_record(context, data=asdict(reversed_note), sentence=sentence)
    return 0


@group.command("reverse")
@click.argument("reference")
@click.argument("entry")
@click.option("--on", help="Reversal day YYYY-MM-DD, default today.")
@click.option("--reason", required=True)
@click.pass_obj
def reverse(context: CliContext, reference: str, entry: str, on: str | None, reason: str) -> int:
    """Reverse a mistaken payment or refund by its entry id."""
    from fieldmark.domain.cash_entries import reverse_cash

    store = context.store(write=True)
    invoice = resolve_invoice(store, reference)
    data = reverse_cash(store, invoice.id, entry, reason, on)
    emit_record(
        context,
        data=asdict(data),
        sentence=(
            f"Reversed {data.kind} {entry} on {data.day} for {invoice.number}. "
            f"Amount {format_money(data.amount_cents)}  "
            f"Owed {format_money(data.outstanding_cents)}, "
            f"held {format_money(data.held_cents)}"
        ),
    )
    return 0
