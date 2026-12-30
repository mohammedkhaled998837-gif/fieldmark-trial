"""Commands about work that held: what was closed and what had to come back."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options, windowed
from fieldmark.domain.reporting import fix_report, fixes_by_band
from fieldmark.domain.reporting.first_time_fix import first_time_fix
from fieldmark.domain.reporting.fixes import fixes_by_month


@group.command("fixes")
@window_options(90, help_text="How far back to count.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the technicians by the share of their closures that held.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the closures under the month the job was closed.",
)
@click.pass_obj
def show_fixes(
    context: CliContext, days: int, until: str | None, by_band: bool, by_month: bool
) -> int:
    """Closed jobs that stayed closed, per technician."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=fix_report)
    if by_month:
        months = fixes_by_month(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            months,
            ("MONTH", "CLOSED", "REOPENED", "STUCK"),
            lambda row: (
                row.month,
                str(row.closed),
                str(row.reopened),
                f"{row.stuck_bp / 100:.0f}%",
            ),
            "no job was closed in the window",
            totals={
                "months": len(months),
                "closed": sum(row.closed for row in months),
                "reopened": sum(row.reopened for row in months),
                "since": report.since,
            },
            summary=(
                f"{sum(row.closed for row in months)} closures across {len(months)} months"
                f" since {report.since}"
            ),
        )
        return 0
    if by_band:
        bands = fixes_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PEOPLE", "CLOSED", "REOPENED", "STUCK"),
            lambda row: (
                row.band,
                str(row.people),
                str(row.closed),
                str(row.reopened),
                f"{row.stuck_bp / 100:.1f}%",
            ),
            "no jobs were closed in the window",
            totals={
                "bands": len(bands),
                "closed": report.closed,
                "reopened": report.reopened,
                "stuck_bp": report.stuck_bp,
            },
            summary=(
                f"{report.closed} closures in {len(bands)} bands, {report.reopened} came back"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "CLOSED", "REOPENED", "STUCK"),
        lambda row: (
            row.code,
            row.name,
            str(row.closed),
            str(row.reopened),
            f"{row.stuck_bp / 100:.1f}%",
        ),
        "nothing closed in the window",
        totals={
            "closed": report.closed,
            "reopened": report.reopened,
            "stuck_bp": report.stuck_bp,
            "since": report.since,
        },
        summary=(
            f"{report.closed} closed since {report.since}, {report.reopened} came back,"
            f" {report.stuck_bp / 100:.1f}% stuck"
        ),
    )
    return 0


@group.command("first-time-fix")
@window_options(180, help_text="How far back to count the closures.")
@click.pass_obj
def show_first_time_fix(context: CliContext, days: int, until: str | None) -> int:
    """Of the jobs each technician closed, how many had to be attended again."""
    report = first_time_fix(context.store(), days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "CLOSED", "CAME BACK", "FIRST TIME"),
        lambda row: (
            row.code,
            row.name,
            str(row.jobs),
            str(row.came_back),
            f"{row.first_time_bp / 100:.0f}%",
        ),
        "no job was closed in the window",
        totals={
            "technicians": len(report.rows),
            "jobs": report.jobs,
            "came_back": report.came_back,
            "first_time_bp": report.first_time_bp,
            "since": report.since,
        },
        summary=(
            f"{report.jobs} closures since {report.since},"
            f" {report.first_time_bp / 100:.0f}% needed no second visit"
        ),
    )
    return 0
