"""Commands about stock that went missing: what the counts found."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options, windowed
from fieldmark.domain.reporting import variance_by_location, variance_report
from fieldmark.domain.reporting.variance import (
    variance_by_month,
    variance_by_part,
    variance_by_reason,
)
from fieldmark.money import format_money


@group.command("variance")
@window_options(90, help_text="How far back to count.")
@click.option(
    "--by-location",
    "by_location",
    is_flag=True,
    help="Gather the adjustments under the place the count happened.",
)
@click.option(
    "--by-part",
    "by_part",
    is_flag=True,
    help="Gather the adjustments under the part that kept coming out wrong.",
)
@click.option(
    "--by-reason",
    "by_reason",
    is_flag=True,
    help="Gather the adjustments under the reason the counter wrote on them.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the adjustments under the month the count happened.",
)
@click.pass_obj
def show_variance(
    context: CliContext,
    days: int,
    until: str | None,
    by_location: bool,
    by_part: bool,
    by_reason: bool,
    by_month: bool,
) -> int:
    """Stock adjustments in the window, worst cost first."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=variance_report)
    if by_month:
        months = variance_by_month(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            months,
            ("MONTH", "COUNTS", "UNITS", "COST"),
            lambda row: (
                row.month,
                str(row.counts),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "no adjustments in the window",
            totals={
                "months": len(months),
                "counts": sum(row.counts for row in months),
                "units": report.units,
                "cost_cents": report.cost_cents,
                "since": report.since,
            },
            summary=(
                f"{format_money(report.cost_cents)} of adjustments across"
                f" {len(months)} months since {report.since}"
            ),
        )
        return 0
    if by_reason:
        reasons = variance_by_reason(store, days=days, until=parse_day(until) if until else None)
        emit_report(
            context,
            reasons,
            ("REASON", "COUNTS", "UNITS", "COST"),
            lambda row: (
                row.reason,
                str(row.counts),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "no adjustments in the window",
            totals={
                "reasons": len(reasons),
                "counts": sum(row.counts for row in reasons),
                "units": report.units,
                "cost_cents": report.cost_cents,
                "since": report.since,
            },
            summary=(
                f"{len(reasons)} reasons since {report.since},"
                f" {format_money(report.cost_cents)} between them"
            ),
        )
        return 0
    if by_part:
        parts = variance_by_part(report)
        emit_report(
            context,
            parts,
            ("SKU", "NAME", "PLACES", "COUNTS", "UNITS", "COST"),
            lambda row: (
                row.sku,
                row.name,
                str(row.places),
                str(row.counts),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "no adjustments in the window",
            totals={
                "parts": len(parts),
                "units": report.units,
                "cost_cents": report.cost_cents,
                "since": report.since,
            },
            summary=(
                f"{len(parts)} parts since {report.since},"
                f" {format_money(report.cost_cents)} between them"
            ),
        )
        return 0
    if by_location:
        places = variance_by_location(report)
        emit_report(
            context,
            places,
            ("PLACE", "LINES", "COUNTS", "UNITS", "COST"),
            lambda row: (
                row.location_code,
                str(row.lines),
                str(row.counts),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "no adjustments in the window",
            totals={
                "places": len(places),
                "units": report.units,
                "cost_cents": report.cost_cents,
                "since": report.since,
            },
            summary=(
                f"{len(places)} places since {report.since},"
                f" {format_money(report.cost_cents)} across them"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("SKU", "NAME", "PLACE", "COUNTS", "UNITS", "COST"),
        lambda row: (
            row.sku,
            row.name,
            row.location_code,
            str(row.counts),
            str(row.units),
            format_money(row.cost_cents),
        ),
        "no adjustments in the window",
        totals={
            "lines": len(report.rows),
            "units": report.units,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{len(report.rows)} lines since {report.since},"
            f" {report.units} units, {format_money(report.cost_cents)}"
        ),
    )
    return 0
