"""The parts on the shelf: what is held, what each one earned and what keeps coming back."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting.part_failures import part_failures
from fieldmark.domain.reporting.part_margin import part_margins
from fieldmark.domain.reporting.reservations import held_stock
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("held-stock")
@click.option("--as-of", "as_of", default=None, help="Count the age from that day, YYYY-MM-DD.")
@click.pass_obj
def show_held_stock(context: CliContext, as_of: str | None) -> int:
    """Parts promised to jobs that have not taken them, oldest first."""
    report = held_stock(context.store(), as_of=parse_day(as_of) if as_of else None)
    emit_report(
        context,
        report.rows,
        ("SKU", "NAME", "JOB", "STATE", "HELD SINCE", "DAYS", "UNITS", "COST"),
        lambda row: (
            row.sku,
            row.name,
            row.work_order_code,
            row.job_state,
            row.held_since,
            str(row.days_held),
            str(row.quantity),
            format_money(row.cost_cents),
        ),
        "nothing is being held for a job",
        totals={
            "lines": len(report.rows),
            "quantity": report.quantity,
            "cost_cents": report.cost_cents,
            "stale": report.stale,
            "as_of": report.as_of,
        },
        summary=(
            f"{report.quantity} units frozen across {len(report.rows)} reservations,"
            f" {format_money(report.cost_cents)} the shelf cannot sell"
        ),
    )
    return 0


@group.command("parts-margin")
@window_options(365, help_text="Window to read the shelf traffic and the parts money.")
@click.pass_obj
def show_parts_margin(context: CliContext, days: int, until: str | None) -> int:
    """What each part earned on the jobs it was issued to, thinnest markup first."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = part_margins(store, window=span)
    emit_report(
        context,
        report.rows,
        ("SKU", "NAME", "ISSUED", "JOBS", "COST", "BILLED", "MARGIN", "MARKUP"),
        lambda row: (
            row.sku,
            row.name,
            str(row.issued),
            str(row.jobs),
            format_money(row.cost_cents),
            format_money(row.billed_cents),
            format_money(row.margin_cents),
            f"{row.markup_bp / 100:.1f}%",
        ),
        "no part left the shelf for a job in the window",
        totals={
            "parts": len(report.rows),
            "issued": report.issued,
            "cost_cents": report.cost_cents,
            "billed_cents": report.billed_cents,
            "since": report.since,
        },
        summary=(
            f"{report.issued} units across {len(report.rows)} parts earned"
            f" {format_money(report.billed_cents - report.cost_cents)} since {report.since}"
        ),
    )
    return 0


@group.command("part-failures")
@window_options(365, help_text="Window to read the parts fitted and where they went.")
@click.pass_obj
def show_part_failures(context: CliContext, days: int, until: str | None) -> int:
    """Parts fitted to the same machine more than once, the dearest first."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = part_failures(store, window=span)
    emit_report(
        context,
        report.rows,
        ("SKU", "NAME", "ASSET", "MACHINE", "FITTINGS", "UNITS", "COST", "LAST FITTED"),
        lambda row: (
            row.sku,
            row.name,
            row.asset_code,
            row.asset_name,
            str(row.fittings),
            str(row.units),
            format_money(row.cost_cents),
            row.last_fitted,
        ),
        "no part went onto the same machine twice in the window",
        totals={
            "pairs": len(report.rows),
            "fittings": report.fittings,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{report.fittings} repeat fittings cost {format_money(report.cost_cents)}"
            f" since {report.since}"
        ),
    )
    return 0
