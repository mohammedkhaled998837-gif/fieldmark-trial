"""Commands about the second promise: whether the job was finished in time."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options, windowed
from fieldmark.domain.reporting import promise_report, promises_by_band
from fieldmark.domain.reporting.promises import promises_by_customer


@group.command("promises")
@window_options(30, help_text="How far back to count.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the priorities by how many of their promises were kept.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the promises under the account they were made to.",
)
@click.pass_obj
def show_promises(
    context: CliContext, days: int, until: str | None, by_band: bool, by_customer: bool
) -> int:
    """Resolution promises per priority: kept, missed and still at risk."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=promise_report)
    if by_customer:
        accounts = promises_by_customer(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "PROMISED", "KEPT", "MISSED", "AT RISK", "KEPT"),
            lambda row: (
                row.customer_code,
                str(row.promised),
                str(row.kept),
                str(row.missed),
                str(row.at_risk),
                f"{row.kept_bp / 100:.0f}%",
            ),
            "no promise was made in the window",
            totals={
                "customers": len(accounts),
                "promised": report.promised,
                "missed": report.missed,
                "at_risk": report.at_risk,
                "since": report.since,
            },
            summary=(
                f"{report.promised} promises across {len(accounts)} accounts since"
                f" {report.since}, {report.missed} missed"
            ),
        )
        return 0
    if by_band:
        bands = promises_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PRIORITIES", "PROMISED", "KEPT", "MISSED"),
            lambda row: (
                row.band,
                str(row.priorities),
                str(row.promised),
                str(row.kept),
                str(row.missed),
            ),
            "no promise was carried in the window",
            totals={
                "bands": len(bands),
                "promised": report.promised,
                "kept": sum(row.kept for row in report.rows),
            },
            summary=(
                f"{report.promised} promises in {len(bands)} bands,"
                f" {sum(row.kept for row in report.rows)} kept"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("PRIORITY", "PROMISED", "KEPT", "MISSED", "AT RISK", "KEPT %"),
        lambda row: (
            row.priority,
            str(row.promised),
            str(row.kept),
            str(row.missed),
            str(row.at_risk),
            f"{row.kept_bp / 100:.1f}%",
        ),
        "no resolution promises in the window",
        totals={
            "promised": report.promised,
            "missed": report.missed,
            "at_risk": report.at_risk,
            "kept_bp": report.kept_bp,
            "since": report.since,
        },
        summary=(
            f"{report.promised} promised since {report.since},"
            f" {report.missed} missed, {report.at_risk} at risk,"
            f" kept {report.kept_bp / 100:.1f}%"
        ),
    )
    return 0
