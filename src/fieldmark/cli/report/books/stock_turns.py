"""How fast the shelf turns over, family by family and part by part."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    stock_turnover,
    stock_turns,
    turnover_by_band,
    turns_by_band,
)
from fieldmark.domain.reporting.stock_turns import turns_by_month
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("turnover")
@window_options(90, help_text="How far back to count what the work consumed.")
@click.option("--still", "still_only", is_flag=True, help="Only parts that did not move.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the parts by how long their cover would last.",
)
@click.pass_obj
def show_turnover(
    context: CliContext, days: int, until: str | None, still_only: bool, by_band: bool
) -> int:
    """What the work consumed from the shelves, and what has not moved."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = stock_turnover(store, window=span)
    if by_band:
        bands = turnover_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PARTS", "ON HAND", "TIED UP", "CONSUMED"),
            lambda row: (
                row.band,
                str(row.parts),
                str(row.on_hand),
                format_money(row.tied_cents),
                format_money(row.issued_cents),
            ),
            "nothing on the shelves in the window",
            totals={
                "bands": len(bands),
                "parts": len(report.rows),
                "tied_cents": sum(row.tied_cents for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} parts in {len(bands)} bands,"
                f" {format_money(sum(row.tied_cents for row in report.rows))} tied up"
            ),
        )
        return 0
    rows = (
        [row for row in report.rows if row.on_hand > 0 and row.issued == 0]
        if still_only
        else report.rows
    )
    emit_report(
        context,
        rows,
        ("SKU", "NAME", "ISSUED", "COST OF ISSUES", "ON HAND", "TIED UP", "COVER (DAYS)"),
        lambda row: (
            row.sku,
            row.name,
            str(row.issued),
            format_money(row.issued_cents),
            str(row.on_hand),
            format_money(row.tied_cents),
            "-" if row.cover_days is None else str(row.cover_days),
        ),
        "no part has moved in the window",
        totals={
            "parts": len(rows),
            "issued_cents": sum(row.issued_cents for row in rows),
            "tied_cents": sum(row.tied_cents for row in rows),
            "still": sum(1 for row in rows if row.on_hand > 0 and row.issued == 0),
        },
        summary=(
            f"{len(rows)} parts over {report.days} days,"
            f" consumed {format_money(sum(row.issued_cents for row in rows))},"
            f" {format_money(sum(row.tied_cents for row in rows))} still on the shelves"
        ),
    )
    return 0


@group.command("stock-turn")
@window_options(365, help_text="How far back to measure what the work consumed.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the families by how often the work consumes them.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the consumption under the month the work took it.",
)
@click.pass_obj
def show_stock_turn(
    context: CliContext, days: int, until: str | None, by_band: bool, by_month: bool
) -> int:
    """How many times a year each family of parts turns over."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = stock_turns(store, window=span)
    if by_month:
        months = turns_by_month(store, window=span)
        emit_report(
            context,
            months,
            ("MONTH", "MOVES", "QUANTITY", "ISSUED"),
            lambda row: (
                row.month,
                str(row.moves),
                str(row.quantity),
                format_money(row.issued_cents),
            ),
            "the work consumed nothing in the window",
            totals={
                "months": len(months),
                "moves": sum(row.moves for row in months),
                "issued_cents": sum(row.issued_cents for row in months),
                "since": report.since,
            },
            summary=(
                f"{format_money(sum(row.issued_cents for row in months))} consumed across"
                f" {len(months)} months since {report.since}"
            ),
        )
        return 0
    if by_band:
        bands = turns_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "FAMILIES", "PARTS", "CONSUMED", "TIED UP"),
            lambda row: (
                row.band,
                str(row.families),
                str(row.parts),
                format_money(row.issued_cents),
                format_money(row.tied_cents),
            ),
            "nothing in stock in the window",
            totals={
                "bands": len(bands),
                "families": len(report.rows),
                "issued_cents": report.issued_cents,
                "tied_cents": report.tied_cents,
            },
            summary=(
                f"{len(report.rows)} families in {len(bands)} bands,"
                f" {format_money(report.tied_cents)} tied up"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("CATEGORY", "PARTS", "MOVED", "STILL", "CONSUMED", "HELD", "TURNS A YEAR"),
        lambda row: (
            row.category,
            str(row.parts),
            str(row.moved),
            str(row.dead),
            format_money(row.issued_cents),
            format_money(row.tied_cents),
            row.turns,
        ),
        "no part is on the shelves",
        totals={
            "categories": len(report.rows),
            "issued_cents": report.issued_cents,
            "tied_cents": report.tied_cents,
            "turns_bp": report.turns_bp,
        },
        summary=(
            f"{len(report.rows)} families consumed {format_money(report.issued_cents)} against"
            f" {format_money(report.tied_cents)} held, {report.turns_bp / 100:.1f} turns a year"
        ),
    )
    return 0
