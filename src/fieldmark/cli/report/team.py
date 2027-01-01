"""Commands that answer the questions a service manager asks each month."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.desk_text import warn_cover
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    UnbilledReport,
    jobs_at_a_loss,
    losses_by_customer,
    supplier_scores,
    supplier_scores_by_band,
    unbilled_jobs,
)
from fieldmark.domain.reporting.losses import losses_by_band
from fieldmark.domain.reporting.supplier_score import supplier_scores_by_month
from fieldmark.domain.reporting.unbilled import unbilled_by_month
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("unbilled")
@window_options(90, help_text="How far back to look at closed jobs.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the missing bills by customer instead of listing jobs.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the missing bills under the month the work was closed.",
)
@click.pass_obj
def show_unbilled(
    context: CliContext, days: int, until: str | None, by_customer: bool, by_month: bool
) -> int:
    """Closed jobs nobody invoiced, and what the work was worth."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = unbilled_jobs(store, window=span)
    for job in report.rows:
        warn_cover(store, job.code)
    if by_customer:
        _unbilled_by_customer(context, report)
        return 0
    if by_month:
        months = unbilled_by_month(report)
        emit_report(
            context,
            months,
            ("MONTH", "JOBS", "LABOUR", "PARTS SALE", "AT STAKE"),
            lambda row: (
                row.month,
                str(row.jobs),
                format_money(row.labour_value_cents),
                format_money(row.parts_cost_cents),
                format_money(row.at_stake_cents),
            ),
            "every closed job has been billed",
            totals={
                "months": len(months),
                "jobs": len(report.rows),
                "at_stake_cents": report.at_stake_cents,
                "since": report.since,
            },
            summary=(
                f"{format_money(report.at_stake_cents)} at stake across"
                f" {len(report.rows)} jobs in {len(months)} months"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("JOB", "CUSTOMER", "CLOSED", "LABOUR", "PARTS SALE", "AT STAKE"),
        lambda row: (
            row.code,
            row.customer_code,
            row.closed_on,
            format_money(row.labour_value_cents),
            format_money(row.parts_cost_cents),
            format_money(row.at_stake_cents),
        ),
        "every closed job has been billed",
        totals={
            "jobs": len(report.rows),
            "labour_value_cents": sum(row.labour_value_cents for row in report.rows),
            "parts_cost_cents": sum(row.parts_cost_cents for row in report.rows),
            "at_stake_cents": report.at_stake_cents,
        },
        summary=(
            f"{len(report.rows)} closed jobs were never billed since {report.since},"
            f" worth {format_money(report.at_stake_cents)}"
        ),
    )
    return 0


@group.command("losses")
@window_options(90, help_text="How far back to look at closed jobs.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the losses under the account that paid for them.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the losing jobs by how much of the bill they lost.",
)
@click.pass_obj
def show_losses(
    context: CliContext, days: int, until: str | None, by_customer: bool, by_band: bool
) -> int:
    """Closed jobs that cost more in parts than they billed."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = jobs_at_a_loss(store, window=span)
    if by_band:
        bands = losses_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "JOBS", "BILLED", "LOST"),
            lambda row: (
                row.band,
                str(row.jobs),
                format_money(row.billed_cents),
                format_money(row.lost_cents),
            ),
            "no job lost money in the window",
            totals={
                "bands": len(bands),
                "jobs": len(report.rows),
                "billed_cents": report.billed_cents,
                "lost_cents": report.lost_cents,
            },
            summary=(
                f"{len(report.rows)} jobs lost {format_money(report.lost_cents)}"
                f" in {len(bands)} bands since {report.since}"
            ),
        )
        return 0
    if by_customer:
        grouped = losses_by_customer(report)
        emit_report(
            context,
            grouped,
            ("CUSTOMER", "JOBS", "BILLED", "PARTS COST", "LOSS"),
            lambda row: (
                row.customer_code,
                str(row.jobs),
                format_money(row.billed_cents),
                format_money(row.parts_cost_cents),
                format_money(row.loss_cents),
            ),
            "no job lost money in the window",
            totals={
                "customers": len(grouped),
                "jobs": len(report.rows),
                "billed_cents": report.billed_cents,
                "lost_cents": report.lost_cents,
            },
            summary=(
                f"{len(grouped)} customers lost {format_money(report.lost_cents)}"
                f" across {len(report.rows)} jobs since {report.since}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("JOB", "CUSTOMER", "CLOSED", "BILLED", "PARTS COST", "LOSS"),
        lambda row: (
            row.code,
            row.customer_code,
            row.closed_on,
            format_money(row.billed_cents),
            format_money(row.parts_cost_cents),
            format_money(row.loss_cents),
        ),
        "no job lost money in the window",
        totals={
            "jobs": len(report.rows),
            "billed_cents": report.billed_cents,
            "lost_cents": report.lost_cents,
        },
        summary=(
            f"{len(report.rows)} jobs lost {format_money(report.lost_cents)}"
            f" on {format_money(report.billed_cents)} billed since {report.since}"
        ),
    )
    return 0


@group.command("supplier-score")
@window_options(180, help_text="How far back to read the orders and the deliveries.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the suppliers by how often they deliver inside their promise.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the buying under the month it was ordered.",
)
@click.pass_obj
def show_supplier_score(
    context: CliContext, days: int, until: str | None, by_band: bool, by_month: bool
) -> int:
    """What each supplier costs, and whether they keep the days they promise."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = supplier_scores(store, window=span)
    if by_month:
        months = supplier_scores_by_month(store, window=span)
        emit_report(
            context,
            months,
            ("MONTH", "ORDERS", "ORDERED", "ARRIVED", "AVERAGE", "ON TIME"),
            lambda row: (
                row.month,
                str(row.orders),
                format_money(row.ordered_cents),
                str(row.arrived),
                f"{row.average_days}d",
                f"{row.on_time_bp / 100:.0f}%",
            ),
            "nothing has been ordered in the window",
            totals={
                "months": len(months),
                "orders": sum(row.orders for row in months),
                "ordered_cents": sum(row.ordered_cents for row in months),
                "since": report.since,
            },
            summary=(
                f"{format_money(sum(row.ordered_cents for row in months))} ordered across"
                f" {len(months)} months since {report.since}"
            ),
        )
        return 0
    if by_band:
        bands = supplier_scores_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "SUPPLIERS", "ORDERS", "ORDERED", "WORST"),
            lambda row: (
                row.band,
                str(row.suppliers),
                str(row.orders),
                format_money(row.ordered_cents),
                f"{row.worst_days} days",
            ),
            "no supplier had business in the window",
            totals={
                "bands": len(bands),
                "suppliers": len(report.rows),
                "ordered_cents": sum(row.ordered_cents for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} suppliers in {len(bands)} bands,"
                f" {format_money(sum(row.ordered_cents for row in report.rows))} ordered"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("SUPPLIER", "ORDERS", "ORDERED", "ARRIVED", "PROMISED", "AVERAGE", "ON TIME", "OPEN"),
        lambda row: (
            row.code,
            str(row.orders),
            format_money(row.ordered_cents),
            str(row.arrived),
            f"{row.promised_days}d",
            f"{row.average_days}d",
            "-" if row.arrived == 0 else f"{row.on_time_bp / 100:.0f}%",
            str(row.open_orders),
        ),
        "no supplier saw business in this window",
        totals={
            "suppliers": len(report.rows),
            "ordered_cents": report.ordered_cents,
            "arrived": report.arrived,
            "on_time": report.on_time,
            "on_time_bp": report.on_time_bp,
        },
        summary=(
            f"{len(report.rows)} suppliers took {format_money(report.ordered_cents)} since"
            f" {report.since}; {report.on_time} of {report.arrived} deliveries arrived on time"
        ),
    )
    return 0


def _unbilled_by_customer(context: CliContext, report: UnbilledReport) -> None:
    """Print the missing bills gathered by customer, the largest first."""
    groups = report.by_customer()
    emit_report(
        context,
        groups,
        ("CUSTOMER", "JOBS", "OLDEST", "LABOUR", "PARTS SALE", "AT STAKE"),
        lambda row: (
            row.customer_code,
            str(row.jobs),
            row.oldest_closed_on,
            format_money(row.labour_value_cents),
            format_money(row.parts_cost_cents),
            format_money(row.at_stake_cents),
        ),
        "every closed job has been billed",
        totals={
            "customers": len(groups),
            "jobs": len(report.rows),
            "labour_value_cents": sum(row.labour_value_cents for row in report.rows),
            "parts_cost_cents": sum(row.parts_cost_cents for row in report.rows),
            "at_stake_cents": report.at_stake_cents,
        },
        summary=(
            f"{len(report.rows)} closed jobs were never billed since {report.since},"
            f" worth {format_money(report.at_stake_cents)}, across {len(groups)} customers"
        ),
    )
