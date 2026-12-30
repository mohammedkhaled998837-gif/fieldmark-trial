"""The tax on the book, and how long the bills took to go out."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import day, window_options
from fieldmark.db.store import Store
from fieldmark.domain.reporting import (
    tax_by_quarter,
)
from fieldmark.domain.reporting.billing_lag import billing_lag
from fieldmark.domain.reporting.tax import tax_by_rate
from fieldmark.money import format_money


def _tax_by_rate(context: CliContext, store: Store, year: int | None, until: str | None) -> None:
    """The same filing, read one tax rate at a time instead of one quarter."""
    rows = tax_by_rate(store, year=year, until=day(store, until) if until else None)
    due = sum(row.due_cents for row in rows)
    emit_report(
        context,
        rows,
        ("RATE", "INVOICES", "NET OF TAX", "TAX CHARGED", "CREDITED", "TAX CREDITED", "TAX DUE"),
        lambda row: (
            f"{row.rate_bp / 100:.2f}%",
            str(row.invoices),
            format_money(row.net_cents),
            format_money(row.charged_cents),
            format_money(row.credited_cents),
            format_money(row.credited_tax_cents),
            format_money(row.due_cents),
        ),
        "nothing has been billed yet",
        totals={
            "rates": len(rows),
            "invoices": sum(row.invoices for row in rows),
            "charged_cents": sum(row.charged_cents for row in rows),
            "credited_tax_cents": sum(row.credited_tax_cents for row in rows),
            "due_cents": due,
        },
        summary=f"Tax due: {format_money(due)} across {len(rows)} rates",
    )


@group.command("tax")
@click.option("--year", "year", type=int, default=None, help="One tax year, all four quarters.")
@click.option(
    "--until", "until", default=None, help="Stop at that day, YYYY-MM-DD, for a part year."
)
@click.option(
    "--by-rate",
    "by_rate",
    is_flag=True,
    help="Gather the filing under the tax rate each invoice carried.",
)
@click.pass_obj
def tax(context: CliContext, year: int | None, until: str | None, by_rate: bool) -> int:
    """Tax charged on what went out, and the tax the credits gave back."""
    store = context.store()
    if by_rate:
        _tax_by_rate(context, store, year, until)
        return 0
    report = tax_by_quarter(store, year=year, until=day(store, until) if until else None)
    emit_report(
        context,
        report.quarters,
        ("QUARTER", "INVOICES", "NET OF TAX", "TAX CHARGED", "CREDITED", "TAX CREDITED", "TAX DUE"),
        lambda row: (
            row.quarter,
            str(row.invoices),
            format_money(row.net_cents),
            format_money(row.charged_cents),
            format_money(row.credited_cents),
            format_money(row.credited_tax_cents),
            format_money(row.due_cents),
        ),
        "nothing has been billed yet",
        totals={
            "due_cents": report.due_cents,
            "charged_cents": report.charged_cents,
            "credited_tax_cents": report.credited_tax_cents,
        },
        summary=f"Tax due: {format_money(report.due_cents)}",
    )
    return 0


@group.command("billing-lag")
@window_options(365, help_text="Window to read the jobs that closed.")
@click.pass_obj
def show_billing_lag(context: CliContext, days: int, until: str | None) -> int:
    """How long finished work waited for its invoice, month by month."""
    report = billing_lag(
        context.store(), days=days, until=day(context.store(), until) if until else None
    )
    emit_report(
        context,
        report.rows,
        ("CLOSED IN", "JOBS", "AVERAGE", "WORST", "BILLED"),
        lambda row: (
            row.month,
            str(row.jobs),
            f"{row.average_days} days",
            f"{row.worst_days} days",
            format_money(row.value_cents),
        ),
        "no closed job reached an invoice in the window",
        totals={
            "months": len(report.rows),
            "jobs": report.jobs,
            "average_days": report.average_days,
            "value_cents": report.value_cents,
            "since": report.since,
        },
        summary=(
            f"{report.jobs} jobs billed since {report.since},"
            f" {report.average_days} days after they closed"
        ),
    )
    return 0
