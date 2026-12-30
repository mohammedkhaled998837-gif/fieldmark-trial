"""Writing records out as CSV, so a spreadsheet can read them."""

from __future__ import annotations

import csv
from collections.abc import Iterable, Sequence
from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.export import (
    COVER_COLUMNS,
    PARTS_PER_JOB_COLUMNS,
    PRICE_LIST_COLUMNS,
    REORDER_COLUMNS,
    STOCK_COLUMNS,
    STOCK_TURN_COLUMNS,
    TURNOVER_COLUMNS,
    group,
    refuse_an_existing_file,
)
from fieldmark.cli.output import emit_text
from fieldmark.domain.reporting import (
    cover_report,
    parts_per_job,
    price_list,
    reorder_list,
    stock_lines,
    stock_moves,
    stock_moves_by_location,
    stock_turnover,
    stock_turns,
)
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money

WORK_ORDER_COLUMNS = (
    "code",
    "customer_id",
    "site_id",
    "asset_id",
    "contract_id",
    "kind",
    "priority",
    "status",
    "summary",
    "reported_at",
    "response_due_at",
    "resolution_due_at",
)
CUSTOMER_COLUMNS = ("code", "name", "billing_email", "payment_terms_days", "tax_exempt")
ASSET_COLUMNS = (
    "code",
    "name",
    "category",
    "site_id",
    "manufacturer",
    "model",
    "serial_number",
    "criticality",
    "status",
    "warranty_until",
)

PAYMENT_COLUMNS = ("received_on", "customer_code", "invoice_number", "amount_cents", "method")
CREDIT_COLUMNS = (
    "number",
    "issued_on",
    "customer_code",
    "invoice_number",
    "amount_cents",
    "tax_cents",
)
REFUND_COLUMNS = ("paid_on", "customer_code", "invoice_number", "amount_cents", "method", "reason")
INVOICE_COLUMNS = (
    "number",
    "customer_id",
    "issued_on",
    "due_on",
    "status",
    "subtotal_cents",
    "tax_cents",
    "total_cents",
)
CONTRACT_COLUMNS = (
    "code",
    "name",
    "customer_id",
    "coverage",
    "billing_cadence",
    "price_cents",
    "starts_on",
    "ends_on",
    "status",
    "auto_renew",
)

DESTINATION = click.option(
    "--out",
    "destination",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="File to write. Must not exist yet.",
)


def _cell(value: object) -> object:
    """One field as it goes into the file: absent stays empty, zero stays zero.

    ``value or ""`` looked harmless and was not: a tax of zero, a quantity of
    zero and a false flag all became an empty cell, so a spreadsheet read "no
    tax charged" as "nobody said", and a sum over the column skipped the row.
    """
    return "" if value is None else value


def write_rows(destination: Path, columns: Sequence[str], items: Iterable[object]) -> int:
    """Write one row per item, and say how many were written."""
    rows = list(items)
    refuse_an_existing_file(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for item in rows:
            writer.writerow([_cell(getattr(item, column)) for column in columns])
    return len(rows)


@group.command("stock")
@DESTINATION
@click.option("--location", default=None, help="One location, by code.")
@click.pass_obj
def export_stock(context: CliContext, destination: Path, location: str | None) -> int:
    """Write what is on the shelves as CSV, one line per part and shelf."""
    lines = stock_lines(context.store(), location=location)
    written = write_rows(destination, STOCK_COLUMNS, lines.rows)
    emit_text(context, f"wrote {written} stock lines to {destination}")
    return 0


@group.command("turnover")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to count what the work consumed.",
)
@click.pass_obj
def export_turnover(context: CliContext, destination: Path, days: int) -> int:
    """Write what the work consumed and what is still on the shelves, as CSV."""
    store = context.store()
    span = window(store, days=days)
    written = write_rows(destination, TURNOVER_COLUMNS, stock_turnover(store, window=span).rows)
    emit_text(context, f"wrote {written} parts to {destination}")
    return 0


@group.command("stock-turn")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=365,
    show_default=True,
    help="How far back to measure what the work consumed.",
)
@click.pass_obj
def export_stock_turn(context: CliContext, destination: Path, days: int) -> int:
    """Write the turns of each family of parts, as CSV."""
    store = context.store()
    report = stock_turns(store, window=window(store, days=days))
    written = write_rows(destination, STOCK_TURN_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} families to {destination}")
    return 0


@group.command("parts-per-job")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to take the closed jobs.",
)
@click.pass_obj
def export_parts_per_job(context: CliContext, destination: Path, days: int) -> int:
    """Write what the parts on each job came to, as CSV."""
    store = context.store()
    report = parts_per_job(store, window=window(store, days=days))
    written = write_rows(destination, PARTS_PER_JOB_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} jobs to {destination}")
    return 0


@group.command("cover")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to read the rate the work consumes parts.",
)
@click.option(
    "--soon",
    "soon_days",
    type=click.IntRange(min=0),
    default=30,
    show_default=True,
    help="Days inside which a part counts as running out soon.",
)
@click.pass_obj
def export_cover(context: CliContext, destination: Path, days: int, soon_days: int) -> int:
    """Write when each part runs out, as CSV."""
    store = context.store()
    report = cover_report(store, window=window(store, days=days), soon_days=soon_days)
    written = write_rows(destination, COVER_COLUMNS, report.rows)
    emit_text(
        context,
        f"wrote {written} parts to {destination},"
        f" {report.soon} running out inside {soon_days} days",
    )
    return 0


@group.command("price-list")
@DESTINATION
@click.pass_obj
def export_price_list(context: CliContext, destination: Path) -> int:
    """Write every part's cost against its price, as CSV."""
    report = price_list(context.store())
    written = write_rows(destination, PRICE_LIST_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} parts to {destination}")
    return 0


MOVE_COLUMNS = ("kind", "moves", "quantity", "cost_cents")

PLACE_MOVE_COLUMNS = ("code", "name", "kind", "moves", "quantity", "cost_cents")


@group.command("stock-moves")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=30,
    show_default=True,
    help="How far back to count the traffic.",
)
@click.option(
    "--by-location",
    "by_location",
    is_flag=True,
    help="Write the shelves and vans rather than the kinds of move.",
)
@click.pass_obj
def export_stock_moves(context: CliContext, destination: Path, days: int, by_location: bool) -> int:
    """Write what moved on the shelves out, as CSV."""
    store = context.store()
    if by_location:
        places = stock_moves_by_location(store, days=days)
        written = write_rows(destination, PLACE_MOVE_COLUMNS, places)
        emit_text(context, f"wrote {written} places to {destination}")
        return 0
    report = stock_moves(store, days=days)
    written = write_rows(destination, MOVE_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} kinds to {destination}")
    return 0


@group.command("reorder")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="Window to read the rate the work consumes parts.",
)
@click.option(
    "--target-days",
    "target_days",
    type=click.IntRange(min=0),
    default=30,
    show_default=True,
    help="Days of cover to hold beyond the supplier's lead time.",
)
@click.pass_obj
def export_reorder(context: CliContext, destination: Path, days: int, target_days: int) -> int:
    """Write the buying list out, as CSV."""
    store = context.store()
    report = reorder_list(store, window=window(store, days=days), target_days=target_days)
    written = write_rows(destination, REORDER_COLUMNS, report.rows)
    emit_text(
        context,
        f"wrote {written} parts to order worth {format_money(report.value_cents)} to {destination}",
    )
    return 0
