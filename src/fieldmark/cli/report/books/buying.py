"""The buying pages: what the suppliers cost, how late they run, what is owed."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    lead_times,
    lead_times_by_band,
    open_orders,
    orders_by_supplier,
    spend_by_band,
    supplier_spend,
)
from fieldmark.domain.reporting.lead_times import lead_times_by_month, orders_by_band
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("lead-times")
@window_options(365, help_text="Window to count deliveries over.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the suppliers by how far past their promise they delivered.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the deliveries under the month they arrived.",
)
@click.pass_obj
def lead_time_report(
    context: CliContext, days: int, until: str | None, by_band: bool, by_month: bool
) -> int:
    """How long each supplier actually took, against the days it promises."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = lead_times(store, window=span)
    if by_month:
        months = lead_times_by_month(store, window=span)
        emit_report(
            context,
            months,
            ("MONTH", "ORDERS", "PROMISED", "AVERAGE", "WORST", "ON TIME"),
            lambda row: (
                row.month,
                str(row.orders),
                f"{row.promised_days}d",
                f"{row.average_days}d",
                f"{row.worst_days}d",
                f"{row.on_time_bp / 100:.0f}%",
            ),
            "nothing was delivered in the window",
            totals={
                "months": len(months),
                "orders": report.orders,
                "since": report.since,
            },
            summary=(
                f"{report.orders} deliveries since {report.since}, spread over {len(months)} months"
            ),
        )
        return 0
    if by_band:
        bands = lead_times_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "SUPPLIERS", "ORDERS", "WORST"),
            lambda row: (
                row.band,
                str(row.suppliers),
                str(row.orders),
                f"{row.worst_days} days",
            ),
            "nothing was delivered in the window",
            totals={
                "bands": len(bands),
                "suppliers": len(report.rows),
                "since": report.since,
            },
            summary=(f"{len(report.rows)} suppliers in {len(bands)} bands since {report.since}"),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("SUPPLIER", "NAME", "PROMISED", "ORDERS", "AVERAGE", "WORST", "OVER"),
        lambda row: (
            row.code,
            row.name,
            f"{row.promised_days}d",
            str(row.orders),
            f"{row.average_days}d",
            f"{row.worst_days}d",
            f"{row.over_days:+d}d",
        ),
        "nothing arrived in the window",
        totals={
            "suppliers": len(report.rows),
            "orders": report.orders,
            "late": report.late,
        },
        summary=(
            f"{report.orders} deliveries from {len(report.rows)} suppliers since {report.since},"
            f" {report.late} slower than they promise"
        ),
    )
    return 0


@group.command("suppliers")
@window_options(365, help_text="Window to count purchases over.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the suppliers by how much of the buying is still owed to them.",
)
@click.pass_obj
def suppliers(context: CliContext, days: int, until: str | None, by_band: bool) -> int:
    """What was bought from each supplier, what arrived, and what is still open."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = supplier_spend(store, window=span)
    if by_band:
        bands = spend_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "SUPPLIERS", "ORDERED", "OUTSTANDING"),
            lambda row: (
                row.band,
                str(row.suppliers),
                format_money(row.ordered_cents),
                format_money(row.outstanding_cents),
            ),
            "nothing has been bought in the window",
            totals={
                "bands": len(bands),
                "suppliers": len(report.rows),
                "outstanding_cents": sum(row.outstanding_cents for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} suppliers in {len(bands)} bands,"
                f" {format_money(sum(row.outstanding_cents for row in report.rows))} still owed"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("SUPPLIER", "NAME", "ORDERS", "PARTS", "ORDERED", "RECEIVED", "OUTSTANDING", "OPEN"),
        lambda row: (
            row.code,
            row.name,
            str(row.orders),
            str(row.parts),
            format_money(row.ordered_cents),
            format_money(row.received_cents),
            format_money(row.outstanding_cents),
            str(row.open_orders),
        ),
        "nothing has been bought in the window",
        totals={
            "suppliers": len(report.rows),
            "orders": sum(row.orders for row in report.rows),
            "ordered_cents": report.ordered_cents,
            "received_cents": report.received_cents,
            "open_orders": report.open_orders,
        },
        summary=(
            f"{len(report.rows)} suppliers since {report.since},"
            f" ordered {format_money(report.ordered_cents)},"
            f" received {format_money(report.received_cents)},"
            f" {report.open_orders} orders still open"
        ),
    )
    return 0


@group.command("orders")
@click.option("--on", "on_date", default=None, help="Day to measure lateness from, YYYY-MM-DD.")
@click.option(
    "--by-supplier",
    "by_supplier",
    is_flag=True,
    help="Gather what is on order under the supplier who owes it.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather what is on order by how late it is.",
)
@click.pass_obj
def orders(context: CliContext, on_date: str | None, by_supplier: bool, by_band: bool) -> int:
    """What is still on order, how late the supplier is, and what it is worth."""
    store = context.store()
    listing = open_orders(store, as_of=parse_day(on_date) if on_date else None)
    if by_band:
        bands = orders_by_band(listing)
        emit_report(
            context,
            bands,
            ("BAND", "ORDERS", "SUPPLIERS", "VALUE"),
            lambda row: (
                row.band,
                str(row.orders),
                str(row.suppliers),
                format_money(row.value_cents),
            ),
            "nothing is on order",
            totals={
                "bands": len(bands),
                "orders": len(listing.rows),
                "value_cents": sum(row.value_cents for row in bands),
            },
            summary=(
                f"{len(listing.rows)} orders in {len(bands)} bands,"
                f" {format_money(sum(row.value_cents for row in bands))} waiting"
            ),
        )
        return 0
    if by_supplier:
        owed = orders_by_supplier(listing)
        emit_report(
            context,
            owed,
            ("SUPPLIER", "NAME", "ORDERS", "LATE", "WORST", "VALUE"),
            lambda row: (
                row.supplier_code,
                row.supplier_name,
                str(row.orders),
                str(row.late),
                f"{row.worst_days_late} days",
                format_money(row.value_cents),
            ),
            "nothing is on order",
            totals={
                "suppliers": len(owed),
                "orders": len(listing.rows),
                "late": listing.late,
                "value_cents": listing.value_cents,
            },
            summary=(
                f"{len(listing.rows)} orders with {len(owed)} suppliers,"
                f" {listing.late} of them late"
            ),
        )
        return 0
    emit_report(
        context,
        listing.rows,
        ("ORDER", "SUPPLIER", "STATE", "ORDERED", "EXPECTED", "LATE (DAYS)", "VALUE"),
        lambda row: (
            row.number,
            f"{row.supplier_code} {row.supplier_name}",
            row.status,
            row.ordered_on or "-",
            row.expected_on or "-",
            str(row.days_late) if row.days_late else "",
            format_money(row.value_cents),
        ),
        "nothing is on order",
        totals={
            "orders": len(listing.rows),
            "late": listing.late,
            "value_cents": listing.value_cents,
            "as_of": listing.as_of,
        },
        summary=(
            f"{len(listing.rows)} orders on order worth {format_money(listing.value_cents)},"
            f" {listing.late} past the lead time as of {listing.as_of}"
        ),
    )
    return 0
