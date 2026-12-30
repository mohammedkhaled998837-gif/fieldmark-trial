"""Commands about the open book: how much is open, and how old it is."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import day as _day
from fieldmark.clock import parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting import backlog_by_priority, backlog_report
from fieldmark.domain.reporting.backlog import backlog_by_month, backlog_by_status


def _backlog_by_month(context: CliContext, store: Store, on_date: str | None) -> None:
    """The book under the month the work came in, newest month first."""
    moment = (
        None if on_date is None else parse_instant(f"{_day(store, on_date).isoformat()}T23:59:59Z")
    )
    months = backlog_by_month(store, as_of=moment)
    emit_report(
        context,
        months,
        ("MONTH", "JOBS", "STILL OPEN", "OLDEST", "URGENT"),
        lambda row: (
            row.month,
            str(row.jobs),
            str(row.open_jobs),
            str(row.oldest_days),
            str(row.critical),
        ),
        "no work has been opened yet",
        totals={
            "months": len(months),
            "jobs": sum(row.jobs for row in months),
            "open": sum(row.open_jobs for row in months),
        },
        summary=(
            f"{sum(row.jobs for row in months)} jobs opened over"
            f" {len(months)} months, {sum(row.open_jobs for row in months)} still open"
        ),
    )


@group.command("backlog")
@click.option("--on", "on_date", default=None, help="Day to measure from, YYYY-MM-DD.")
@click.option(
    "--by-priority",
    "by_priority",
    is_flag=True,
    help="Gather the open book under the priority each job carries.",
)
@click.option(
    "--by-status",
    "by_status",
    is_flag=True,
    help="Gather the open book under the state each job is sitting in.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the book under the month the work came in.",
)
@click.pass_obj
def show_backlog(
    context: CliContext,
    on_date: str | None,
    by_priority: bool,
    by_status: bool,
    by_month: bool,
) -> int:
    """Open work in age bands, with the oldest job in each."""
    store = context.store()
    if by_month:
        _backlog_by_month(context, store, on_date)
        return 0
    if by_status:
        moment = (
            None
            if on_date is None
            else parse_instant(f"{_day(store, on_date).isoformat()}T23:59:59Z")
        )
        states = backlog_by_status(store, as_of=moment)
        emit_report(
            context,
            states,
            ("STATE", "JOBS", "OLDEST", "DAYS", "URGENT"),
            lambda row: (
                row.status,
                str(row.jobs),
                row.oldest_code or "-",
                str(row.oldest_days),
                str(row.critical),
            ),
            "nothing is open",
            totals={
                "states": len(states),
                "jobs": sum(row.jobs for row in states),
                "oldest_days": max((row.oldest_days for row in states), default=0),
            },
            summary=(f"{sum(row.jobs for row in states)} open jobs across {len(states)} states"),
        )
        return 0
    if by_priority:
        moment = (
            None
            if on_date is None
            else parse_instant(f"{_day(store, on_date).isoformat()}T23:59:59Z")
        )
        levels = backlog_by_priority(store, as_of=moment)
        emit_report(
            context,
            levels,
            ("PRIORITY", "JOBS", "OLDEST", "DAYS"),
            lambda row: (
                row.priority,
                str(row.jobs),
                row.oldest_code or "-",
                str(row.oldest_days),
            ),
            "nothing is open",
            totals={
                "priorities": len(levels),
                "jobs": sum(row.jobs for row in levels),
            },
            summary=(f"{sum(row.jobs for row in levels)} open over {len(levels)} priorities"),
        )
        return 0
    report = (
        backlog_report(store)
        if on_date is None
        else backlog_report(
            store, as_of=parse_instant(f"{_day(store, on_date).isoformat()}T23:59:59Z")
        )
    )
    emit_report(
        context,
        report.bands,
        ("BAND", "JOBS", "CRITICAL", "OLDEST", "DAYS"),
        lambda band: (
            band.label,
            str(band.jobs),
            str(band.critical),
            band.oldest_code or "-",
            str(band.oldest_days),
        ),
        "nothing open",
        totals={
            "jobs": report.jobs,
            "oldest_days": report.oldest_days,
            "as_of": report.as_of,
        },
        summary=f"{report.jobs} open as of {report.as_of}, oldest {report.oldest_days}d",
    )
    return 0
