"""Commands for customer accounts."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record, emit_table, render_record
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.customers import CustomerRepository

HEADERS = ("CODE", "NAME", "TERMS", "EMAIL", "ID")


@click.group(name="customer")
def group() -> None:
    """Manage the accounts that are billed."""


@group.command("add")
@click.option("--code", required=True, help="Short unique code, for example ACME-NORTH.")
@click.option("--name", required=True, help="Legal or trading name.")
@click.option("--email", default=None, help="Where invoices are sent.")
@click.option(
    "--terms",
    "payment_terms_days",
    type=int,
    default=30,
    show_default=True,
    help="Days allowed before an invoice is overdue.",
)
@click.option("--tax-exempt", is_flag=True, default=False, help="Account is not charged tax.")
@click.option("--notes", default=None, help="Free-form note kept with the account.")
@click.pass_obj
def add(
    context: CliContext,
    code: str,
    name: str,
    email: str | None,
    payment_terms_days: int,
    tax_exempt: bool,
    notes: str | None,
) -> int:
    """Open a new account."""
    created = CustomerRepository(context.store(write=True)).create(
        code=code,
        name=name,
        billing_email=email,
        payment_terms_days=payment_terms_days,
        tax_exempt=tax_exempt,
        notes=notes,
    )
    emit_record(context, data=asdict(created), sentence=f"created customer {created.code}")
    return 0


@group.command("list")
@click.pass_obj
def list_customers(context: CliContext) -> int:
    """List every account, ordered by code."""
    customers = CustomerRepository(context.store()).list_all()
    emit_table(
        context,
        customers,
        HEADERS,
        lambda item: (
            item.code,
            item.name,
            str(item.payment_terms_days),
            item.billing_email or "-",
            item.id,
        ),
        "no customers yet",
    )
    return 0


@group.command("show")
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, reference: str) -> int:
    """Show one account by id or code."""
    fields = asdict(resolve_customer(context.store(), reference))
    emit_record(context, data=fields, sentence=render_record(dict(fields)))
    return 0


@group.command("rename")
@click.argument("reference")
@click.option("--name", required=True, help="The new display name.")
@click.pass_obj
def rename(context: CliContext, reference: str, name: str) -> int:
    """Change the name an account is shown under."""
    store = context.store(write=True)
    updated = CustomerRepository(store).rename(resolve_customer(store, reference).id, name)
    sentence = f"renamed {updated.code} to {updated.name}"
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0


@group.command("set-terms")
@click.argument("reference")
@click.option(
    "--days",
    type=click.IntRange(min=0),
    required=True,
    help="Days allowed before an invoice is overdue; 0 means on the day.",
)
@click.pass_obj
def set_terms(context: CliContext, reference: str, days: int) -> int:
    """Change how long an account has to pay."""
    store = context.store(write=True)
    account = resolve_customer(store, reference)
    updated = CustomerRepository(store).set_payment_terms(account.id, days)
    sentence = f"{updated.code} now has {updated.payment_terms_days} days to pay"
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0
