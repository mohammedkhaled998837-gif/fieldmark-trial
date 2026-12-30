"""Commands about the maintenance plan: what fell due and what got done."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import window_options, windowed
from fieldmark.domain.reporting import plan_by_band, plan_report
from fieldmark.domain.reporting.plan import plan_by_customer


def _share(basis_points: int) -> str:
    """A share in basis points written the way a person reads a percentage."""
    return f"{basis_points / 100:.1f}%"


@group.command("plan")
@window_options(90, help_text="How far back to look.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the contracts by how well their visits were kept.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the planned visits under the account that signed for them.",
)
@click.pass_obj
def show_plan(
    context: CliContext, days: int, until: str | None, by_band: bool, by_customer: bool
) -> int:
    """Planned maintenance that fell due, and how much of it was closed."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=plan_report)
    if by_customer:
        accounts = plan_by_customer(store, report)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "CONTRACTS", "DUE", "DONE", "OVERDUE", "ADHERENCE"),
            lambda row: (
                row.customer_code,
                str(row.contracts),
                str(row.due),
                str(row.done),
                str(row.overdue),
                _share(row.adherence_bp),
            ),
            "no planned visits in the window",
            totals={
                "accounts": len(accounts),
                "due": report.due,
                "overdue": report.overdue,
                "adherence_bp": report.adherence_bp,
            },
            summary=(
                f"{sum(row.done for row in report.rows)} of {report.due} planned"
                f" visits closed across {len(accounts)} accounts since {report.since}"
            ),
        )
        return 0
    if by_band:
        bands = plan_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "CONTRACTS", "DUE", "DONE", "OVERDUE", "ADHERENCE"),
            lambda row: (
                row.band,
                str(row.contracts),
                str(row.due),
                str(row.done),
                str(row.overdue),
                _share(row.adherence_bp),
            ),
            "no planned visits in the window",
            totals={
                "due": report.due,
                "overdue": report.overdue,
                "adherence_bp": report.adherence_bp,
                "since": report.since,
            },
            summary=(
                f"{len(bands)} bands over {len(report.rows)} contracts,"
                f" adherence {_share(report.adherence_bp)}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "DUE", "DONE", "OPEN", "OVERDUE", "ADHERENCE"),
        lambda row: (
            row.code,
            str(row.due),
            str(row.done),
            str(row.open_jobs),
            str(row.overdue),
            _share(row.adherence_bp),
        ),
        "no planned visits in the window",
        totals={
            "due": report.due,
            "overdue": report.overdue,
            "adherence_bp": report.adherence_bp,
            "since": report.since,
        },
        summary=(
            f"{report.due} due since {report.since}, {report.overdue} overdue,"
            f" adherence {_share(report.adherence_bp)}"
        ),
    )
    return 0
