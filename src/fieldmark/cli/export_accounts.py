"""Writing the account and people reports out as CSV."""

from __future__ import annotations

from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.export import (
    ACCOUNT_COLUMNS,
    CALLBACK_ACCOUNT_COLUMNS,
    CALLBACK_COLUMNS,
    DEBT_BAND_COLUMNS,
    DESTINATION,
    PLAN_BAND_COLUMNS,
    PLAN_COLUMNS,
    group,
    write_rows,
)
from fieldmark.cli.output import emit_text
from fieldmark.cli.report.helpers import parse_day
from fieldmark.domain.reporting import account_report
from fieldmark.domain.reporting.accounts import accounts_by_debt_age
from fieldmark.domain.reporting.callbacks import callback_report, callbacks_by_customer
from fieldmark.domain.reporting.plan import plan_by_band, plan_report


@group.command("accounts")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=365,
    show_default=True,
    help="Billing window to count.",
)
@click.option("--until", "until", help="Read the book as it stood on this day.")
@click.option(
    "--by-age", "by_age", is_flag=True, help="Write the debt bands rather than the accounts."
)
@click.pass_obj
def export_accounts(
    context: CliContext, destination: Path, days: int, until: str | None, by_age: bool
) -> int:
    """Write one line per customer, or one line per band of debt age, as CSV."""
    store = context.store()
    report = account_report(store, days=days, until=parse_day(until) if until else None)
    if by_age:
        written = write_rows(destination, DEBT_BAND_COLUMNS, accounts_by_debt_age(report))
        emit_text(context, f"wrote {written} bands to {destination}")
        return 0
    written = write_rows(destination, ACCOUNT_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} customers to {destination}")
    return 0


@group.command("callbacks")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to count the jobs and the return visits.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Write the accounts rather than the machines.",
)
@click.pass_obj
def export_callbacks(context: CliContext, destination: Path, days: int, by_customer: bool) -> int:
    """Write the return visits out, as CSV."""
    store = context.store()
    if by_customer:
        written = write_rows(
            destination, CALLBACK_ACCOUNT_COLUMNS, callbacks_by_customer(store, days=days)
        )
        emit_text(context, f"wrote {written} accounts to {destination}")
        return 0
    report = callback_report(store, days=days)
    written = write_rows(destination, CALLBACK_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} machines to {destination}")
    return 0


@group.command("plan")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to read the planned visits.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Write the adherence bands rather than the contracts.",
)
@click.pass_obj
def export_plan(context: CliContext, destination: Path, days: int, by_band: bool) -> int:
    """Write the maintenance plan adherence, as CSV."""
    report = plan_report(context.store(), days=days)
    if by_band:
        written = write_rows(destination, PLAN_BAND_COLUMNS, plan_by_band(report))
        emit_text(context, f"wrote {written} bands to {destination}")
        return 0
    written = write_rows(destination, PLAN_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} contracts to {destination}")
    return 0
