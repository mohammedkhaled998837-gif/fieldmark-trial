"""Commands about how the work is shaped: the days, the mix, the margin on a job."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    days_by_band,
    job_mix,
    technician_days,
)
from fieldmark.domain.reporting.job_mix import (
    job_mix_by_customer,
    job_mix_by_month,
    job_mix_by_priority,
)
from fieldmark.domain.reporting.technician_days import days_by_month
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("technician-days")
@window_options(30, help_text="How far back to count the days worked.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the technicians by how full their average day was.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the working days under the month they fell in.",
)
@click.pass_obj
def show_technician_days(
    context: CliContext, days: int, until: str | None, by_band: bool, by_month: bool
) -> int:
    """How many days each technician worked, and what each day carried."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = technician_days(store, window=span)
    if by_month:
        months = days_by_month(store, window=span)
        emit_report(
            context,
            months,
            ("MONTH", "DAYS", "VISITS", "JOBS", "HOURS"),
            lambda row: (
                row.month,
                str(row.days),
                str(row.visits),
                str(row.jobs),
                f"{row.minutes // 60}h",
            ),
            "no days were worked in the window",
            totals={
                "months": len(months),
                "days": sum(row.days for row in months),
                "minutes": report.minutes,
                "since": report.since,
            },
            summary=(
                f"{sum(row.days for row in months)} days across {len(months)} months"
                f" since {report.since}"
            ),
        )
        return 0
    if by_band:
        bands = days_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PEOPLE", "DAYS", "HOURS", "VISITS"),
            lambda row: (
                row.band,
                str(row.technicians),
                str(row.days),
                f"{row.minutes // 60}h",
                str(row.visits),
            ),
            "no days were worked in the window",
            totals={
                "bands": len(bands),
                "technicians": len(report.rows),
                "days": sum(row.days for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} technicians in {len(bands)} bands,"
                f" {sum(row.days for row in report.rows)} days worked"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "DAYS", "VISITS", "JOBS", "HOURS", "PER DAY", "VISITS/DAY"),
        lambda row: (
            row.code,
            row.name,
            str(row.days),
            str(row.visits),
            str(row.jobs),
            f"{row.minutes // 60}:{row.minutes % 60:02d}",
            f"{row.minutes_per_day // 60}:{row.minutes_per_day % 60:02d}",
            f"{row.visits_per_day / 10:.1f}",
        ),
        "nobody booked time in this window",
        totals={
            "technicians": len(report.rows),
            "worked_days": report.worked_days,
            "minutes": report.minutes,
            "busiest_days": report.busiest,
        },
        summary=(
            f"{len(report.rows)} technicians worked {report.worked_days} days between"
            f" {report.since} and {report.until}, {report.minutes // 60} hours in all"
        ),
    )
    return 0


def _mix_by_customer(context: CliContext, store: object, span: object) -> None:
    """The same closed jobs, gathered under the account that paid for them."""
    gathered = job_mix_by_customer(store, window=span)  # type: ignore[arg-type]
    billed = sum(row.billed_cents for row in gathered)
    margin = sum(row.margin_cents for row in gathered)
    emit_report(
        context,
        gathered,
        ("CUSTOMER", "JOBS", "PARTS", "LABOUR", "BILLED", "MARGIN", "EACH"),
        lambda row: (
            row.customer_code,
            str(row.jobs),
            format_money(row.parts_cost_cents),
            format_money(row.labour_value_cents),
            format_money(row.billed_cents),
            format_money(row.margin_cents),
            format_money(row.average_margin_cents),
        ),
        "no job was closed in this window",
        totals={
            "customers": len(gathered),
            "jobs": sum(row.jobs for row in gathered),
            "billed_cents": billed,
            "margin_cents": margin,
            "margin_bp": 0 if billed == 0 else round(10_000 * margin / billed),
        },
        summary=(
            f"{sum(row.jobs for row in gathered)} closed jobs across"
            f" {len(gathered)} accounts billed {format_money(billed)} and left"
            f" {format_money(margin)}"
        ),
    )


@group.command("job-mix")
@window_options(90, help_text="How far back to take the closed jobs.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the closed jobs under the account that paid for them.",
)
@click.option(
    "--by-priority",
    "by_priority",
    is_flag=True,
    help="Gather the closed jobs under the promise each one carried.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the closed jobs under the month they closed.",
)
@click.pass_obj
def show_job_mix(
    context: CliContext,
    days: int,
    until: str | None,
    by_customer: bool,
    by_priority: bool,
    by_month: bool,
) -> int:
    """What each kind of job leaves, after the parts and the hours."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    if by_month:
        months = job_mix_by_month(store, window=span)
        billed = sum(row.billed_cents for row in months)
        margin = sum(row.margin_cents for row in months)
        emit_report(
            context,
            months,
            ("MONTH", "JOBS", "PARTS", "LABOUR", "BILLED", "MARGIN", "EACH"),
            lambda row: (
                row.month,
                str(row.jobs),
                format_money(row.parts_cost_cents),
                format_money(row.labour_value_cents),
                format_money(row.billed_cents),
                format_money(row.margin_cents),
                format_money(row.average_margin_cents),
            ),
            "no job was closed in this window",
            totals={
                "months": len(months),
                "jobs": sum(row.jobs for row in months),
                "billed_cents": billed,
                "margin_cents": margin,
            },
            summary=(
                f"{sum(row.jobs for row in months)} jobs closed across {len(months)} months,"
                f" {format_money(margin)} left"
            ),
        )
        return 0
    if by_priority:
        report = job_mix(store, window=span)
        lines = job_mix_by_priority(report)
        billed = sum(row.billed_cents for row in lines)
        margin = sum(row.margin_cents for row in lines)
        emit_report(
            context,
            lines,
            ("PRIORITY", "JOBS", "PARTS", "LABOUR", "BILLED", "MARGIN", "EACH"),
            lambda row: (
                row.priority,
                str(row.jobs),
                format_money(row.parts_cost_cents),
                format_money(row.labour_value_cents),
                format_money(row.billed_cents),
                format_money(row.margin_cents),
                format_money(row.average_margin_cents),
            ),
            "no job was closed in this window",
            totals={
                "priorities": len(lines),
                "jobs": report.jobs,
                "billed_cents": billed,
                "margin_cents": margin,
                "margin_bp": 0 if billed == 0 else round(10_000 * margin / billed),
            },
            summary=(
                f"{report.jobs} closed jobs across {len(lines)} priorities billed"
                f" {format_money(billed)} and left {format_money(margin)}"
            ),
        )
        return 0
    if by_customer:
        _mix_by_customer(context, store, span)
        return 0
    report = job_mix(store, window=span)
    emit_report(
        context,
        report.rows,
        ("KIND", "PRIORITY", "JOBS", "PARTS", "LABOUR", "BILLED", "MARGIN", "EACH"),
        lambda row: (
            row.kind,
            row.priority,
            str(row.jobs),
            format_money(row.parts_cost_cents),
            format_money(row.labour_value_cents),
            format_money(row.billed_cents),
            format_money(row.margin_cents),
            format_money(row.average_margin_cents),
        ),
        "no job was closed in this window",
        totals={
            "groups": len(report.rows),
            "jobs": report.jobs,
            "billed_cents": report.billed_cents,
            "margin_cents": report.margin_cents,
            "margin_bp": report.margin_bp,
        },
        summary=(
            f"{report.jobs} closed jobs since {report.since} billed"
            f" {format_money(report.billed_cents)} and left"
            f" {format_money(report.margin_cents)} ({report.margin_bp / 100:.0f}%)"
        ),
    )
    return 0
