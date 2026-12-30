"""What the work itself costs and leaves, per job and per part."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    job_margin_by_technician,
    markup_by_band,
    parts_by_customer,
    parts_per_job,
)
from fieldmark.domain.reporting.job_margin import job_margin_by_band
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("parts-per-job")
@window_options(90, help_text="How far back to take the closed jobs.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the jobs by what the parts were marked up.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the jobs under the account that paid for them.",
)
@click.pass_obj
def show_parts_per_job(
    context: CliContext, days: int, until: str | None, by_band: bool, by_customer: bool
) -> int:
    """Which jobs the parts ate, and what share of the bill they were."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = parts_per_job(store, window=span)
    if by_customer:
        accounts = parts_by_customer(report.rows)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "JOBS", "PARTS COST", "CHARGED", "BILLED", "SHARE", "MARKUP"),
            lambda row: (
                row.customer_code,
                str(row.jobs),
                format_money(row.parts_cost_cents),
                format_money(row.parts_charged_cents),
                format_money(row.billed_cents),
                f"{row.parts_share_bp / 100:.1f}%",
                f"{row.markup_bp / 100:.1f}%",
            ),
            "no closed job used parts in the window",
            totals={
                "customers": len(accounts),
                "jobs": len(report.rows),
                "parts_cost_cents": report.parts_cost_cents,
                "parts_charged_cents": report.parts_charged_cents,
            },
            summary=(
                f"{len(report.rows)} jobs across {len(accounts)} accounts,"
                f" {format_money(report.parts_charged_cents)} of parts charged"
            ),
        )
        return 0
    if by_band:
        bands = markup_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "JOBS", "PARTS COST", "CHARGED", "BILLED"),
            lambda row: (
                row.band,
                str(row.jobs),
                format_money(row.parts_cost_cents),
                format_money(row.parts_charged_cents),
                format_money(row.billed_cents),
            ),
            "no closed job used parts in the window",
            totals={
                "bands": len(bands),
                "jobs": len(report.rows),
                "parts_cost_cents": report.parts_cost_cents,
                "parts_charged_cents": report.parts_charged_cents,
            },
            summary=(
                f"{len(report.rows)} jobs in {len(bands)} bands,"
                f" {format_money(report.parts_charged_cents)} of parts charged"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("JOB", "CUSTOMER", "CLOSED", "PARTS COST", "CHARGED", "BILLED", "SHARE", "MARKUP"),
        lambda row: (
            row.code,
            row.customer_code,
            row.closed_on,
            format_money(row.parts_cost_cents),
            format_money(row.parts_charged_cents),
            format_money(row.billed_cents),
            f"{row.parts_share_bp / 100:.0f}%",
            f"{row.markup_bp / 100:.0f}%",
        ),
        "no closed job used parts in this window",
        totals={
            "jobs": report.jobs,
            "parts_cost_cents": report.parts_cost_cents,
            "parts_charged_cents": report.parts_charged_cents,
            "markup_bp": report.markup_bp,
        },
        summary=(
            f"{report.jobs} closed jobs used {format_money(report.parts_cost_cents)} of parts"
            f" and charged {format_money(report.parts_charged_cents)} for them"
        ),
    )
    return 0


@group.command("job-margin")
@window_options(90, help_text="How far back to take the closed jobs.")
@click.option(
    "--by-technician",
    "by_technician",
    is_flag=True,
    help="Share each job's money across the people who booked time on it.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the technicians by the margin their work kept.",
)
@click.pass_obj
def show_job_margin(
    context: CliContext,
    days: int,
    until: str | None,
    by_technician: bool,
    by_band: bool,
) -> int:
    """What the work billed against what it cost, by kind or by technician."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    if not by_technician and not by_band:
        raise click.UsageError(
            "job-margin needs --by-technician or --by-band; report job-mix groups by kind"
        )
    report = job_margin_by_technician(store, window=span)
    if by_band:
        bands = job_margin_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PEOPLE", "JOBS", "BILLED", "MARGIN"),
            lambda row: (
                row.band,
                str(row.people),
                str(row.jobs),
                format_money(row.billed_cents),
                format_money(row.margin_cents),
            ),
            "nobody worked on closed work in this window",
            totals={
                "bands": len(bands),
                "technicians": len(report.rows),
                "billed_cents": report.billed_cents,
                "margin_cents": report.margin_cents,
                "margin_bp": report.margin_bp,
            },
            summary=(
                f"{len(report.rows)} technicians in {len(bands)} bands since"
                f" {report.since}, leaving {format_money(report.margin_cents)}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "JOBS", "HOURS", "LABOUR", "PARTS", "BILLED", "MARGIN", "OF BILLED"),
        lambda row: (
            row.code,
            row.name,
            str(row.jobs),
            f"{row.minutes // 60}:{row.minutes % 60:02d}",
            format_money(row.labour_value_cents),
            format_money(row.parts_cost_cents),
            format_money(row.billed_cents),
            format_money(row.margin_cents),
            f"{row.margin_bp / 100:.0f}%",
        ),
        "nobody worked on closed work in this window",
        totals={
            "technicians": len(report.rows),
            "billed_cents": report.billed_cents,
            "margin_cents": report.margin_cents,
            "margin_bp": report.margin_bp,
        },
        summary=(
            f"{len(report.rows)} technicians shared {format_money(report.billed_cents)} of"
            f" closed work since {report.since}, leaving"
            f" {format_money(report.margin_cents)} ({report.margin_bp / 100:.0f}%)"
        ),
    )
    return 0
