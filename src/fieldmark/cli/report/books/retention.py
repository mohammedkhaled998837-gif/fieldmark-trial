"""What an account was worth, and whether it has gone quiet."""

from __future__ import annotations

from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    retention,
    retention_by_state,
)
from fieldmark.domain.reporting.retention import (
    RetentionReport,
    retention_by_band,
    retention_by_month,
)
from fieldmark.money import format_money


@dataclass(frozen=True)
class RankingLine:
    """One row of a ranking, with the money as numbers so JSON carries figures."""

    subject: str
    billed_cents: int
    credited_cents: int
    parts_cost_cents: int
    labour_cost_cents: int
    margin_cents: int
    margin_bp: int


def _retention_by_band(context: CliContext, report: RetentionReport) -> None:
    """Print the accounts by how long they have been silent, deepest first."""
    bands = retention_by_band(report)
    emit_report(
        context,
        bands,
        ("BAND", "ACCOUNTS", "BILLED", "QUIETEST"),
        lambda row: (
            row.band,
            str(row.accounts),
            format_money(row.billed_cents),
            "-" if row.quietest_days is None else f"{row.quietest_days} days",
        ),
        "no accounts in the book",
        totals={
            "bands": len(bands),
            "accounts": len(report.rows),
            "quiet": report.quiet,
        },
        summary=(
            f"{len(report.rows)} accounts in {len(bands)} bands, {report.quiet} of them quiet"
        ),
    )


def _retention_by_month(context: CliContext, report: RetentionReport) -> None:
    """Print the accounts under the month they last bought in, oldest month first."""
    months = retention_by_month(report)
    emit_report(
        context,
        months,
        ("LAST INVOICE MONTH", "ACCOUNTS", "BILLED"),
        lambda row: (
            row.month,
            str(row.accounts),
            format_money(row.billed_cents),
        ),
        "no accounts in the book",
        totals={
            "months": len(months),
            "accounts": sum(row.accounts for row in months),
            "quiet": report.quiet,
        },
        summary=(
            f"{sum(row.accounts for row in months)} accounts last billed across"
            f" {len(months)} months"
        ),
    )


@group.command("retention")
@window_options(365, help_text="Window to count what an account was worth.")
@click.option("--quiet", "only_quiet", is_flag=True, help="Only accounts that have gone quiet.")
@click.option(
    "--by-state",
    "by_state",
    is_flag=True,
    help="Gather the accounts by the state the report gave them.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the accounts by how long they have been silent.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the accounts under the month they last bought in.",
)
@click.pass_obj
def retention_report(
    context: CliContext,
    days: int,
    until: str | None,
    only_quiet: bool,
    by_state: bool,
    by_band: bool,
    by_month: bool,
) -> int:
    """Which accounts stopped buying, and what they used to be worth."""
    store = context.store()
    report = retention(store, days=days, as_of=parse_day(until) if until else None)
    if by_month:
        _retention_by_month(context, report)
        return 0
    if by_band:
        _retention_by_band(context, report)
        return 0
    if by_state:
        gathered = retention_by_state(report)
        emit_report(
            context,
            gathered,
            ("STATE", "ACCOUNTS", "BILLED", "QUIETEST"),
            lambda row: (
                row.state,
                str(row.accounts),
                format_money(row.billed_cents),
                "-" if row.quietest_days is None else f"{row.quietest_days} days",
            ),
            "no accounts in the book",
            totals={
                "states": len(gathered),
                "accounts": len(report.rows),
                "quiet": report.quiet,
            },
            summary=(
                f"{len(report.rows)} accounts across {len(gathered)} states,"
                f" {report.quiet} of them quiet"
            ),
        )
        return 0
    rows = (
        [row for row in report.rows if row.state in {"quiet", "dormant", "never"}]
        if only_quiet
        else report.rows
    )
    emit_report(
        context,
        rows,
        ("CUSTOMER", "NAME", "LAST INVOICE", "DAYS", "BILLED", "STATE"),
        lambda row: (
            row.code,
            row.name,
            row.last_invoice_on or "-",
            "-" if row.days_since is None else str(row.days_since),
            format_money(row.billed_cents),
            row.state,
        ),
        "no customers yet",
        totals={
            "accounts": len(rows),
            "quiet": sum(1 for row in rows if row.state == "quiet"),
            "dormant": sum(1 for row in rows if row.state == "dormant"),
            "at_risk_cents": sum(
                row.billed_cents for row in rows if row.state in {"quiet", "dormant"}
            ),
        },
        summary=(
            f"{len(rows)} accounts as of {report.as_of},"
            f" {sum(1 for row in rows if row.state == 'quiet')} quiet,"
            f" {sum(1 for row in rows if row.state == 'dormant')} dormant"
        ),
    )
    return 0
