"""Commands about the day in front of the desk: dispatch, renewals, trouble."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_json, emit_report, emit_table, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import day as _day
from fieldmark.cli.report.helpers import minutes as _minutes
from fieldmark.db.store import Store
from fieldmark.domain.reporting import (
    dispatch_board,
    trouble_assets,
    trouble_by_site,
)
from fieldmark.domain.reporting.dispatch import (
    DispatchBoard,
    capacity_by_skill,
    waiting_by_priority,
)
from fieldmark.domain.reporting.reliability import trouble_by_band, trouble_by_month
from fieldmark.domain.reporting.renewal_value import renewal_values
from fieldmark.errors import ValidationError
from fieldmark.money import format_money


def _waiting_by_priority(context: CliContext, board: DispatchBoard) -> None:
    """The waiting jobs, counted under the promise each one carries."""
    rows = waiting_by_priority(board)
    emit_report(
        context,
        rows,
        ("PRIORITY", "JOBS", "LATE", "OLDEST", "NEXT DUE"),
        lambda row: (
            row.priority,
            str(row.jobs),
            str(row.overdue),
            _minutes(row.oldest_hours * 60),
            row.next_due_at or "-",
        ),
        "nothing waiting",
        totals={
            "levels": len(rows),
            "jobs": sum(row.jobs for row in rows),
            "overdue": sum(row.overdue for row in rows),
            "day": board.day,
        },
        summary=(
            f"{sum(row.jobs for row in rows)} waiting on {board.day} across"
            f" {len(rows)} levels, {sum(row.overdue for row in rows)} late"
        ),
    )


@group.command("dispatch")
@click.option("--on", "on_date", default=None, help="Day to plan, as YYYY-MM-DD. Default today.")
@click.option("--skill", default=None, help="Only people who hold this skill.")
@click.option("--level", type=int, default=None, help="Lowest skill level that counts, 1 to 5.")
@click.option(
    "--by-priority",
    "by_priority",
    is_flag=True,
    help="Gather the waiting jobs under the promise they carry.",
)
@click.option(
    "--by-skill",
    "by_skill",
    is_flag=True,
    help="Gather the day's room under the skill it takes to use it.",
)
@click.pass_obj
def show_dispatch(
    context: CliContext,
    on_date: str | None,
    skill: str | None,
    level: int | None,
    by_priority: bool,
    by_skill: bool,
) -> int:
    """Who has room today, and which jobs are still nobody's."""
    store = context.store()
    day = _day(store, on_date)
    board = dispatch_board(store, day, skill=skill, level=level)
    if by_skill:
        skills = capacity_by_skill(store, board)
        emit_report(
            context,
            skills,
            ("SKILL", "PEOPLE", "BOOKED", "FREE"),
            lambda row: (
                row.skill,
                str(row.people),
                _minutes(row.booked_minutes),
                _minutes(row.free_minutes),
            ),
            "nobody is on the rota that day",
            totals={
                "skills": len(skills),
                "people": len(board.loads),
                "free_minutes": board.free_minutes,
                "day": board.day,
            },
            summary=(
                f"{len(skills)} skills across {len(board.loads)} people on {board.day},"
                f" {_minutes(board.free_minutes)} free in all"
            ),
        )
        return 0
    if by_priority:
        _waiting_by_priority(context, board)
        return 0
    if context.json_output:
        emit_json({"ok": True, "data": asdict(board)})
        return 0
    emit_text(context, f"board for {board.day}")
    emit_table(
        context,
        board.loads,
        ("TECHNICIAN", "NAME", "VISITS", "BOOKED", "FREE"),
        lambda load: (
            load.code,
            load.name,
            str(load.visits),
            _minutes(load.booked_minutes),
            _minutes(load.free_minutes),
        ),
        "no active technician",
    )
    emit_table(
        context,
        board.waiting,
        ("JOB", "PRIORITY", "AGE", "RESPONSE DUE", ""),
        lambda job: (
            job.code,
            job.priority,
            _minutes(job.age_hours * 60),
            job.response_due_at or "-",
            "late" if job.overdue else "",
        ),
        "nothing waiting",
    )
    emit_text(context, f"free today {_minutes(board.free_minutes)}, late {board.overdue}")
    return 0


