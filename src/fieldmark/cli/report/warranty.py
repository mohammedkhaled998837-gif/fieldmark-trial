"""The warranty and the certificates: what is covered, and until when."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import dated, parse_day, window_options
from fieldmark.db.store import Store
from fieldmark.domain.reporting import (
    warranty_by_band,
    warranty_running_out,
)
from fieldmark.domain.reporting.warranty import (
    WarrantyList,
    warranty_by_category,
    warranty_by_customer,
    warranty_by_month,
    warranty_by_site,
)
from fieldmark.domain.reporting.warranty_cost import warranty_costs
from fieldmark.money import format_money


def _warranty_by_month(context: CliContext, store: Store, listing: WarrantyList) -> None:
    """The machines losing cover, gathered by the month their cover ends."""
    months = warranty_by_month(store, listing)
    emit_report(
        context,
        months,
        ("MONTH", "MACHINES", "OUT OF COVER", "ACCOUNTS"),
        lambda row: (row.month, str(row.machines), str(row.lapsed), str(row.customers)),
        "nothing coming out of cover in the window",
        totals={
            "months": len(months),
            "machines": sum(row.machines for row in months),
            "lapsed": sum(row.lapsed for row in months),
            "window_days": listing.window_days,
        },
        summary=(
            f"{sum(row.machines for row in months)} machines over"
            f" {len(months)} months of cover ending"
        ),
    )


@group.command("warranty")
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far ahead to look.",
)
@click.option("--as-of", "as_of", default=None, help="Day to measure from, YYYY-MM-DD.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the machines by how much cover they have left.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the machines under the account that owns them.",
)
@click.option(
    "--by-site",
    "by_site",
    is_flag=True,
    help="Gather the machines under the place they stand.",
)
@click.option(
    "--by-category",
    "by_category",
    is_flag=True,
    help="Gather the machines under the kind of equipment they are.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the machines under the month their cover ends.",
)
@click.pass_obj
def show_warranty(
    context: CliContext,
    days: int,
    as_of: str | None,
    by_band: bool,
    by_customer: bool,
    by_site: bool,
    by_category: bool,
    by_month: bool,
) -> int:
    """Equipment whose warranty runs out, and the ones already out of cover."""
    store = context.store()
    listing = dated(store, days=days, as_of=as_of, build=warranty_running_out)
    if by_month:
        _warranty_by_month(context, store, listing)
        return 0
    if by_category:
        kinds = warranty_by_category(store, listing)
        emit_report(
            context,
            kinds,
            ("CATEGORY", "MACHINES", "OUT OF COVER", "SOONEST"),
            lambda row: (
                row.category,
                str(row.machines),
                str(row.lapsed),
                f"{row.soonest_days} days",
            ),
            "nothing coming out of cover in the window",
            totals={
                "categories": len(kinds),
                "machines": sum(row.machines for row in kinds),
                "lapsed": sum(row.lapsed for row in kinds),
                "window_days": listing.window_days,
            },
            summary=(
                f"{sum(row.machines for row in kinds)} machines across"
                f" {len(kinds)} categories losing cover"
            ),
        )
        return 0
    if by_site:
        places = warranty_by_site(store, listing)
        emit_report(
            context,
            places,
            ("SITE", "NAME", "MACHINES", "OUT OF COVER", "SOONEST"),
            lambda row: (
                row.site_code,
                row.site_name,
                str(row.machines),
                str(row.lapsed),
                f"{row.soonest_days} days",
            ),
            "nothing coming out of cover in the window",
            totals={
                "sites": len(places),
                "machines": sum(row.machines for row in places),
                "lapsed": sum(row.lapsed for row in places),
                "window_days": listing.window_days,
            },
            summary=(
                f"{len(places)} sites losing cover on"
                f" {sum(row.machines for row in places)} machines"
            ),
        )
        return 0
    if by_customer:
        accounts = warranty_by_customer(store, listing)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "NAME", "MACHINES", "OUT OF COVER", "SOONEST"),
            lambda row: (
                row.code,
                row.name,
                str(row.machines),
                str(row.lapsed),
                f"{row.soonest_days} days",
            ),
            "nothing coming out of cover in the window",
            totals={
                "accounts": len(accounts),
                "machines": sum(row.machines for row in accounts),
                "lapsed": sum(row.lapsed for row in accounts),
                "window_days": listing.window_days,
            },
            summary=(
                f"{len(accounts)} accounts losing cover on"
                f" {sum(row.machines for row in accounts)} machines"
            ),
        )
        return 0
    if by_band:
        bands = warranty_by_band(listing)
        emit_report(
            context,
            bands,
            ("BAND", "MACHINES", "SOONEST"),
            lambda row: (
                row.band,
                str(row.machines),
                f"{row.soonest_days} days",
            ),
            "nothing coming out of cover in the window",
            totals={
                "ending": len(listing.rows),
                "window_days": listing.window_days,
                "lapsed": listing.lapsed,
            },
            summary=(
                f"{len(listing.rows)} machines in {len(bands)} bands,"
                f" {listing.lapsed} already out of cover"
            ),
        )
        return 0
    emit_report(
        context,
        listing.rows,
        ("ASSET", "NAME", "COVERED UNTIL", "DAYS LEFT"),
        lambda row: (row.code, row.name, row.warranty_until, str(row.days_left)),
        "nothing coming out of cover in the window",
        totals={
            "ending": len(listing.rows),
            "window_days": listing.window_days,
            "lapsed": listing.lapsed,
        },
        summary=(
            f"{len(listing.rows)} ending within {listing.window_days} days,"
            f" {listing.lapsed} already out of cover"
        ),
    )
    return 0


@group.command("warranty-cost")
@window_options(365, help_text="Window to read the work done under cover.")
@click.pass_obj
def show_warranty_cost(context: CliContext, days: int, until: str | None) -> int:
    """What the warranty promise cost while it was standing, dearest account first."""
    report = warranty_costs(context.store(), days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        report.rows,
        ("CUSTOMER", "NAME", "JOBS", "BILLED", "COST", "MARGIN"),
        lambda row: (
            row.code,
            row.name,
            str(row.jobs),
            format_money(row.billed_cents),
            format_money(row.cost_cents),
            format_money(row.margin_cents),
        ),
        "no covered machine took work in the window",
        totals={
            "customers": len(report.rows),
            "jobs": report.jobs,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{report.jobs} jobs under cover cost {format_money(report.cost_cents)}"
            f" since {report.since}"
        ),
    )
    return 0
