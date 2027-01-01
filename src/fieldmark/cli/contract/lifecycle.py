"""The moves a contract makes: activate, suspend, resume, cancel, expire, renew."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.contract import group
from fieldmark.cli.contract.shared import located
from fieldmark.cli.options import customer_option
from fieldmark.cli.output import emit_collection, emit_record
from fieldmark.cli.spec import Move
from fieldmark.domain.contract_lifecycle import ContractLifecycle
from fieldmark.domain.contracts import ContractRepository


def _move(
    context: CliContext,
    customer_reference: str,
    reference: str,
    action: str,
    reason: str | None = None,
) -> int:
    """Run one lifecycle move and report where the contract landed."""
    store = context.store(write=True)
    found = located(store, customer_reference, reference)
    lifecycle = ContractLifecycle(store)
    moves = {
        "activate": lambda: lifecycle.activate(found.id),
        "resume": lambda: lifecycle.resume(found.id),
        "suspend": lambda: lifecycle.suspend(found.id, reason or "suspended"),
        "cancel": lambda: lifecycle.cancel(found.id, reason or "cancelled"),
        "expire": lambda: lifecycle.expire(found.id),
    }
    updated = moves[action]()
    from fieldmark.domain.fee_end import excess_fees, unbilled_notices

    data = asdict(updated)
    sentence = f"{updated.code} is now {updated.status}"
    if action == "cancel":
        fees = list(excess_fees(store, contract=found.id).values())
        if fees:
            data["fees"] = [asdict(fee) for fee in fees]
            sentence += "\n" + "\n".join(fee.action for fee in fees)
        unbilled = unbilled_notices(store, updated)
        if unbilled:
            data["unbilled"] = unbilled
            sentence += "\n" + "\n".join(unbilled)
    emit_record(context, data=data, sentence=sentence)
    return 0


MOVES = (
    Move("activate", "Put a drafted contract into force."),
    Move("suspend", "Stop attending while the contract stands.", needs_reason=True),
    Move("resume", "Put a suspended contract back into force."),
    Move("cancel", "End a contract before its end date.", needs_reason=True),
    Move("expire", "Close a contract that has reached its end date."),
)


def _run_move(
    context: CliContext, action: str, customer_reference: str, reference: str, reason: str = ""
) -> int:
    """One entry point for the whole family of lifecycle moves."""
    return _move(context, customer_reference, reference, action, reason or None)


for _move_spec in MOVES:
    group.add_command(_move_spec.build(_run_move))


@group.command("renew")
@customer_option()
@click.argument("reference")
@click.option("--code", required=True, help="Code for the new term, unique in the database.")
@click.option(
    "--starts",
    "starts_on",
    default=None,
    help="First day of the new term; the day after the old one ends by default.",
)
@click.pass_obj
def renew(
    context: CliContext, customer_reference: str, reference: str, code: str, starts_on: str | None
) -> int:
    """Draft the next term of a contract, on the same terms."""
    store = context.store(write=True)
    found = located(store, customer_reference, reference)
    renewed = ContractRepository(store).renew(found.id, code=code, starts_on=starts_on)
    sentence = f"drafted {renewed.code} from {renewed.starts_on} to {renewed.ends_on}"
    emit_record(context, data=asdict(renewed), sentence=sentence)
    return 0


@group.command("periods")
@customer_option()
@click.argument("reference")
@click.option("--from", "first", required=True, help="First day of the range, YYYY-MM-DD.")
@click.option("--to", "last", required=True, help="Last day of the range, YYYY-MM-DD.")
@click.pass_obj
def periods(
    context: CliContext, customer_reference: str, reference: str, first: str, last: str
) -> int:
    """Show the billing periods that fall inside a range."""
    store = context.store()
    found = located(store, customer_reference, reference)
    ranges = ContractRepository(store).billing_periods(found.id, first=first, last=last)
    emit_collection(
        context,
        records=[{"from": item[0].isoformat(), "to": item[1].isoformat()} for item in ranges],
        headers=("FROM", "TO"),
        rows=[(item[0].isoformat(), item[1].isoformat()) for item in ranges],
        empty="no billing periods in that range",
    )
    return 0
