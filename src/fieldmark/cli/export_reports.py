"""Writing the reports out as CSV: the ones a manager takes to a meeting."""

from __future__ import annotations

from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.export import (
    CHECK_COLUMNS,
    CONTRACT_COLUMNS,
    CONTRACT_COVER_COLUMNS,
    DESTINATION,
    GIVEN_AWAY_COLUMNS,
    JOB_MARGIN_COLUMNS,
    JOB_MIX_COLUMNS,
    JOB_MIX_CUSTOMER_COLUMNS,
    LEAD_TIME_COLUMNS,
    OUTLOOK_COLUMNS,
    PARTY_OUTLOOK_COLUMNS,
    QUOTE_AGE_COLUMNS,
    QUOTE_WIN_COLUMNS,
    RETENTION_COLUMNS,
    SCORECARD_COLUMNS,
    STATE_TOTAL_COLUMNS,
    SUPPLIER_SCORE_COLUMNS,
    TECHNICIAN_DAYS_COLUMNS,
    group,
    write_rows,
)
from fieldmark.cli.options import parse_day
from fieldmark.cli.output import emit_text
from fieldmark.domain.checks import run_checks
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.reporting import (
    contract_coverage,
    given_away,
    job_margin_by_technician,
    job_mix,
    lead_times,
    open_quotes,
    outlook,
    quote_wins,
    retention,
    retention_by_state,
    scorecards,
    supplier_scores,
    technician_days,
)
from fieldmark.domain.reporting.job_mix import job_mix_by_customer
from fieldmark.domain.reporting.outlook import outlook_by_party
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("outlook")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=30,
    show_default=True,
    help="How far ahead to look.",
)
@click.option(
    "--by-party",
    "by_party",
    is_flag=True,
    help="Write the parties rather than the movements.",
)
@click.pass_obj
def export_outlook(context: CliContext, destination: Path, days: int, by_party: bool) -> int:
    """Write what is due in and out over the next days, as CSV."""
    report = outlook(context.store(), days=days)
    if by_party:
        parties = outlook_by_party(report)
        written = write_rows(destination, PARTY_OUTLOOK_COLUMNS, parties)
        emit_text(context, f"wrote {written} parties to {destination}")
        return 0
    written = write_rows(destination, OUTLOOK_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} expected movements to {destination}")
    return 0


@group.command("check")
@DESTINATION
@click.option("--rule", "rule", default=None, help="Only this rule, by name.")
@click.pass_obj
def export_check(context: CliContext, destination: Path, rule: str | None) -> int:
    """Write what the check found, so it can be worked through away from a terminal."""
    report = run_checks(context.store(), rule=rule)
    written = write_rows(destination, CHECK_COLUMNS, report.findings)
    emit_text(
        context,
        f"wrote {written} findings to {destination}, across {len(report.rules)} rules",
    )
    return 0


@group.command("supplier-score")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=180,
    show_default=True,
    help="How far back to read the orders and the deliveries.",
)
@click.pass_obj
def export_supplier_score(context: CliContext, destination: Path, days: int) -> int:
    """Write what each supplier costs and how they delivered, as CSV."""
    store = context.store()
    report = supplier_scores(store, window=window(store, days=days))
    written = write_rows(destination, SUPPLIER_SCORE_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} suppliers to {destination}")
    return 0


@group.command("technician-days")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=30,
    show_default=True,
    help="How far back to count the days worked.",
)
@click.pass_obj
def export_technician_days(context: CliContext, destination: Path, days: int) -> int:
    """Write the days each technician worked, as CSV."""
    store = context.store()
    report = technician_days(store, window=window(store, days=days))
    written = write_rows(destination, TECHNICIAN_DAYS_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} technicians to {destination}")
    return 0


@group.command("given-away")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to read the unbillable time.",
)
@click.pass_obj
def export_given_away(context: CliContext, destination: Path, days: int) -> int:
    """Write the unbillable time per technician, as CSV."""
    store = context.store()
    report = given_away(store, window=window(store, days=days))
    written = write_rows(destination, GIVEN_AWAY_COLUMNS, report.rows)
    emit_text(
        context,
        f"wrote {written} technicians to {destination},"
        f" {format_money(report.given_cents)} given away",
    )
    return 0


@group.command("job-margin")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to take the closed jobs.",
)
@click.pass_obj
def export_job_margin(context: CliContext, destination: Path, days: int) -> int:
    """Write what each technician's work billed and left, as CSV."""
    store = context.store()
    report = job_margin_by_technician(store, window=window(store, days=days))
    written = write_rows(destination, JOB_MARGIN_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} technicians to {destination}")
    return 0