def _trouble_by_month(context: CliContext, store: Store, days: int) -> None:
    """Print the corrective work under the month it was reported, newest first."""
    months = trouble_by_month(store, days=days)
    emit_report(
        context,
        months,
        ("MONTH", "VISITS", "MACHINES", "LABOUR", "COST"),
        lambda row: (
            row.month,
            str(row.visits),
            str(row.machines),
            f"{row.labour_minutes // 60}:{row.labour_minutes % 60:02d}",
            format_money(row.labour_cents),
        ),
        "nothing has broken in the window",
        totals={
            "months": len(months),
            "visits": sum(row.visits for row in months),
            "labour_cents": sum(row.labour_cents for row in months),
        },
        summary=(
            f"{sum(row.visits for row in months)} corrective visits across"
            f" {len(months)} months, {format_money(sum(row.labour_cents for row in months))}"
        ),
    )


@group.command("trouble")
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to count.",
)
@click.option(
    "--minimum",
    type=int,
    default=2,
    show_default=True,
    help="Corrective visits before an asset counts as a pattern.",
)
@click.option(
    "--by-site",
    "by_site",
    is_flag=True,
    help="Gather the repeat offenders under the site they stand on.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the repeat offenders by how often they came back.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the corrective work under the month it was reported.",
)
@click.pass_obj
def show_trouble(
    context: CliContext,
    days: int,
    minimum: int,
    by_site: bool,
    by_band: bool,
    by_month: bool,
) -> int:
    """Equipment that keeps breaking, and what patching it has cost."""
    if by_month:
        _trouble_by_month(context, context.store(), days)
        return 0
    try:
        listing = trouble_assets(context.store(), days=days, minimum=minimum)
    except ValueError as error:
        raise ValidationError(str(error), field="days", value=days) from error
    if by_band:
        bands = trouble_by_band(listing)
        emit_report(
            context,
            bands,
            ("BAND", "MACHINES", "JOBS", "OPEN", "LABOUR"),
            lambda row: (
                row.band,
                str(row.assets),
                str(row.jobs),
                str(row.open_jobs),
                format_money(row.labour_cents),
            ),
            "nothing has broken twice in the window",
            totals={
                "bands": len(bands),
                "assets": len(listing.assets),
                "labour_cents": listing.labour_cents,
            },
            summary=(
                f"{len(listing.assets)} machines in {len(bands)} bands,"
                f" {format_money(listing.labour_cents)} spent patching them"
            ),
        )
        return 0
    if by_site:
        sites = trouble_by_site(listing)
        emit_report(
            context,
            sites,
            ("SITE", "ASSETS", "JOBS", "OPEN", "COST"),
            lambda row: (
                row.site_code,
                str(row.assets),
                str(row.jobs),
                str(row.open_jobs),
                format_money(row.labour_cents),
            ),
            "no repeat offenders in the window",
            totals={
                "sites": len(sites),
                "assets": len(listing.assets),
                "labour_cents": listing.labour_cents,
            },
            summary=(
                f"{len(listing.assets)} machines across {len(sites)} sites,"
                f" {format_money(listing.labour_cents)} spent patching them"
            ),
        )
        return 0
    emit_report(
        context,
        listing.assets,
        ("ASSET", "NAME", "JOBS", "OPEN", "LABOUR", "COST", "LAST"),
        lambda row: (
            row.code,
            row.name,
            str(row.jobs),
            str(row.open_jobs),
            _minutes(row.labour_minutes),
            format_money(row.labour_cents),
            row.last_reported_on,
        ),
        "no repeat offenders in the window",
        totals={
            "assets": len(listing.assets),
            "labour_cents": listing.labour_cents,
            "since": listing.since,
        },
        summary=(
            f"{len(listing.assets)} assets since {listing.since},"
            f" labour {format_money(listing.labour_cents)}"
        ),
    )
    return 0


@group.command("renewal-value")
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=60,
    show_default=True,
    help="How far ahead to look for contract ends.",
)
@click.option("--as-of", "as_of", default=None, help="Day to measure from, YYYY-MM-DD.")
@click.pass_obj
def show_renewal_value(context: CliContext, days: int, as_of: str | None) -> int:
    """What the contracts ending soon billed over the last year, worth most first."""
    store = context.store()
    report = renewal_values(store, days=days, as_of=_day(store, as_of) if as_of else None)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "ENDS", "DAYS LEFT", "BILLED", "FEE", "WORK"),
        lambda row: (
            row.code,
            row.customer_code,
            row.ends_on,
            str(row.days_left),
            format_money(row.billed_cents),
            format_money(row.fee_cents),
            format_money(row.work_cents),
        ),
        "no contract ends in that window",
        totals={
            "contracts": len(report.rows),
            "billed_cents": report.billed_cents,
            "fee_cents": report.fee_cents,
            "as_of": report.as_of,
        },
        summary=(
            f"{len(report.rows)} contracts ending soon billed"
            f" {format_money(report.billed_cents)} over the last year"
        ),
    )
    return 0
