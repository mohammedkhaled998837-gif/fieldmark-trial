"""What came in: quotes, revenue month by month, and the tax on it."""

from __future__ import annotations

from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.db.store import Store
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.reporting import (
    cash_by_month,
    earned_by_month,
    quote_conversion,
    quote_summary,
    revenue_by_month,
)
from fieldmark.domain.reporting.revenue import revenue_by_customer
from fieldmark.money import format_money


@dataclass(frozen=True)
class QuoteState:
    """One state quotes sit in, and what it is worth."""

    state: str
    count: int
    value_cents: int


@group.command("quotes")
@click.pass_obj
def quotes_report(context: CliContext) -> int:
    """How many quotes sit in each state, and what was accepted."""
    summary = quote_summary(context.store())
    states = [
        QuoteState(state=state, count=count, value_cents=value)
        for state, (count, value) in summary.items()
    ]
    emit_report(
        context,
        states,
        ("STATE", "COUNT", "VALUE"),
        lambda state: (state.state, str(state.count), format_money(state.value_cents)),
        "no quotes yet",
        totals={
            "conversion_bp": round(quote_conversion(summary) * 10_000),
            "states": {state: count for state, (count, _) in summary.items()},
        },
    )
    if not context.json_output:
        click.echo(f"accepted {quote_conversion(summary):.0%} of the value that was decided")
    return 0


def _revenue_by_customer(context: CliContext, store: Store, months: int) -> None:
    """The same window, gathered under the account the billing came from."""
    gathered = revenue_by_customer(store, months=months)
    billed = sum(row.billed_cents for row in gathered)
    collected = sum(row.collected_cents for row in gathered)
    emit_report(
        context,
        gathered,
        ("CUSTOMER", "NAME", "BILLED", "CREDITED", "NET", "COLLECTED", "REFUNDED", "CASH"),
        lambda row: (
            row.code,
            row.name,
            format_money(row.billed_cents),
            format_money(row.credited_cents),
            format_money(row.net_cents),
            format_money(row.collected_cents),
            format_money(row.refunded_cents),
            format_money(row.cash_cents),
        ),
        "nothing billed yet",
        totals={
            "customers": len(gathered),
            "billed_cents": billed,
            "credited_cents": sum(row.credited_cents for row in gathered),
            "net_cents": sum(row.net_cents for row in gathered),
            "collected_cents": collected,
            "refunded_cents": sum(row.refunded_cents for row in gathered),
            "cash_cents": sum(row.cash_cents for row in gathered),
        },
        summary=(
            f"{len(gathered)} accounts over {months} months, billed"
            f" {format_money(billed)} and collected {format_money(collected)}"
        ),
    )


@group.command("revenue")
@click.option(
    "--months",
    type=click.IntRange(min=1),
    default=6,
    show_default=True,
    help="How many months back to show.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the window under the account the billing came from.",
)
@click.pass_obj
def show_revenue(context: CliContext, months: int, by_customer: bool) -> int:
    """What was billed and collected, month by month."""
    store = context.store()
    if by_customer:
        _revenue_by_customer(context, store, months)
        return 0
    rows = revenue_by_month(store, months=months)
    emit_report(
        context,
        rows,
        ("MONTH", "BILLED", "CREDITED", "NET", "COLLECTED", "REFUNDED", "CASH"),
        lambda row: (
            row.month,
            format_money(row.billed_cents),
            format_money(row.credited_cents),
            format_money(row.net_cents),
            format_money(row.collected_cents),
            format_money(row.refunded_cents),
            format_money(row.cash_cents),
        ),
        "nothing billed yet",
        totals={
            "billed_cents": sum(row.billed_cents for row in rows),
            "credited_cents": sum(row.credited_cents for row in rows),
            "collected_cents": sum(row.collected_cents for row in rows),
            "refunded_cents": sum(row.refunded_cents for row in rows),
            "cash_cents": sum(row.cash_cents for row in rows),
        },
    )
    return 0


