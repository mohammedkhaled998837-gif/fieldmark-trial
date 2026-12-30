"""What one contract promised, earned and used."""

from __future__ import annotations

from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record, emit_report, emit_table
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import day, window_options
from fieldmark.cli.resolve import contract as resolve_contract
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.db.store import Store
from fieldmark.domain.reporting import (
    Reporter,
    billing_gaps,
    gaps_by_customer,
    margin,
    parts_consumed,
)
from fieldmark.domain.reporting.contract_visits import visit_values
from fieldmark.domain.reporting.window import Window, window
from fieldmark.errors import ValidationError
from fieldmark.money import format_money

PRIORITY_HEADERS = ("PRIORITY", "JOBS", "RESPONSE MET", "RESOLUTION MET", "WORST LATE (MIN)")


@group.command("sla")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.pass_obj
def sla(context: CliContext, customer_reference: str, contract_reference: str) -> int:
    """How the promises on one contract's jobs were kept."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    report = Reporter(store).sla(contract.id)
    sentence = (
        f"{contract.code}: {report.jobs} jobs, answered {report.response_rate:.0%} on time,"
        f" finished {report.resolution_rate:.0%} on time"
    )
    emit_record(
        context,
        data={
            "contract": contract.code,
            "jobs": report.jobs,
            "answered": report.answered,
            "finished": report.finished,
            "response_met": report.response_met,
            "response_missed": report.response_missed,
            "resolution_met": report.resolution_met,
            "resolution_missed": report.resolution_missed,
            "worst_response_minutes_late": report.worst_response_minutes_late,
            "worst_resolution_minutes_late": report.worst_resolution_minutes_late,
        },
        sentence=sentence,
    )
    return 0


def _measurement_span(store: Store, days: int | None, until: str | None) -> Window | None:
    """The days a margin is measured over, or nothing for the whole agreement.

    ``--until`` alone would be a window with no start, which nobody asked for
    and which would quietly mean "everything ever"; the pair is refused instead
    of guessed at.
    """
    if days is None:
        if until is not None:
            raise ValidationError(
                "--until needs --days, so the window has both ends", field="days", value=days
            )
        return None
    try:
        return window(store, days=days, until=day(store, until) if until else None)
    except ValueError as error:
        raise ValidationError(str(error), field="days", value=days) from error


@group.command("margin")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=None,
    help="Measure the last N days instead of the whole agreement.",
)
@click.option("--until", "until", default=None, help="Last day of the window, YYYY-MM-DD.")
@click.pass_obj
def show_margin(
    context: CliContext,
    customer_reference: str,
    contract_reference: str,
    days: int | None,
    until: str | None,
) -> int:
    """What a contract billed, what it cost, and what was left."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    measured = margin(store, contract.id, window=_measurement_span(store, days, until))
    sentence = (
        f"{contract.code}: billed {format_money(measured.billed_cents)},"
        f" cost {format_money(measured.cost_cents)},"
        f" margin {format_money(measured.margin_cents)}"
    )
    emit_record(
        context,
        data={
            "contract": contract.code,
            "billed_cents": measured.billed_cents,
            "parts_cost_cents": measured.parts_cost_cents,
            "labour_cost_cents": measured.labour_cost_cents,
            "cost_cents": measured.cost_cents,
            "margin_cents": measured.margin_cents,
            "margin_share": round(measured.margin_share, 4),
            "labour_minutes": measured.labour_minutes,
        },
        sentence=sentence,
    )
    return 0


@dataclass(frozen=True)
class PromiseLine:
    """One priority's promises, as a record a script can read."""

    priority: str
    jobs: int
    response_met: int
    response_missed: int
    resolution_met: int
    resolution_missed: int
    worst_resolution_minutes_late: int


