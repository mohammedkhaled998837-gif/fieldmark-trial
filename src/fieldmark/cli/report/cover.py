"""Commands about what the book covers, and when the cover runs out.

Kept apart from the service and money reports because the question is neither
about speed nor about cash: it is about equipment the business is carrying
without a promise behind it, and about the promises that are about to lapse.
"""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    uncovered_assets,
    uncovered_by_criticality,
)
from fieldmark.domain.reporting.asset_cost import asset_costs
from fieldmark.domain.reporting.cover_value import cover_values
from fieldmark.domain.reporting.coverage import uncovered_by_site
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("uncovered")
@click.option("--critical-only", is_flag=True, help="Only equipment marked high or critical.")
@click.option(
    "--by-criticality",
    "by_criticality",
    is_flag=True,
    help="Gather the machines by how much a failure would hurt.",
)
@click.option(
    "--by-site",
    "by_site",
    is_flag=True,
    help="Gather the uncovered machines under the place they stand.",
)
@click.pass_obj
def show_uncovered(
    context: CliContext, critical_only: bool, by_criticality: bool, by_site: bool
) -> int:
    """Equipment in service that no live contract covers."""
    store = context.store()
    listing = uncovered_assets(store)
    if by_site:
        sites = uncovered_by_site(store, listing)
        emit_report(
            context,
            sites,
            ("SITE", "NAME", "MACHINES", "CRITICAL", "LONGEST"),
            lambda row: (
                row.site_code,
                row.site_name,
                str(row.machines),
                str(row.critical),
                "-" if row.longest_days is None else f"{row.longest_days} days",
            ),
            "every asset is covered",
            totals={
                "sites": len(sites),
                "machines": len(listing.rows),
                "critical": listing.critical,
            },
            summary=(
                f"{len(listing.rows)} uncovered machines at {len(sites)} sites,"
                f" {listing.critical} of them high or critical"
            ),
        )
        return 0
    if by_criticality:
        levels = uncovered_by_criticality(listing)
        emit_report(
            context,
            levels,
            ("CRITICALITY", "MACHINES", "NEVER SERVED", "LONGEST"),
            lambda row: (
                row.criticality,
                str(row.machines),
                str(row.never_served),
                "-" if row.worst_days_since is None else f"{row.worst_days_since} days",
            ),
            "every asset is covered",
            totals={"uncovered": len(listing.rows), "critical": listing.critical},
            summary=(
                f"{len(listing.rows)} uncovered over {len(levels)} levels,"
                f" {listing.critical} of them high or critical"
            ),
        )
        return 0
    rows = (
        [row for row in listing.rows if row.criticality in {"high", "critical"}]
        if critical_only
        else listing.rows
    )
    emit_report(
        context,
        rows,
        ("ASSET", "NAME", "CATEGORY", "CRITICALITY", "LAST SERVICE", "DAYS"),
        lambda row: (
            row.code,
            row.name,
            row.category,
            row.criticality,
            row.last_service_on or "never",
            "-" if row.days_since_service is None else str(row.days_since_service),
        ),
        "every asset is covered",
        totals={"uncovered": len(listing.rows), "critical": listing.critical},
        summary=f"{len(listing.rows)} uncovered, {listing.critical} of them high or critical",
    )
    return 0


@group.command("asset-cost")
@window_options(365, help_text="Window to read the jobs each machine carried.")
@click.pass_obj
def show_asset_cost(context: CliContext, days: int, until: str | None) -> int:
    """What each machine billed and what it cost to keep, worst margin first."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = asset_costs(store, window=span)
    emit_report(
        context,
        report.rows,
        ("ASSET", "NAME", "SITE", "JOBS", "BILLED", "PARTS", "LABOUR", "MARGIN"),
        lambda row: (
            row.code,
            row.name,
            row.site_code,
            str(row.jobs),
            format_money(row.billed_cents),
            format_money(row.parts_cost_cents),
            format_money(row.labour_value_cents),
            format_money(row.margin_cents),
        ),
        "no machine carried a job in the window",
        totals={
            "assets": len(report.rows),
            "jobs": report.jobs,
            "billed_cents": report.billed_cents,
            "cost_cents": report.cost_cents,
            "since": report.since,
        },
        summary=(
            f"{report.jobs} jobs across {len(report.rows)} machines left"
            f" {format_money(report.margin_cents)} since {report.since}"
        ),
    )
    return 0


@group.command("cover-value")
@window_options(365, help_text="Window to read the work done under each contract.")
@click.pass_obj
def show_cover_value(context: CliContext, days: int, until: str | None) -> int:
    """What each contract earns for the machines it looks after, thinnest first."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = cover_values(store, window=span)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "MACHINES", "A YEAR", "PER MACHINE", "JOBS"),
        lambda row: (
            row.code,
            row.customer_code,
            str(row.machines),
            format_money(row.annual_cents),
            format_money(row.fee_per_machine_cents),
            str(row.jobs),
        ),
        "no live contract covers any equipment",
        totals={
            "contracts": len(report.rows),
            "machines": report.machines,
            "annual_cents": report.annual_cents,
            "since": report.since,
        },
        summary=(
            f"{report.machines} machines covered for {format_money(report.annual_cents)} a year"
        ),
    )
    return 0
