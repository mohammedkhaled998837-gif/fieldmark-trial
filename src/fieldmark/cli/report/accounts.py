"""Commands that look at the book one customer at a time."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import window_options, windowed
from fieldmark.domain.reporting import account_report, accounts_by_debt_age
from fieldmark.domain.reporting.accounts import accounts_by_owed_band
from fieldmark.money import format_money


@group.command("accounts")
@window_options(365, help_text="Billing window to count.")
@click.option(
    "--by-age",
    "by_age",
    is_flag=True,
    help="Gather the accounts by how late the oldest unpaid invoice is.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the accounts by how much they owe.",
)
@click.pass_obj
def show_accounts(
    context: CliContext, days: int, until: str | None, by_age: bool, by_band: bool
) -> int:
    """Every customer's contracts, open work, billing and unpaid money."""
    report = windowed(context.store(), days=days, until=until, build=account_report)
    if by_band:
        owed = accounts_by_owed_band(report)
        emit_report(
            context,
            owed,
            ("BAND", "ACCOUNTS", "OWED", "BILLED"),
            lambda row: (
                row.band,
                str(row.accounts),
                format_money(row.owed_cents),
                format_money(row.billed_cents),
            ),
            "no customers yet",
            totals={
                "bands": len(owed),
                "accounts": len(report.rows),
                "billed_cents": report.billed_cents,
                "owed_cents": report.owed_cents,
            },
            summary=(
                f"{len(report.rows)} accounts in {len(owed)} bands,"
                f" owed {format_money(report.owed_cents)}"
            ),
        )
        return 0
    if by_age:
        bands = accounts_by_debt_age(report)
        emit_report(
            context,
            bands,
            ("BAND", "ACCOUNTS", "OWED", "BILLED", "WORST"),
            lambda row: (
                row.band,
                str(row.accounts),
                format_money(row.owed_cents),
                format_money(row.billed_cents),
                f"{row.worst_days} days",
            ),
            "no customers yet",
            totals={
                "billed_cents": report.billed_cents,
                "owed_cents": report.owed_cents,
                "since": report.since,
            },
            summary=(
                f"{len(report.rows)} accounts in {len(bands)} bands,"
                f" owed {format_money(report.owed_cents)}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("CUSTOMER", "NAME", "CONTRACTS", "OPEN", "BILLED", "OWED", "OLDEST DUE"),
        lambda row: (
            row.code,
            row.name,
            str(row.contracts),
            str(row.open_jobs),
            format_money(row.billed_cents),
            format_money(row.owed_cents),
            row.oldest_due_on or "-",
        ),
        "no customers yet",
        totals={
            "billed_cents": report.billed_cents,
            "owed_cents": report.owed_cents,
            "since": report.since,
        },
        summary=(
            f"billed {format_money(report.billed_cents)} since {report.since},"
            f" owed {format_money(report.owed_cents)}"
        ),
    )
    return 0
