"""Commands for the preventive visits a contract has promised."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import parse_day
from fieldmark.cli.output import emit_record, emit_table
from fieldmark.cli.resolve import contract as resolve_contract
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.preventive import PreventivePlanner, summarise

VISIT_HEADERS = ("DUE", "EQUIPMENT", "WORK ORDER", "ID")
CALENDAR_HEADERS = ("DUE", "EQUIPMENT", "WORK ORDER")


@click.group(name="plan")
def group() -> None:
    """Plan the preventive visits a contract promises."""


@group.command("cadence")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.option(
    "--days",
    required=True,
    type=click.IntRange(min=0),
    help="Days between preventive visits, 0 for none.",
)
@click.pass_obj
def set_cadence(
    context: CliContext, customer_reference: str, contract_reference: str, days: int
) -> int:
    """State how often the contract promises a visit."""
    store = context.store(write=True)
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    updated = ContractRepository(store).set_maintenance_cadence(contract.id, days=days)
    sentence = (
        f"{updated.code} states a visit every {updated.pm_interval_days} days"
        if updated.pm_interval_days
        else f"{updated.code} states no preventive visits"
    )
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0


@group.command("generate")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.option(
    "--until",
    "until_text",
    required=True,
    help="Plan visits falling due up to this date, YYYY-MM-DD.",
)
@click.pass_obj
def generate(
    context: CliContext, customer_reference: str, contract_reference: str, until_text: str
) -> int:
    """Write the visits the contract promised up to a date."""
    store = context.store(write=True)
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    until = parse_day(until_text, field="until")
    visits = PreventivePlanner(store).run(contract.id, until=until)
    counts = summarise(visits)
    emit_table(
        context,
        visits,
        VISIT_HEADERS,
        lambda visit: (visit.due_on, visit.asset_code, visit.code, visit.id),
        "no visits fall due before that date",
    )
    if not context.json_output:
        click.echo(f"wrote {counts['planned']} visits, {counts['existing']} already planned")
    return 0


@group.command("calendar")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.option(
    "--within-days", type=int, default=30, show_default=True, help="How far ahead to look."
)
@click.pass_obj
def calendar(
    context: CliContext, customer_reference: str, contract_reference: str, within_days: int
) -> int:
    """Show the planned visits falling due soon."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    visits = PreventivePlanner(store).calendar(contract.id, within_days=within_days)
    emit_table(
        context,
        visits,
        CALENDAR_HEADERS,
        lambda visit: (visit.due_on, visit.asset_code, visit.code),
        f"no visits fall due in the next {within_days} days",
    )
    return 0
