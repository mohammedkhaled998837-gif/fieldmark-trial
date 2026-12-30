"""Commands about how far the work reached: the cover bought, the quotes waiting."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.db.store import Store
from fieldmark.domain.reporting import (
    contract_coverage,
    scorecard_by_band,
    scorecards,
)
from fieldmark.domain.reporting.contract_cover import (
    coverage_by_band,
    coverage_by_customer,
    coverage_by_month,
)
from fieldmark.domain.reporting.scorecard import scorecards_by_month
from fieldmark.domain.reporting.window import Window, window
from fieldmark.money import format_money


def _cover_by_month(context: CliContext, store: Store, span: Window) -> None:
    """Print the visits under the month the work closed, newest month first."""
    months = coverage_by_month(store, window=span)
    emit_report(
        context,
        months,
        ("MONTH", "VISITS", "MACHINES", "CRITICAL"),
        lambda row: (
            row.month,
            str(row.visits),
            str(row.machines),
            str(row.critical_visits),
        ),
        "nothing was visited in the window",
        totals={
            "months": len(months),
            "visits": sum(row.visits for row in months),
            "critical_visits": sum(row.critical_visits for row in months),
        },
        summary=(
            f"{sum(row.visits for row in months)} visits across {len(months)} months"
            f" since {span.since}"
        ),
    )


@group.command("contract-cover")
@window_options(180, help_text="How far back to count the visits to covered machines.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the contracts under the account that bought them.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the contracts by how much of their estate the work reached.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the visits under the month the work closed.",
)
@click.pass_obj
def show_contract_cover(
    context: CliContext,
    days: int,
    until: str | None,
    by_customer: bool,
    by_band: bool,
    by_month: bool,
) -> int:
    """How much of each contract's estate the work actually reached."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    if by_month:
        _cover_by_month(context, store, span)
        return 0
    report = contract_coverage(store, window=span)
    if by_band:
        bands = coverage_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "CONTRACTS", "MACHINES", "VISITED", "CRITICAL LEFT"),
            lambda row: (
                row.band,
                str(row.contracts),
                str(row.assets),
                str(row.visited),
                str(row.critical_unvisited),
            ),
            "no live contract covers a machine",
            totals={
                "bands": len(bands),
                "contracts": len(report.contracts),
                "assets": report.assets,
                "visited": report.visited,
                "unvisited": report.unvisited,
                "reached_bp": report.reached_bp,
            },
            summary=(
                f"{len(report.contracts)} contracts in {len(bands)} bands,"
                f" {report.unvisited} machines paid for and never opened"
            ),
        )
        return 0
    if by_customer:
        accounts = coverage_by_customer(report)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "CONTRACTS", "MACHINES", "VISITED", "REACHED", "CRITICAL LEFT"),
            lambda row: (
                row.customer_code,
                str(row.contracts),
                str(row.assets),
                str(row.visited),
                f"{row.reached_bp / 100:.0f}%",
                str(row.critical_unvisited),
            ),
            "no live contract covers a machine",
            totals={
                "accounts": len(accounts),
                "contracts": len(report.contracts),
                "assets": report.assets,
                "visited": report.visited,
                "unvisited": report.unvisited,
                "reached_bp": report.reached_bp,
            },
            summary=(
                f"{len(accounts)} accounts hold {len(report.contracts)} contracts over"
                f" {report.assets} machines, {report.unvisited} never opened"
            ),
        )
        return 0
    emit_report(
        context,
        report.contracts,
        ("CONTRACT", "CUSTOMER", "MACHINES", "VISITED", "REACHED", "CRITICAL LEFT"),
        lambda contract: (
            contract.contract_code,
            contract.customer_code,
            str(contract.assets),
            str(contract.visited),
            f"{contract.reached_bp / 100:.0f}%",
            str(contract.critical_unvisited),
        ),
        "no live contract covers a machine",
        totals={
            "contracts": len(report.contracts),
            "assets": report.assets,
            "visited": report.visited,
            "unvisited": report.unvisited,
            "reached_bp": report.reached_bp,
        },
        summary=(
            f"{report.visited} of {report.assets} covered machines were visited since"
            f" {report.since}, {report.unvisited} were paid for and never opened"
        ),
    )
    return 0


def _scorecard_by_month(context: CliContext, store: Store, days: int, until: str | None) -> None:
    """Print the team's month by month record, newest month first."""
    months = scorecards_by_month(store, days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        months,
        ("MONTH", "VISITS", "JOBS", "HOURS", "BILLABLE", "VALUE", "EACH", "CLOSED", "HELD"),
        lambda row: (
            row.month,
            str(row.visits),
            str(row.jobs),
            f"{row.minutes // 60}:{row.minutes % 60:02d}",
            f"{row.billable_bp / 100:.0f}%",
            format_money(row.value_cents),
            format_money(row.per_hour_cents),
            str(row.closed),
            f"{row.stuck_bp / 100:.0f}%",
        ),
        "no labour booked in the window",
        totals={
            "months": len(months),
            "minutes": sum(row.minutes for row in months),
            "value_cents": sum(row.value_cents for row in months),
            "closed": sum(row.closed for row in months),
        },
        summary=(
            f"{sum(row.minutes for row in months) // 60}h across {len(months)} months,"
            f" {format_money(sum(row.value_cents for row in months))} of labour"
        ),
    )


@group.command("scorecard")
@window_options(90, help_text="How far back to read the hours and the closed jobs.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the technicians by the share of their hours that could be billed.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the team's hours and closures under the month they happened.",
)
@click.pass_obj
def show_scorecard(
    context: CliContext, days: int, until: str | None, by_band: bool, by_month: bool
) -> int:
    """One page per technician: hours, value, billable share and how the work held."""
    store = context.store()
    if by_month:
        _scorecard_by_month(context, store, days, until)
        return 0
    report = scorecards(store, days=days, until=parse_day(until) if until else None)
    if by_band:
        bands = scorecard_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PEOPLE", "HOURS", "BILLABLE", "VALUE"),
            lambda row: (
                row.band,
                str(row.people),
                f"{row.minutes // 60}h",
                f"{row.billable_minutes // 60}h",
                format_money(row.value_cents),
            ),
            "no labour booked in the window",
            totals={
                "bands": len(bands),
                "technicians": len(report.rows),
                "minutes": sum(row.minutes for row in report.rows),
                "value_cents": sum(row.value_cents for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} technicians in {len(bands)} bands,"
                f" {sum(row.billable_minutes for row in report.rows) // 60}h billable"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "JOBS", "HOURS", "BILLABLE", "VALUE", "PER HOUR", "STUCK"),
        lambda row: (
            row.code,
            row.name,
            str(row.closed),
            row.hours,
            f"{row.billable_bp / 100:.0f}%",
            format_money(row.value_cents),
            format_money(row.per_hour_cents),
            "-" if row.closed == 0 else f"{row.stuck_bp / 100:.0f}%",
        ),
        "nobody booked time or closed a job in this window",
        totals={
            "technicians": len(report.rows),
            "closures": report.closures,
            "minutes": report.minutes,
            "billable_minutes": report.billable_minutes,
            "billable_bp": report.billable_bp,
            "value_cents": report.value_cents,
        },
        summary=(
            f"{len(report.rows)} technicians booked {report.minutes // 60} hours"
            f" ({report.billable_bp / 100:.0f}% billable) worth"
            f" {format_money(report.value_cents)} and closed {report.closures} jobs"
        ),
    )
    return 0
