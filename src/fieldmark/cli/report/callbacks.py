"""Commands about return visits: work that had to be done twice."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import parse_day
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import window_options, windowed
from fieldmark.db.store import Store
from fieldmark.domain.reporting import callback_report, callbacks_by_customer
from fieldmark.domain.reporting.callback_cost import callback_costs
from fieldmark.domain.reporting.callbacks import (
    callbacks_by_band,
    callbacks_by_month,
    callbacks_by_site,
)
from fieldmark.money import format_money


def _callbacks_by_month(
    context: CliContext, store: Store, days: int, until: str | None, since: str
) -> None:
    """Print the return visits under the month the job came in, newest month first."""
    months = callbacks_by_month(store, days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        months,
        ("MONTH", "JOBS", "CALLBACKS", "SHARE"),
        lambda row: (
            row.month,
            str(row.jobs),
            str(row.callbacks),
            f"{row.rate_bp / 100:.1f}%",
        ),
        "no return visits in the window",
        totals={
            "months": len(months),
            "jobs": sum(row.jobs for row in months),
            "callbacks": sum(row.callbacks for row in months),
            "since": since,
        },
        summary=(
            f"{sum(row.callbacks for row in months)} callbacks across"
            f" {len(months)} months since {since}"
        ),
    )


@group.command("callbacks")
@window_options(90, help_text="How far back to count.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the return visits under the account that paid for them.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the machines by how much of their work came back.",
)
@click.option(
    "--by-site",
    "by_site",
    is_flag=True,
    help="Gather the return visits under the place they happened.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the return visits under the month the job came in.",
)
@click.pass_obj
def show_callbacks(
    context: CliContext,
    days: int,
    until: str | None,
    by_customer: bool,
    by_band: bool,
    by_site: bool,
    by_month: bool,
) -> int:
    """Equipment that needed a return visit, and the share of jobs that did."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=callback_report)
    if by_month:
        _callbacks_by_month(context, store, days, until, report.since)
        return 0
    if by_site:
        sites = callbacks_by_site(store, report)
        emit_report(
            context,
            sites,
            ("SITE", "NAME", "MACHINES", "JOBS", "CALLBACKS"),
            lambda row: (
                row.site_code,
                row.site_name,
                str(row.machines),
                str(row.jobs),
                str(row.callbacks),
            ),
            "no return visits in the window",
            totals={
                "sites": len(sites),
                "machines": len(report.rows),
                "jobs": report.jobs,
                "callbacks": report.callbacks,
                "rate_bp": report.rate_bp,
            },
            summary=(f"{report.callbacks} callbacks at {len(sites)} sites since {report.since}"),
        )
        return 0
    if by_band:
        bands = callbacks_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "MACHINES", "JOBS", "CALLBACKS"),
            lambda row: (
                row.band,
                str(row.machines),
                str(row.jobs),
                str(row.callbacks),
            ),
            "no return visits in the window",
            totals={
                "bands": len(bands),
                "machines": len(report.rows),
                "jobs": report.jobs,
                "callbacks": report.callbacks,
                "rate_bp": report.rate_bp,
            },
            summary=(
                f"{report.callbacks} callbacks across {len(report.rows)} machines in"
                f" {len(bands)} bands since {report.since}"
            ),
        )
        return 0
    if by_customer:
        accounts = callbacks_by_customer(
            context.store(), days=days, until=parse_day(until) if until else None
        )
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "NAME", "JOBS", "CALLBACKS", "ASSETS", "SHARE"),
            lambda row: (
                row.code,
                row.name,
                str(row.jobs),
                str(row.callbacks),
                str(row.assets),
                f"{row.rate_bp / 100:.1f}%",
            ),
            "no return visits in the window",
            totals={
                "callbacks": sum(row.callbacks for row in accounts),
                "jobs": sum(row.jobs for row in accounts),
                "since": report.since,
            },
            summary=(
                f"{sum(row.callbacks for row in accounts)} callbacks for"
                f" {len(accounts)} accounts since {report.since}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("ASSET", "NAME", "JOBS", "CALLBACKS", "SHARE"),
        lambda row: (
            row.code,
            row.name,
            str(row.jobs),
            str(row.callbacks),
            f"{row.rate_bp / 100:.1f}%",
        ),
        "no return visits in the window",
        totals={
            "callbacks": report.callbacks,
            "jobs": report.jobs,
            "rate_bp": report.rate_bp,
            "since": report.since,
        },
        summary=(
            f"{report.callbacks} callbacks in {report.jobs} jobs since {report.since},"
            f" {report.rate_bp / 100:.1f}% of the work"
        ),
    )
    return 0


@group.command("callback-cost")
@window_options(90, help_text="Window to read the return visits and what they took.")
@click.pass_obj
def show_callback_cost(context: CliContext, days: int, until: str | None) -> int:
    """What the return visits cost in parts and hours, the dearest account first."""
    report = callback_costs(context.store(), days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        report.rows,
        ("CUSTOMER", "NAME", "CALLBACKS", "BILLED", "COST", "MARGIN"),
        lambda row: (
            row.code,
            row.name,
            str(row.callbacks),
            format_money(row.billed_cents),
            format_money(row.cost_cents),
            format_money(row.margin_cents),
        ),
        "no work came back in the window",
        totals={
            "customers": len(report.rows),
            "callbacks": report.callbacks,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{report.callbacks} return visits cost {format_money(report.cost_cents)}"
            f" since {report.since}"
        ),
    )
    return 0
