"""Commands about what crossed the shelves: the traffic, and where it crossed."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options, windowed
from fieldmark.db.store import Store
from fieldmark.domain.inventory_types import MOVE_KINDS
from fieldmark.domain.reporting import stock_moves, stock_moves_by_location
from fieldmark.domain.reporting.stock_moves import stock_moves_by_month, stock_moves_by_part
from fieldmark.money import format_money


def _moves_by_part(
    context: CliContext, store: Store, days: int, until: str | None, since: str
) -> None:
    """The traffic under the part that moved, busiest part first."""
    parts = stock_moves_by_part(store, days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        parts,
        ("SKU", "NAME", "MOVES", "QUANTITY", "VALUE AT COST"),
        lambda row: (
            row.sku,
            row.name,
            str(row.moves),
            str(row.quantity),
            format_money(row.cost_cents),
        ),
        "nothing moved",
        totals={
            "parts": len(parts),
            "moves": sum(row.moves for row in parts),
            "quantity": sum(row.quantity for row in parts),
            "cost_cents": sum(row.cost_cents for row in parts),
        },
        summary=(
            f"{len(parts)} parts moved since {since},"
            f" {sum(row.quantity for row in parts)} units in all"
        ),
    )


def _moves_by_month(context: CliContext, store: Store, days: int, until: str | None) -> None:
    """Print the traffic under the month it crossed the shelves, newest month first."""
    months = stock_moves_by_month(store, days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        months,
        ("MONTH", "MOVES", "QUANTITY", "VALUE AT COST"),
        lambda row: (
            row.month,
            str(row.moves),
            str(row.quantity),
            format_money(row.cost_cents),
        ),
        "nothing moved",
        totals={
            "months": len(months),
            "moves": sum(row.moves for row in months),
            "quantity": sum(row.quantity for row in months),
            "cost_cents": sum(row.cost_cents for row in months),
        },
        summary=(
            f"{sum(row.moves for row in months)} moves across {len(months)} months,"
            f" {format_money(sum(row.cost_cents for row in months))} at cost"
        ),
    )


@group.command("stock-moves")
@window_options(30, help_text="How far back to count.")
@click.option(
    "--kind",
    default=None,
    type=click.Choice(MOVE_KINDS),
    help="One kind of move, such as receipt or issue.",
)
@click.option(
    "--by-location",
    "by_location",
    is_flag=True,
    help="Gather the traffic under the shelf or van it happened on.",
)
@click.option(
    "--by-part",
    "by_part",
    is_flag=True,
    help="Gather the traffic under the part that moved.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the traffic under the month it crossed the shelves.",
)
@click.pass_obj
def show_stock_moves(
    context: CliContext,
    days: int,
    until: str | None,
    kind: str | None,
    by_location: bool,
    by_part: bool,
    by_month: bool,
) -> int:
    """What moved on the shelves, grouped by what it was for."""
    store = context.store()
    report = windowed(store, days=days, until=until, build=stock_moves)
    rows = [row for row in report.rows if kind is None or row.kind == kind]
    if by_part:
        _moves_by_part(context, store, days, until, report.since)
        return 0
    if by_month:
        _moves_by_month(context, store, days, until)
        return 0
    if by_location:
        places = stock_moves_by_location(
            store, days=days, until=parse_day(until) if until else None
        )
        emit_report(
            context,
            places,
            ("PLACE", "NAME", "KIND", "MOVES", "QUANTITY", "VALUE AT COST"),
            lambda row: (
                row.code,
                row.name,
                row.kind,
                str(row.moves),
                str(row.quantity),
                format_money(row.cost_cents),
            ),
            "nothing moved",
            totals={
                "places": len(places),
                "moves": sum(row.moves for row in places),
                "quantity": sum(row.quantity for row in places),
                "cost_cents": sum(row.cost_cents for row in places),
            },
            summary=(
                f"{len(places)} places, {sum(row.moves for row in places)} moves,"
                f" {format_money(sum(row.cost_cents for row in places))} at cost"
            ),
        )
        return 0
    emit_report(
        context,
        rows,
        ("KIND", "MOVES", "QUANTITY", "VALUE AT COST"),
        lambda row: (row.kind, str(row.moves), str(row.quantity), format_money(row.cost_cents)),
        "nothing moved",
        totals={
            "moves": sum(row.moves for row in rows),
            "quantity": sum(row.quantity for row in rows),
            "cost_cents": sum(row.cost_cents for row in rows),
        },
    )
    return 0
