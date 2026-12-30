"""What the work cost: the hours, the room they filled and the parts they took."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import day, window_options
from fieldmark.domain.reporting.capacity import capacity_report
from fieldmark.domain.reporting.quote_margin import quote_margins
from fieldmark.domain.reporting.quote_speed import quote_speeds
from fieldmark.domain.reporting.technician_cost import technician_costs
from fieldmark.domain.reporting.technician_parts import technician_parts
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("quote-margin")
@window_options(365, help_text="Window to read the quotes raised and the work they opened.")
@click.pass_obj
def show_quote_margin(context: CliContext, days: int, until: str | None) -> int:
    """What the accepted quotes left once the work they opened was done."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = quote_margins(store, window=span)
    emit_report(
        context,
        report.rows,
        ("QUOTE", "CUSTOMER", "JOB", "QUOTED", "COST", "MARGIN", "SHARE"),
        lambda row: (
            row.number,
            row.customer_code,
            row.work_order_code,
            format_money(row.quoted_cents),
            format_money(row.cost_cents),
            format_money(row.margin_cents),
            f"{row.margin_bp / 100:.1f}%",
        ),
        "no accepted quote opened a job in the window",
        totals={
            "quotes": len(report.rows),
            "quoted_cents": report.quoted_cents,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{len(report.rows)} accepted quotes left"
            f" {format_money(report.margin_cents)} on {format_money(report.quoted_cents)}"
            f" of work since {report.since}"
        ),
    )
    return 0


@group.command("technician-cost")
@window_options(365, help_text="Window to read the hours booked and what they cost.")
@click.pass_obj
def show_technician_cost(context: CliContext, days: int, until: str | None) -> int:
    """What each technician's hours cost against what they billed, thinnest first."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = technician_costs(store, window=span)
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "HOURS", "COST", "BILLED", "MARGIN", "SHARE"),
        lambda row: (
            row.code,
            row.name,
            f"{row.minutes / 60:.1f}",
            format_money(row.cost_cents),
            format_money(row.billed_cents),
            format_money(row.margin_cents),
            f"{row.margin_bp / 100:.1f}%",
        ),
        "no hours were booked in the window",
        totals={
            "technicians": len(report.rows),
            "minutes": report.minutes,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{report.minutes // 60} hours cost {format_money(report.cost_cents)}"
            f" and billed {format_money(report.billed_cents)} since {report.since}"
        ),
    )
    return 0


@group.command("capacity")
@window_options(90, help_text="Window to read the room the team had and what filled it.")
@click.pass_obj
def show_capacity(context: CliContext, days: int, until: str | None) -> int:
    """How much of the team's paid-for time the book filled, the emptiest first."""
    report = capacity_report(
        context.store(), days=days, until=day(context.store(), until) if until else None
    )
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "DAYS", "ROOM", "BOOKED", "BILLABLE", "USED", "BILLED SHARE"),
        lambda row: (
            row.code,
            row.name,
            str(row.days),
            f"{row.room_minutes / 60:.0f}h",
            f"{row.booked_minutes / 60:.1f}h",
            f"{row.billable_minutes / 60:.1f}h",
            f"{row.used_bp / 100:.1f}%",
            f"{row.billable_bp / 100:.1f}%",
        ),
        "no technician is on the rota",
        totals={
            "technicians": len(report.rows),
            "room_minutes": report.room_minutes,
            "booked_minutes": report.booked_minutes,
            "since": report.since,
        },
        summary=(
            f"{report.booked_minutes // 60} hours booked into {report.room_minutes // 60}"
            f" hours of room since {report.since}"
        ),
    )
    return 0


@group.command("technician-parts")
@window_options(365, help_text="Window to read the jobs and the parts they took.")
@click.pass_obj
def show_technician_parts(context: CliContext, days: int, until: str | None) -> int:
    """What the parts on each technician's jobs cost, dearest per job first."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = technician_parts(store, window=span)
    emit_report(
        context,
        report.rows,
        ("TECHNICIAN", "NAME", "JOBS", "HOURS", "PARTS", "PER JOB"),
        lambda row: (
            row.code,
            row.name,
            str(row.jobs),
            f"{row.minutes / 60:.1f}",
            format_money(row.parts_cost_cents),
            format_money(row.parts_per_job_cents),
        ),
        "no job in the window took a part",
        totals={
            "technicians": len(report.rows),
            "jobs": report.jobs,
            "parts_cost_cents": report.parts_cost_cents,
            "since": report.since,
        },
        summary=(
            f"{report.jobs} jobs took {format_money(report.parts_cost_cents)} of parts"
            f" since {report.since}"
        ),
    )
    return 0


@group.command("quote-speed")
@window_options(365, help_text="Window to read the quotes raised and the answers they got.")
@click.pass_obj
def show_quote_speed(context: CliContext, days: int, until: str | None) -> int:
    """How long each account takes to answer a quote, the slowest first."""
    report = quote_speeds(
        context.store(), days=days, until=day(context.store(), until) if until else None
    )
    emit_report(
        context,
        report.rows,
        ("CUSTOMER", "NAME", "DECIDED", "WON", "WIN SHARE", "AVERAGE DAYS", "SLOWEST", "IN A WEEK"),
        lambda row: (
            row.code,
            row.name,
            str(row.decided),
            str(row.won),
            f"{row.win_bp / 100:.1f}%",
            str(row.average_days),
            str(row.slowest_days),
            str(row.within_week),
        ),
        "no quote was answered in the window",
        totals={
            "customers": len(report.rows),
            "decided": report.decided,
            "since": report.since,
        },
        summary=f"{report.decided} quotes answered since {report.since}",
    )
    return 0