@group.command("gaps")
@click.option("--on", "on_date", default=None, help="Day to measure from, YYYY-MM-DD.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the missing periods under the account they belong to.",
)
@click.pass_obj
def show_gaps(context: CliContext, on_date: str | None, by_customer: bool) -> int:
    """Contract periods that came due and were never billed."""
    store = context.store()
    report = billing_gaps(store, as_of=day(store, on_date) if on_date else None)
    if by_customer:
        accounts = gaps_by_customer(report)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "CONTRACTS", "DUE", "BILLED", "MISSING", "OLDEST MISSING"),
            lambda row: (
                row.customer_code,
                str(row.contracts),
                str(row.due),
                str(row.billed),
                str(row.missing),
                row.oldest_missing or "-",
            ),
            "every contract period has been billed",
            totals={
                "accounts": len(accounts),
                "missing": report.missing,
            },
            summary=(f"{report.missing} periods never billed across {len(accounts)} accounts"),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "CADENCE", "DUE", "BILLED", "MISSING", "OLDEST MISSING"),
        lambda row: (
            row.code,
            row.customer_code,
            row.cadence,
            str(row.due),
            str(row.billed),
            str(row.missing),
            row.oldest_missing or "-",
        ),
        "no active contract has a period due",
        totals={
            "contracts": len(report.rows),
            "due": sum(row.due for row in report.rows),
            "billed": sum(row.billed for row in report.rows),
            "missing": report.missing,
            "as_of": report.as_of,
        },
        summary=(
            f"{report.missing} periods unbilled across"
            f" {sum(1 for row in report.rows if row.missing)} contracts as of {report.as_of}"
        ),
    )
    return 0


@group.command("priorities")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.pass_obj
def by_priority(context: CliContext, customer_reference: str, contract_reference: str) -> int:
    """How the promises were kept, priority by priority."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    reports = Reporter(store).sla_by_priority(contract.id)
    rows = [
        PromiseLine(
            priority=priority,
            jobs=promise.jobs,
            response_met=promise.response_met,
            response_missed=promise.response_missed,
            resolution_met=promise.resolution_met,
            resolution_missed=promise.resolution_missed,
            worst_resolution_minutes_late=promise.worst_resolution_minutes_late,
        )
        for priority, promise in reports.items()
    ]
    emit_report(
        context,
        rows,
        PRIORITY_HEADERS,
        lambda row: (
            row.priority,
            str(row.jobs),
            f"{row.response_met}/{row.response_met + row.response_missed}",
            f"{row.resolution_met}/{row.resolution_met + row.resolution_missed}",
            str(row.worst_resolution_minutes_late),
        ),
        f"{contract.code} has no promised jobs yet",
    )
    return 0


CONSUMED_HEADERS = ("SKU", "NAME", "QUANTITY", "COST")


@group.command("parts")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--contract", "contract_reference", required=True, help="Contract code or ID.")
@click.pass_obj
def show_parts(context: CliContext, customer_reference: str, contract_reference: str) -> int:
    """What a contract's jobs have taken off the shelves."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    contract = resolve_contract(store, customer.id, contract_reference)
    consumed = parts_consumed(store, contract.id)
    emit_table(
        context,
        consumed,
        CONSUMED_HEADERS,
        lambda item: (item.sku, item.name, str(item.quantity), format_money(item.cost_cents)),
        f"{contract.code} has used no parts yet",
    )
    return 0


@group.command("fee-per-visit")
@window_options(365, help_text="Window to read the visits and the fees.")
@click.pass_obj
def show_fee_per_visit(context: CliContext, days: int, until: str | None) -> int:
    """What each visit under a contract is worth, against what it cost to attend."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = visit_values(store, window=span)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "VISITS", "FEE EACH", "COST EACH", "MARGIN"),
        lambda row: (
            row.code,
            row.customer_code,
            str(row.visits),
            format_money(row.fee_per_visit_cents),
            format_money(row.cost_per_visit_cents),
            format_money(row.margin_cents),
        ),
        "no contract was visited in the window",
        totals={
            "contracts": len(report.rows),
            "visits": report.visits,
            "since": report.since,
        },
        summary=(
            f"{report.visits} visits across {len(report.rows)} contracts since {report.since}"
        ),
    )
    return 0
