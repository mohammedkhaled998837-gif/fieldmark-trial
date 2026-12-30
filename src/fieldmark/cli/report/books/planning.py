"""Commands about keeping the shelves ready: cover, the buying list and the prices."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    cover_report,
    part_prices,
    price_list,
    price_list_by_band,
    prices_by_band,
    reorder_list,
)
from fieldmark.domain.reporting.prices import prices_by_month, prices_by_supplier
from fieldmark.domain.reporting.pricing import price_list_by_supplier
from fieldmark.domain.reporting.reorder import reorder_by_band
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("cover")
@window_options(90, help_text="How far back to read the rate the work consumes parts.")
@click.option(
    "--soon",
    "soon_days",
    type=click.IntRange(min=0),
    default=30,
    show_default=True,
    help="Days inside which a part counts as running out soon.",
)
@click.pass_obj
def show_cover(context: CliContext, days: int, until: str | None, soon_days: int) -> int:
    """When each part runs out, the one that goes first at the top."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = cover_report(store, window=span, soon_days=soon_days)
    emit_report(
        context,
        report.rows,
        ("SKU", "NAME", "ON HAND", "ISSUED", "COVER", "RUNS OUT", "TIED UP"),
        lambda row: (
            row.sku,
            row.name,
            str(row.on_hand),
            str(row.issued),
            f"{row.cover_days}d",
            row.runs_out_on,
            format_money(row.tied_cents),
        ),
        "no part moved in this window",
        totals={
            "parts": len(report.rows),
            "soon": report.soon,
            "soon_days": soon_days,
            "tied_cents": report.tied_cents,
        },
        summary=(
            f"{len(report.rows)} parts moved since {report.since};"
            f" {report.soon} run out inside {soon_days} days"
        ),
    )
    return 0


@group.command("reorder")
@window_options(90, help_text="How far back to read the rate the work consumes parts.")
@click.option(
    "--target-days",
    "target_days",
    type=click.IntRange(min=0),
    default=30,
    show_default=True,
    help="Days of cover to hold beyond the supplier's lead time.",
)
@click.option(
    "--by-supplier",
    "by_supplier",
    is_flag=True,
    help="Gather the list per supplier instead of per part.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the list by how long the shelf lasts.",
)
@click.pass_obj
def show_reorder(
    context: CliContext,
    days: int,
    until: str | None,
    target_days: int,
    by_supplier: bool,
    by_band: bool,
) -> int:
    """What to buy next, how much of it, and what it will cost."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = reorder_list(store, window=span, target_days=target_days)
    if by_band:
        bands = reorder_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PARTS", "UNITS", "VALUE"),
            lambda row: (
                row.band,
                str(row.parts),
                str(row.suggested),
                format_money(row.value_cents),
            ),
            "nothing needs ordering",
            totals={
                "bands": len(bands),
                "lines": len(report.rows),
                "value_cents": report.value_cents,
                "unsupplied": len(report.unsupplied),
            },
            summary=(
                f"{len(report.rows)} lines in {len(bands)} bands,"
                f" {format_money(report.value_cents)} to spend"
            ),
        )
        return 0
    if by_supplier:
        emit_report(
            context,
            report.by_supplier(),
            ("SUPPLIER", "LINES", "LEAD", "VALUE"),
            lambda order: (
                order.supplier_code,
                str(order.lines),
                f"{order.lead_days} days",
                format_money(order.value_cents),
            ),
            "nothing needs ordering",
            totals={
                "suppliers": len(report.by_supplier()),
                "lines": len(report.rows),
                "value_cents": report.value_cents,
                "unsupplied": len(report.unsupplied),
            },
            summary=(
                f"{len(report.rows)} parts to order from {len(report.by_supplier())} suppliers,"
                f" worth {format_money(report.value_cents)}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("SKU", "NAME", "SUPPLIER", "LEAD", "ON HAND", "COVER", "ORDER", "VALUE"),
        lambda row: (
            row.sku,
            row.name,
            row.supplier_code,
            f"{row.lead_days}d",
            str(row.on_hand),
            "-" if row.cover_days is None else f"{row.cover_days}d",
            str(row.suggested),
            format_money(row.value_cents),
        ),
        "nothing needs ordering",
        totals={
            "lines": len(report.rows),
            "below_point": report.below_point,
            "value_cents": report.value_cents,
            "unsupplied": len(report.unsupplied),
        },
        summary=(
            f"{len(report.rows)} parts to order, {report.below_point} under their point,"
            f" worth {format_money(report.value_cents)}"
        ),
    )
    if report.unsupplied:
        emit_text(
            context,
            f"{len(report.unsupplied)} parts need buying with no supplier:"
            f" {', '.join(report.unsupplied)}",
        )
    return 0


@group.command("price-list")
@click.option("--thin", is_flag=True, help="Only parts with less than a tenth on them.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the price list by the margin each part carries.",
)
@click.option(
    "--by-supplier",
    "by_supplier",
    is_flag=True,
    help="Gather the price list under the supplier the part came from.",
)
@click.pass_obj
def show_price_list(context: CliContext, thin: bool, by_band: bool, by_supplier: bool) -> int:
    """Every part's cost against its selling price, the thinnest margin first."""
    store = context.store()
    report = price_list(store)
    if by_supplier:
        suppliers = price_list_by_supplier(store, report)
        emit_report(
            context,
            suppliers,
            ("SUPPLIER", "PARTS", "BELOW COST", "COST", "PRICE", "MARGIN"),
            lambda row: (
                row.supplier_code,
                str(row.parts),
                str(row.below_cost),
                format_money(row.cost_cents),
                format_money(row.price_cents),
                f"{row.margin_bp / 100:.0f}%",
            ),
            "no parts on the price list",
            totals={
                "suppliers": len(suppliers),
                "parts": len(report.rows),
                "below_cost": report.below_cost,
            },
            summary=(
                f"{len(report.rows)} parts from {len(suppliers)} suppliers,"
                f" {report.below_cost} priced under cost"
            ),
        )
        return 0
    if by_band:
        bands = price_list_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PARTS", "ON HAND", "COST", "PRICE"),
            lambda row: (
                row.band,
                str(row.parts),
                str(row.on_hand),
                format_money(row.cost_cents),
                format_money(row.price_cents),
            ),
            "no parts on the price list",
            totals={
                "bands": len(bands),
                "parts": len(report.rows),
                "margin_cents": sum(row.margin_cents for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} parts in {len(bands)} bands,"
                f" {format_money(sum(row.margin_cents for row in report.rows))} of margin"
            ),
        )
        return 0
    rows = [row for row in report.rows if row.margin_bp < 1_000] if thin else report.rows
    emit_report(
        context,
        rows,
        ("SKU", "NAME", "COST", "PRICE", "MARGIN", "ON HAND"),
        lambda row: (
            row.sku,
            row.name,
            format_money(row.cost_cents),
            format_money(row.price_cents),
            f"{format_money(row.margin_cents)} ({row.margin_bp / 100:+.1f}%)",
            str(row.on_hand),
        ),
        "no active part in the catalogue",
        totals={
            "parts": len(rows),
            "below_cost": sum(1 for row in rows if row.margin_cents < 0),
            "thin": sum(1 for row in rows if 0 <= row.margin_bp < 1_000),
        },
        summary=(
            f"{len(rows)} parts, {sum(1 for row in rows if row.margin_cents < 0)} below cost,"
            f" {sum(1 for row in rows if 0 <= row.margin_bp < 1_000)} under a tenth"
        ),
    )
    return 0


