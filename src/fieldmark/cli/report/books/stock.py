"""Commands that answer the questions a service manager asks each month."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    shrinkage,
    stock_lines,
    stock_valuation,
    value_by_kind,
    write_offs_by_month,
    write_offs_by_part,
    write_offs_by_reason,
)
from fieldmark.domain.reporting.shrinkage import write_offs_by_location
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("stock-value")
@click.option("--location", default=None, help="One location, by code.")
@click.option("--parts", "by_part", is_flag=True, help="One line per part and shelf.")
@click.option(
    "--by-kind",
    "by_kind",
    is_flag=True,
    help="Gather the value by the kind of place that holds it.",
)
@click.pass_obj
def show_stock_value(
    context: CliContext, location: str | None, by_part: bool, by_kind: bool
) -> int:
    """What each stock location holds, at cost and at selling price."""
    if by_part:
        return _stock_by_part(context, location)
    valuation = stock_valuation(context.store())
    if by_kind:
        gathered = value_by_kind(valuation)
        emit_report(
            context,
            gathered,
            ("KIND", "PLACES", "LINES", "UNITS", "COST", "RETAIL"),
            lambda row: (
                row.kind,
                str(row.places),
                str(row.lines),
                str(row.quantity),
                format_money(row.cost_cents),
                format_money(row.retail_cents),
            ),
            "nothing is on the shelves",
            totals={
                "kinds": len(gathered),
                "places": len(valuation.rows),
                "cost_cents": valuation.cost_cents,
                "retail_cents": valuation.retail_cents,
            },
            summary=(
                f"{len(gathered)} kinds of place hold"
                f" {format_money(valuation.cost_cents)} of stock at cost"
            ),
        )
        return 0
    rows = [
        row for row in valuation.rows if location is None or row.code.upper() == location.upper()
    ]
    emit_report(
        context,
        rows,
        ("LOCATION", "NAME", "KIND", "LINES", "UNITS", "COST", "RETAIL"),
        lambda row: (
            row.code,
            row.name,
            row.kind,
            str(row.lines),
            str(row.quantity),
            format_money(row.cost_cents),
            format_money(row.retail_cents),
        ),
        "nothing in stock",
        totals={
            "cost_cents": sum(row.cost_cents for row in rows),
            "retail_cents": sum(row.retail_cents for row in rows),
        },
        summary=(
            f"cost {format_money(sum(row.cost_cents for row in rows))},"
            f" retail {format_money(sum(row.retail_cents for row in rows))}"
        ),
    )
    return 0


def _stock_by_part(context: CliContext, location: str | None) -> int:
    """The same money, seen as one line per part on one shelf."""
    lines = stock_lines(context.store(), location=location)
    emit_report(
        context,
        lines.rows,
        ("SKU", "NAME", "PLACE", "KIND", "UNITS", "COST", "RETAIL"),
        lambda row: (
            row.sku,
            row.name,
            row.location_code,
            row.location_kind,
            str(row.quantity),
            format_money(row.cost_cents),
            format_money(row.retail_cents),
        ),
        "no part is on a shelf",
        totals={
            "units": lines.units,
            "cost_cents": lines.cost_cents,
            "retail_cents": lines.retail_cents,
        },
        summary=(
            f"{len(lines.rows)} lines, {lines.units} units,"
            f" cost {format_money(lines.cost_cents)}, retail {format_money(lines.retail_cents)}"
        ),
    )
    return 0


@group.command("write-offs")
@window_options(90, help_text="How far back to count what went missing.")
@click.option(
    "--by-reason",
    "by_reason",
    is_flag=True,
    help="Gather the losses by the reason written on them.",
)
@click.option(
    "--by-location",
    "by_location",
    is_flag=True,
    help="Gather the losses under the place they went missing.",
)
@click.option(
    "--by-part",
    "by_part",
    is_flag=True,
    help="Gather the losses under the part that kept disappearing.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the losses under the month they were written off.",
)
@click.pass_obj
def show_write_offs(
    context: CliContext,
    days: int,
    until: str | None,
    by_reason: bool,
    by_location: bool,
    by_part: bool,
    by_month: bool,
) -> int:
    """Stock that went missing, what it cost, and the reasons behind it."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = shrinkage(store, window=span)
    if by_month:
        months = write_offs_by_month(report)
        emit_report(
            context,
            months,
            ("MONTH", "WRITE-OFFS", "UNITS", "COST"),
            lambda row: (
                row.month,
                str(row.write_offs),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "nothing went missing in the window",
            totals={
                "months": len(months),
                "write_offs": len(report.rows),
                "units": report.units,
                "cost_cents": report.cost_cents,
            },
            summary=(
                f"{format_money(report.cost_cents)} went missing across"
                f" {len(months)} months since {report.since}"
            ),
        )
        return 0
    if by_part:
        parts = write_offs_by_part(report)
        emit_report(
            context,
            parts,
            ("SKU", "NAME", "PLACES", "WRITE-OFFS", "UNITS", "COST"),
            lambda row: (
                row.sku,
                row.name,
                str(row.places),
                str(row.write_offs),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "nothing went missing in the window",
            totals={
                "parts": len(parts),
                "write_offs": len(report.rows),
                "units": report.units,
                "cost_cents": report.cost_cents,
            },
            summary=(
                f"{len(parts)} parts went missing since {report.since},"
                f" {format_money(report.cost_cents)} between them"
            ),
        )
        return 0
    if by_location:
        places = write_offs_by_location(report)
        emit_report(
            context,
            places,
            ("PLACE", "WRITE-OFFS", "UNITS", "COST"),
            lambda row: (
                row.location_code,
                str(row.write_offs),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "nothing went missing in the window",
            totals={
                "places": len(places),
                "write_offs": len(report.rows),
                "cost_cents": report.cost_cents,
            },
            summary=(
                f"{len(report.rows)} write-offs at {len(places)} places,"
                f" {format_money(report.cost_cents)} lost"
            ),
        )
        return 0
    if by_reason:
        gathered = write_offs_by_reason(report)
        emit_report(
            context,
            gathered,
            ("REASON", "WRITE-OFFS", "UNITS", "COST"),
            lambda row: (
                row.reason,
                str(row.write_offs),
                str(row.units),
                format_money(row.cost_cents),
            ),
            "nothing went missing in the window",
            totals={
                "reasons": len(gathered),
                "write_offs": len(report.rows),
                "units": report.units,
                "cost_cents": report.cost_cents,
            },
            summary=(
                f"{format_money(report.cost_cents)} went missing across"
                f" {len(gathered)} reasons since {report.since}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("DAY", "SKU", "PLACE", "UNITS", "COST", "REASON"),
        lambda row: (
            row.recorded_on,
            row.sku,
            row.location_code,
            str(row.quantity),
            format_money(row.cost_cents),
            row.reason,
        ),
        "nothing went missing in the window",
        totals={
            "write_offs": len(report.rows),
            "units": report.units,
            "cost_cents": report.cost_cents,
            "reasons": report.reasons,
        },
        summary=(
            f"{len(report.rows)} write-offs since {report.since},"
            f" {report.units} units, {format_money(report.cost_cents)}"
        ),
    )
    return 0
