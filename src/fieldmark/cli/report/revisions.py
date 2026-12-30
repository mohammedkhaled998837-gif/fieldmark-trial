"""Commands about quotes that came back revised."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.domain.reporting import revision_report, revisions_by_status
from fieldmark.domain.reporting.revisions import revisions_by_band
from fieldmark.money import format_money


@group.command("revisions")
@click.option(
    "--by-status",
    "by_status",
    is_flag=True,
    help="Gather the revisions under the state the new version is in.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the revisions by how far the price moved.",
)
@click.pass_obj
def show_revisions(context: CliContext, by_status: bool, by_band: bool) -> int:
    """Quotes that replaced an earlier version, and how the price moved."""
    report = revision_report(context.store())
    if by_band:
        bands = revisions_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "QUOTES", "WAS", "NOW", "CHANGE"),
            lambda row: (
                row.band,
                str(row.quotes),
                format_money(row.original_cents),
                format_money(row.revised_cents),
                format_money(row.change_cents),
            ),
            "no quote has been revised yet",
            totals={
                "bands": len(bands),
                "revisions": len(report.rows),
                "change_cents": report.change_cents,
            },
            summary=(
                f"{len(report.rows)} revisions in {len(bands)} bands,"
                f" {format_money(report.change_cents)} moved"
            ),
        )
        return 0
    if by_status:
        states = revisions_by_status(report)
        emit_report(
            context,
            states,
            ("STATE", "QUOTES", "WAS", "NOW", "CHANGE"),
            lambda row: (
                row.status,
                str(row.quotes),
                format_money(row.original_cents),
                format_money(row.revised_cents),
                format_money(row.change_cents),
            ),
            "no quote has been revised yet",
            totals={
                "states": len(states),
                "revisions": len(report.rows),
                "change_cents": report.change_cents,
            },
            summary=(
                f"{len(report.rows)} revisions over {len(states)} states,"
                f" {format_money(report.change_cents)} moved"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("REPLACED", "REVISED", "WAS", "NOW", "CHANGE", "STATE"),
        lambda row: (
            row.original_number,
            row.revised_number,
            format_money(row.original_cents),
            format_money(row.revised_cents),
            format_money(row.change_cents),
            row.revised_status,
        ),
        "no quote has been revised yet",
        totals={
            "revisions": len(report.rows),
            "original_cents": report.original_cents,
            "revised_cents": report.revised_cents,
        },
        summary=(
            f"{len(report.rows)} revisions,"
            f" {format_money(report.original_cents)} became {format_money(report.revised_cents)}"
        ),
    )
    return 0