@group.command("prices")
@window_options(180, help_text="How far back to compare receipts.")
@click.option("--dearer", is_flag=True, help="Only the parts that cost more than before.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the parts by how much their cost moved.",
)
@click.option(
    "--by-supplier",
    "by_supplier",
    is_flag=True,
    help="Gather the price movements under the supplier who charged them.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the receipts under the month they arrived.",
)
@click.pass_obj
def show_prices(
    context: CliContext,
    days: int,
    until: str | None,
    dearer: bool,
    by_band: bool,
    by_supplier: bool,
    by_month: bool,
) -> int:
    """What each part cost on its last receipt, against its first in the window."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = part_prices(store, window=span)
    if by_month:
        months = prices_by_month(store, window=span)
        emit_report(
            context,
            months,
            ("MONTH", "RECEIPTS", "PARTS", "UNITS", "SPEND", "EACH"),
            lambda row: (
                row.month,
                str(row.receipts),
                str(row.parts),
                str(row.units),
                format_money(row.spend_cents),
                format_money(row.average_cents),
            ),
            "no part was received in the window",
            totals={
                "months": len(months),
                "receipts": sum(row.receipts for row in months),
                "spend_cents": sum(row.spend_cents for row in months),
                "since": report.since,
            },
            summary=(
                f"{format_money(sum(row.spend_cents for row in months))} of parts received"
                f" across {len(months)} months since {report.since}"
            ),
        )
        return 0
    if by_supplier:
        suppliers = prices_by_supplier(store, report)
        emit_report(
            context,
            suppliers,
            ("SUPPLIER", "PARTS", "DEARER", "ON HAND", "AVERAGE"),
            lambda row: (
                row.supplier_code,
                str(row.parts),
                str(row.dearer),
                str(row.on_hand),
                f"{row.average_change_bp / 100:+.1f}%",
            ),
            "no part arrived twice in the window",
            totals={
                "suppliers": len(suppliers),
                "parts": len(report.rows),
                "dearer": report.dearer,
                "cheaper": report.cheaper,
            },
            summary=(
                f"{len(report.rows)} parts from {len(suppliers)} suppliers,"
                f" {report.dearer} dearer and {report.cheaper} cheaper"
            ),
        )
        return 0
    if by_band:
        bands = prices_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "PARTS", "ON HAND", "AVERAGE"),
            lambda row: (
                row.band,
                str(row.parts),
                str(row.on_hand),
                f"{row.average_change_bp / 100:+.2f}%",
            ),
            "nothing arrived twice in the window",
            totals={
                "bands": len(bands),
                "parts": len(report.rows),
                "dearer": report.dearer,
                "cheaper": report.cheaper,
            },
            summary=(
                f"{len(report.rows)} parts in {len(bands)} bands,"
                f" {report.dearer} dearer and {report.cheaper} cheaper"
            ),
        )
        return 0
    rows = [row for row in report.rows if row.dearer] if dearer else report.rows
    emit_report(
        context,
        rows,
        ("SKU", "NAME", "RECEIPTS", "WAS", "NOW", "CHANGE", "ON HAND"),
        lambda row: (
            row.sku,
            row.name,
            str(row.receipts),
            format_money(row.first_cents),
            format_money(row.last_cents),
            f"{row.change_bp / 100:+.2f}%",
            str(row.on_hand),
        ),
        "nothing arrived twice in the window",
        totals={
            "parts": len(rows),
            "dearer": sum(1 for row in rows if row.dearer),
            "cheaper": sum(1 for row in rows if row.change_cents < 0),
        },
        summary=(
            f"{len(rows)} parts since {report.since},"
            f" {sum(1 for row in rows if row.dearer)} dearer,"
            f" {sum(1 for row in rows if row.change_cents < 0)} cheaper"
        ),
    )
    return 0
