"""Commands about time: what the team spent, and how fast it answered."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record, emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import minutes as _minutes
from fieldmark.cli.report.helpers import parse_day, window_options, windowed
from fieldmark.cli.resolve import technician as resolve_technician
from fieldmark.domain.reporting import response_by_band, response_report, utilisation
from fieldmark.domain.reporting.response import response_by_customer


@group.command("utilisation")
@click.option("--technician", "technician_reference", required=True, help="Technician code or ID.")
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=30,
    show_default=True,
    help="How many days back to measure.",
)
@click.pass_obj
def show_utilisation(context: CliContext, technician_reference: str, days: int) -> int:
    """How much of a technician's capacity the book used."""
    store = context.store()
    technician = resolve_technician(store, technician_reference)
    measured = utilisation(store, technician.id, days=days)
    sentence = (
        f"{measured.code}: {measured.booked_minutes} of {measured.capacity_minutes} minutes"
        f" booked over {measured.days} days ({measured.booked_share:.0%})"
    )
    emit_record(
        context,
        data={
            "technician": measured.code,
            "days": measured.days,
            "capacity_minutes": measured.capacity_minutes,
            "booked_minutes": measured.booked_minutes,
            "billable_minutes": measured.billable_minutes,
            "jobs": measured.jobs,
            "booked_share": round(measured.booked_share, 4),
            "billable_share": round(measured.billable_share, 4),
        },
        sentence=sentence,
    )
    return 0


@group.command("response")
@window_options(30, help_text="How far back to count.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the priorities by how often their promise was missed.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the answering speed under the account that rang.",
)
@click.pass_obj
def show_response(
    context: CliContext, days: int, until: str | None, by_band: bool, by_customer: bool
) -> int:
    """How fast each priority was answered, against the promise it carried."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=response_report)
    if by_customer:
        accounts = response_by_customer(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "JOBS", "ANSWERED", "AVERAGE", "PROMISED", "LATE"),
            lambda row: (
                row.customer_code,
                str(row.jobs),
                str(row.answered),
                f"{row.average_minutes}m",
                f"{row.promised_minutes}m",
                str(row.late),
            ),
            "nothing was reported in the window",
            totals={
                "customers": len(accounts),
                "jobs": sum(row.jobs for row in accounts),
                "late": sum(row.late for row in accounts),
                "since": report.since,
            },
            summary=(
                f"{sum(row.jobs for row in accounts)} jobs across {len(accounts)} accounts since"
                f" {report.since}, {sum(row.late for row in accounts)} answered late"
            ),
        )
        return 0
    if by_band:
        bands = response_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PRIORITIES", "JOBS", "ANSWERED", "LATE"),
            lambda row: (
                row.band,
                str(row.priorities),
                str(row.jobs),
                str(row.answered),
                str(row.late),
            ),
            "no work reported in the window",
            totals={
                "bands": len(bands),
                "jobs": sum(row.jobs for row in report.rows),
                "late": sum(row.late for row in report.rows),
            },
            summary=(
                f"{sum(row.jobs for row in report.rows)} jobs in {len(bands)} bands,"
                f" {sum(row.late for row in report.rows)} answered late"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("PRIORITY", "JOBS", "ANSWERED", "AVERAGE", "PROMISED", "LATE"),
        lambda row: (
            row.priority,
            str(row.jobs),
            str(row.answered),
            _minutes(row.average_minutes),
            _minutes(row.promised_minutes),
            str(row.late),
        ),
        "no work reported in the window",
        totals={"late": report.late, "since": report.since},
        summary=f"{report.late} late since {report.since}",
    )
    return 0