@group.command("job-mix")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to take the closed jobs.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Write the accounts rather than the kinds of job.",
)
@click.pass_obj
def export_job_mix(context: CliContext, destination: Path, days: int, by_customer: bool) -> int:
    """Write what each kind of job leaves, as CSV."""
    store = context.store()
    span = window(store, days=days)
    if by_customer:
        accounts = job_mix_by_customer(store, window=span)
        written = write_rows(destination, JOB_MIX_CUSTOMER_COLUMNS, accounts)
        emit_text(context, f"wrote {written} accounts to {destination}")
        return 0
    report = job_mix(store, window=span)
    written = write_rows(destination, JOB_MIX_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} groups to {destination}")
    return 0


@group.command("contract-cover")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=180,
    show_default=True,
    help="How far back to count the visits to covered machines.",
)
@click.pass_obj
def export_contract_cover(context: CliContext, destination: Path, days: int) -> int:
    """Write every covered machine and its visits, as CSV."""
    store = context.store()
    report = contract_coverage(store, window=window(store, days=days))
    rows = [row for contract in report.contracts for row in contract.rows]
    written = write_rows(destination, CONTRACT_COVER_COLUMNS, rows)
    emit_text(
        context,
        f"wrote {written} covered machines to {destination}, {report.unvisited} never visited",
    )
    return 0


@group.command("quote-age")
@DESTINATION
@click.pass_obj
def export_quote_age(context: CliContext, destination: Path) -> int:
    """Write the open quotes and how long they have waited, as CSV."""
    report = open_quotes(context.store())
    written = write_rows(destination, QUOTE_AGE_COLUMNS, report.rows)
    emit_text(
        context,
        f"wrote {written} open quotes to {destination}, worth {format_money(report.amount_cents)}",
    )
    return 0


@group.command("quote-win")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=365,
    show_default=True,
    help="How far back to take the quotes that were raised.",
)
@click.pass_obj
def export_quote_win(context: CliContext, destination: Path, days: int) -> int:
    """Write the per-customer quote record out, as CSV."""
    store = context.store()
    report = quote_wins(store, window=window(store, days=days))
    written = write_rows(destination, QUOTE_WIN_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} customers to {destination}")
    return 0


@group.command("scorecard")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to read the hours and the closed jobs.",
)
@click.pass_obj
def export_scorecard(context: CliContext, destination: Path, days: int) -> int:
    """Write one row per technician, as CSV."""
    report = scorecards(context.store(), days=days)
    written = write_rows(destination, SCORECARD_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} technicians to {destination}")
    return 0


@group.command("retention")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=365,
    show_default=True,
    help="Window to count what an account was worth.",
)
@click.option("--until", "until", help="Read the book as it stood on this day.")
@click.option("--quiet", "only_quiet", is_flag=True, help="Only accounts that have gone quiet.")
@click.option(
    "--by-state", "by_state", is_flag=True, help="Write the states rather than the accounts."
)
@click.pass_obj
def export_retention(
    context: CliContext,
    destination: Path,
    days: int,
    until: str | None,
    only_quiet: bool,
    by_state: bool,
) -> int:
    """Write which accounts stopped buying, as CSV."""
    store = context.store()
    report = retention(store, days=days, as_of=parse_day(until) if until else None)
    if by_state:
        written = write_rows(destination, STATE_TOTAL_COLUMNS, retention_by_state(report))
        emit_text(context, f"wrote {written} states to {destination}")
        return 0
    rows = (
        [row for row in report.rows if row.state in {"quiet", "dormant", "never"}]
        if only_quiet
        else report.rows
    )
    written = write_rows(destination, RETENTION_COLUMNS, rows)
    emit_text(context, f"wrote {written} accounts to {destination}")
    return 0


@group.command("lead-times")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=365,
    show_default=True,
    help="Window to count deliveries over.",
)
@click.pass_obj
def export_lead_times(context: CliContext, destination: Path, days: int) -> int:
    """Write how long each supplier actually took, as CSV."""
    store = context.store()
    report = lead_times(store, window=window(store, days=days))
    written = write_rows(destination, LEAD_TIME_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} suppliers to {destination}")
    return 0


@group.command("contracts")
@DESTINATION
@click.pass_obj
def export_contracts(context: CliContext, destination: Path) -> int:
    """Write every contract as CSV, one row each."""
    written = write_rows(
        destination, CONTRACT_COLUMNS, ContractRepository(context.store()).list_all()
    )
    emit_text(context, f"wrote {written} contracts to {destination}")
    return 0


# The stock exports live in their own module; importing it registers them here.
from fieldmark.cli import export_accounts as _export_accounts  # noqa: E402, F401
