"""Drafting a contract, listing the book, and what a term says."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.contract import group
from fieldmark.cli.contract.shared import located
from fieldmark.cli.desk_text import future_text, next_term
from fieldmark.cli.options import customer_option
from fieldmark.cli.output import (
    emit_record,
    emit_table,
    render_record,
    render_table,
)
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.contract_terms import CADENCES, PRIORITIES
from fieldmark.domain.contracts import COVERAGE, ContractRepository
from fieldmark.money import format_money, parse_basis_points, parse_cents

HEADERS = ("CODE", "NAME", "COVERAGE", "CADENCE", "PRICE", "TERM", "STATUS", "ID")
STATUS_FILTER = click.Choice(("draft", "active", "suspended", "cancelled", "expired"))


@group.command("add")
@customer_option()
@click.option("--code", required=True, help="Contract code, unique within the customer.")
@click.option("--name", required=True, help="What the agreement is called.")
@click.option("--coverage", required=True, type=click.Choice(COVERAGE))
@click.option("--cadence", required=True, type=click.Choice(CADENCES))
@click.option("--price", required=True, help="Price per period, for example 450.00.")
@click.option("--labour-rate", required=True, help="Charge-out rate per hour, for example 85.00.")
@click.option("--starts", "starts_on", required=True, help="First day covered, YYYY-MM-DD.")
@click.option("--ends", "ends_on", required=True, help="Last day covered, YYYY-MM-DD.")
@click.option("--tax-rate", default="0", show_default=True, help="Tax percentage, for example 19.")
@click.option(
    "--parts-markup", default="0", show_default=True, help="Markup on chargeable parts, in percent."
)
@click.option(
    "--auto-renew", is_flag=True, default=False, help="Renew for another period at the end."
)
@click.option(
    "--notice-days",
    type=int,
    default=30,
    show_default=True,
    help="Days of notice needed to stop a renewal.",
)
@click.pass_obj
def add(
    context: CliContext,
    customer_reference: str,
    code: str,
    name: str,
    coverage: str,
    cadence: str,
    price: str,
    labour_rate: str,
    starts_on: str,
    ends_on: str,
    tax_rate: str,
    parts_markup: str,
    auto_renew: bool,
    notice_days: int,
) -> int:
    """Draft a contract."""
    store = context.store(write=True)
    account = resolve_customer(store, customer_reference)
    created = ContractRepository(store).create(
        customer_id=account.id,
        code=code,
        name=name,
        coverage=coverage,
        billing_cadence=cadence,
        price_cents=parse_cents(price, field="price"),
        labour_rate_cents=parse_cents(labour_rate, field="labour_rate"),
        tax_rate_bp=parse_basis_points(tax_rate, field="tax_rate"),
        parts_markup_bp=parse_basis_points(parts_markup, field="parts_markup"),
        starts_on=starts_on,
        ends_on=ends_on,
        auto_renew=auto_renew,
        notice_days=notice_days,
    )
    sentence = f"drafted contract {created.code} ({created.id}) as {created.status}"
    emit_record(context, data=asdict(created), sentence=sentence)
    return 0


@group.command("list")
@customer_option()
@click.option("--status", "status_filter", type=STATUS_FILTER, default=None)
@click.pass_obj
def list_contracts(context: CliContext, customer_reference: str, status_filter: str | None) -> int:
    """List an account's contracts."""
    store = context.store()
    account = resolve_customer(store, customer_reference)
    contracts = ContractRepository(store).list_for_customer(account.id)
    if status_filter is not None:
        contracts = [item for item in contracts if item.status == status_filter]
    emit_table(
        context,
        contracts,
        HEADERS,
        lambda item: (
            item.code,
            item.name,
            item.coverage,
            item.billing_cadence,
            format_money(item.price_cents),
            f"{item.starts_on}..{item.ends_on}",
            item.status,
            item.id,
        ),
        f"{account.code} has no contracts yet",
    )
    return 0


@group.command("show")
@customer_option()
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, customer_reference: str, reference: str) -> int:
    """Show one contract and the promises it makes."""
    store = context.store()
    found = located(store, customer_reference, reference)
    terms = ContractRepository(store).sla_terms(found.id)
    if context.json_output:
        payload = dict(asdict(found))
        payload.update(next_term(store, found.id, "fee"))
        payload["sla_terms"] = [asdict(term) for term in terms]
        emit_record(context, data=payload, sentence="")
        return 0
    table = render_table(
        ("PRIORITY", "RESPOND", "RESOLVE"),
        [
            (term.priority, f"{term.response_minutes} min", f"{term.resolution_minutes} min")
            for term in terms
        ],
        empty="no promises recorded",
    )
    details = dict(asdict(found))
    details["fee"] = format_money(details.pop("price_cents"))
    click.echo(render_record(details))
    next_price = next_term(store, found.id, "fee")
    if next_price:
        click.echo("Next fee " + future_text(next_price))
    click.echo("")
    click.echo(table)
    return 0


@group.command("sla-set")
@customer_option()
@click.argument("reference")
@click.option("--priority", required=True, type=click.Choice(PRIORITIES))
@click.option("--respond-minutes", type=int, required=True)
@click.option("--resolve-minutes", type=int, required=True)
@click.pass_obj
def sla_set(
    context: CliContext,
    customer_reference: str,
    reference: str,
    priority: str,
    respond_minutes: int,
    resolve_minutes: int,
) -> int:
    """Set the promise a contract makes for one priority."""
    store = context.store(write=True)
    found = located(store, customer_reference, reference)
    term = ContractRepository(store).set_sla_term(
        found.id,
        priority=priority,
        response_minutes=respond_minutes,
        resolution_minutes=resolve_minutes,
    )
    sentence = (
        f"{found.code} {term.priority}: respond in {term.response_minutes} min, "
        f"resolve in {term.resolution_minutes} min"
    )
    emit_record(context, data=asdict(term), sentence=sentence)
    return 0


@group.command("reprice")
@customer_option()
@click.argument("reference")
@click.option("--price", required=True, help="The new fee, as an amount.")
@click.option("--from", "from_day", required=True, help="The day the new fee starts.")
@click.pass_obj
def reprice(
    context: CliContext,
    customer_reference: str,
    reference: str,
    price: str,
    from_day: str,
) -> int:
    """Schedule a fee from the start of an unbilled period."""
    store = context.store(write=True)
    found = located(store, customer_reference, reference)
    repriced = ContractRepository(store).reprice(
        found.id, price_cents=parse_cents(price), from_day=from_day
    )
    emit_record(
        context,
        data=asdict(repriced),
        sentence=f"{repriced.code} bills {format_money(repriced.price_cents)} from {from_day}",
    )
    return 0