@group.command("earned")
@click.option(
    "--months",
    type=click.IntRange(min=1),
    default=6,
    show_default=True,
    help="How many months back to show.",
)
@click.option("--contract", default=None, help="One contract, by code.")
@click.option("--until", default=None, help="Last day of the report, YYYY-MM-DD.")
@click.option("--customer", default=None, help="One account, by code.")
@click.pass_obj
def show_earned(
    context: CliContext, months: int, contract: str | None, until: str | None, customer: str | None
) -> int:
    """What each month earned, against what it billed."""
    store = context.store()
    owner = resolve_customer(store, customer).id if customer else None
    one = _contract_id(store, owner, contract)
    from fieldmark.domain.fee_end import fee_balance

    ahead, offsets = fee_balance(store, one, owner)
    rows = earned_by_month(
        store,
        applied_ahead=offsets,
        months=months,
        contract_id=one,
        customer_id=owner,
        until=store.today() if until else None,
    )
    show_tax = any(row.credited_tax_cents for row in rows)
    emit_report(
        context,
        rows,
        (
            "MONTH",
            "INVOICED",
            "EARNED",
            "CREDITED",
            *(("CREDIT TAX",) if show_tax else ()),
            "NET EARNED",
            "DEFERRED",
        ),
        lambda row: (
            row.month,
            format_money(row.invoiced_cents),
            format_money(row.earned_cents),
            format_money(row.credited_cents),
            *((format_money(row.credited_tax_cents),) if show_tax else ()),
            format_money(row.net_earned_cents),
            format_money(row.deferred_cents),
        ),
        "nothing billed yet",
        totals={
            "invoiced_cents": sum(row.invoiced_cents for row in rows),
            "earned_cents": sum(row.earned_cents for row in rows),
            "credited_cents": sum(row.credited_cents for row in rows),
            "credited_tax_cents": sum(row.credited_tax_cents for row in rows),
            "net_earned_cents": sum(row.net_earned_cents for row in rows),
            **({"ahead_cents": sum(ahead.values())} if ahead else {}),
            "deferred_cents": sum(row.deferred_cents for row in rows),
        },
    )
    if not context.json_output:
        _earned_note(ahead)
    return 0


def _earned_note(ahead: dict[str, int]) -> None:
    if ahead:
        for number, value in ahead.items():
            click.echo(
                f"{number} money ahead after cancellation {format_money(value)} "
                "before tax. Credits clear this first."
            )
        return
    click.echo(
        "a credit note comes off the earning in the month it was issued,"
        " whichever month the invoice it corrects belongs to"
    )


@group.command("cash")
@click.option(
    "--months",
    type=click.IntRange(min=1),
    default=6,
    show_default=True,
    help="How many months back to show.",
)
@click.pass_obj
def show_cash(context: CliContext, months: int) -> int:
    """Money that moved: what came in, what went back, and what the month kept."""
    rows = cash_by_month(context.store(), months=months)
    emit_report(
        context,
        rows,
        ("MONTH", "IN", "OUT", "NET"),
        lambda row: (
            row.month,
            format_money(row.in_cents),
            format_money(row.out_cents),
            format_money(row.net_cents),
        ),
        "no money has moved yet",
        totals={
            "in_cents": sum(row.in_cents for row in rows),
            "out_cents": sum(row.out_cents for row in rows),
            "net_cents": sum(row.net_cents for row in rows),
        },
    )
    return 0


def _contract_id(store: Store, owner: str | None, contract: str | None) -> str | None:
    if not contract:
        return None
    matches = [
        row.id
        for row in ContractRepository(store).list_all()
        if row.code == contract.upper() and (owner is None or row.customer_id == owner)
    ]
    if not matches:
        raise click.UsageError(f"no contract with code {contract}")
    if len(matches) > 1:
        raise click.UsageError(f"Several accounts use {contract}. Add --customer CODE.")
    return matches[0]
