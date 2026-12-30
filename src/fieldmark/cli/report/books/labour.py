"""The labour pages: who worked, and when the hours could be billed."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import minutes as _minutes
from fieldmark.cli.report.helpers import parse_day, window_options, windowed
from fieldmark.domain.reporting import given_away, given_away_by_band
from fieldmark.domain.reporting.crew import (
    CrewReport,
    crew_by_band,
    crew_by_month,
    crew_by_skill,
    crew_report,
)
from fieldmark.domain.reporting.given_away import given_away_by_customer, given_away_by_month
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


def _crew_by_band(context: CliContext, report: CrewReport) -> None:
    """The same team, gathered by how much of their time could be billed."""
    bands = crew_by_band(report)
    emit_report(
        context,
        bands,
        ("BAND", "PEOPLE", "HOURS", "BILLABLE", "VALUE"),
        lambda row: (
            row.band,
            str(row.people),
            _minutes(row.minutes),
            _minutes(row.billable_minutes),
            format_money(row.value_cents),
        ),
        "no labour booked in the window",
        totals={
            "bands": len(bands),
            "people": sum(row.people for row in bands),
            "minutes": sum(row.minutes for row in bands),
            "value_cents": sum(row.value_cents for row in bands),
        },
        summary=(
            f"{sum(row.people for row in bands)} technicians in"
            f" {len(bands)} bands since {report.since}"
        ),
    )


@group.command("crew")
@window_options(30, help_text="How far back to count.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the technicians by the share of their time that could be billed.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the team's hours under the month they were booked.",
)
@click.option(
    "--by-skill",
    "by_skill",
    is_flag=True,
    help="Gather the booked hours under the skill it takes to do the work.",
)
@click.pass_obj
def show_crew(
    context: CliContext,
    days: int,
    until: str | None,
    by_band: bool,
    by_month: bool,
    by_skill: bool,
) -> int:
    """Labour booked per technician, busiest first."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=crew_report)
    if by_skill:
        skills = crew_by_skill(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            skills,
            ("SKILL", "PEOPLE", "VISITS", "HOURS", "BILLABLE", "VALUE"),
            lambda row: (
                row.skill,
                str(row.people),
                str(row.visits),
                _minutes(row.minutes),
                _minutes(row.billable_minutes),
                format_money(row.value_cents),
            ),
            "no labour booked in the window",
            totals={
                "skills": len(skills),
                "minutes": sum(row.minutes for row in skills),
                "value_cents": sum(row.value_cents for row in skills),
                "since": report.since,
            },
            summary=(
                f"{sum(row.minutes for row in skills) // 60}h across {len(skills)} skills"
                f" since {report.since}"
            ),
        )
        return 0
    if by_band:
        _crew_by_band(context, report)
        return 0
    if by_month:
        months = crew_by_month(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            months,
            ("MONTH", "VISITS", "JOBS", "HOURS", "BILLABLE", "SHARE", "VALUE"),
            lambda row: (
                row.month,
                str(row.visits),
                str(row.jobs),
                _minutes(row.minutes),
                _minutes(row.billable_minutes),
                f"{row.billable_bp / 100:.1f}%",
                format_money(row.value_cents),
            ),
            "no labour booked in the window",
            totals={
                "months": len(months),
                "minutes": report.minutes,
                "value_cents": report.value_cents,
                "since": report.since,
            },
            summary=(
                f"team {_minutes(report.minutes)} since {report.since},"
                f" spread over {len(months)} months"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "VISITS", "JOBS", "HOURS", "BILLABLE", "VALUE"),
        lambda row: (
            row.code,
            row.name,
            str(row.visits),
            str(row.jobs),
            _minutes(row.minutes),
            _minutes(row.billable_minutes),
            format_money(row.value_cents),
        ),
        "no labour booked in the window",
        totals={
            "minutes": report.minutes,
            "value_cents": report.value_cents,
            "since": report.since,
        },
        summary=(
            f"team {_minutes(report.minutes)} since {report.since},"
            f" worth {format_money(report.value_cents)}"
        ),
    )
    return 0


@group.command("given-away")
@window_options(90, help_text="How far back to read the unbillable time.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the technicians by the share of their time they gave away.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the time given away under the account it served.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the time given away under the month it was worked.",
)
@click.pass_obj
def show_given_away(
    context: CliContext,
    days: int,
    until: str | None,
    by_band: bool,
    by_customer: bool,
    by_month: bool,
) -> int:
    """Time that was worked and never billed, and what it was worth."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = given_away(store, window=span)
    if by_month:
        months = given_away_by_month(store, window=span)
        emit_report(
            context,
            months,
            ("MONTH", "HOURS", "GIVEN", "WORTH"),
            lambda row: (
                row.month,
                f"{row.minutes // 60}h",
                f"{row.given_minutes // 60}h",
                format_money(row.given_cents),
            ),
            "nobody gave time away in the window",
            totals={
                "months": len(months),
                "given_minutes": sum(row.given_minutes for row in months),
                "given_cents": sum(row.given_cents for row in months),
                "since": report.since,
            },
            summary=(
                f"{format_money(sum(row.given_cents for row in months))} given away"
                f" across {len(months)} months since {report.since}"
            ),
        )
        return 0
    if by_customer:
        accounts = given_away_by_customer(store, window=span)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "HOURS", "GIVEN", "WORTH"),
            lambda row: (
                row.customer_code,
                f"{row.minutes // 60}h",
                f"{row.given_minutes // 60}h",
                format_money(row.given_cents),
            ),
            "nobody gave time away in the window",
            totals={
                "accounts": len(accounts),
                "given_minutes": sum(row.given_minutes for row in accounts),
                "given_cents": sum(row.given_cents for row in accounts),
                "since": report.since,
            },
            summary=(
                f"{len(accounts)} accounts were given"
                f" {sum(row.given_minutes for row in accounts) // 60}h since {report.since}"
            ),
        )
        return 0
    if by_band:
        bands = given_away_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PEOPLE", "HOURS", "GIVEN", "WORTH"),
            lambda row: (
                row.band,
                str(row.people),
                f"{row.minutes // 60}h",
                f"{row.given_minutes // 60}h",
                format_money(row.given_cents),
            ),
            "no unbillable time in the window",
            totals={
                "bands": len(bands),
                "people": len(report.rows),
                "given_minutes": report.given_minutes,
                "given_cents": report.given_cents,
            },
            summary=(
                f"{report.given_minutes // 60}h given away across {len(report.rows)} people,"
                f" worth {format_money(report.given_cents)}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "VISITS", "HOURS", "GIVEN", "SHARE", "WORTH"),
        lambda row: (
            row.code,
            row.name,
            str(row.visits),
            f"{row.minutes // 60}:{row.minutes % 60:02d}",
            f"{row.given_minutes // 60}:{row.given_minutes % 60:02d}",
            f"{row.share_bp / 100:.0f}%",
            format_money(row.given_cents),
        ),
        "nobody gave time away in this window",
        totals={
            "technicians": len(report.rows),
            "given_minutes": report.given_minutes,
            "given_cents": report.given_cents,
            "share_bp": report.share_bp,
        },
        summary=(
            f"{report.given_minutes // 60} hours were given away since {report.since},"
            f" worth {format_money(report.given_cents)}"
        ),
    )
    return 0
