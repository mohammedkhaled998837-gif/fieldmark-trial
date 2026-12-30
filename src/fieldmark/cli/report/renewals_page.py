"""What falls due: the contracts coming up for renewal."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import dated
from fieldmark.cli.report.helpers import day as _day
from fieldmark.domain.reporting import (
    renewals_by_month,
    renewals_due,
)
from fieldmark.domain.reporting.renewals import renewals_by_customer, renewals_by_notice
from fieldmark.money import format_money


@group.command("renewals")
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=60,
    show_default=True,
    help="How far ahead to look for contract ends.",
)
@click.option("--as-of", "as_of", default=None, help="Day to measure from, YYYY-MM-DD.")
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the endings under the month they fall in.",
)
@click.option(
    "--by-notice",
    "by_notice",
    is_flag=True,
    help="Gather the endings by how long is left to give notice.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the endings under the account that has to say yes.",
)
@click.pass_obj
def show_renewals(
    context: CliContext,
    days: int,
    as_of: str | None,
    by_month: bool,
    by_notice: bool,
    by_customer: bool,
) -> int:
    """Contracts running out soon, and whether notice can still be given."""
    store = context.store()
    listing = dated(store, days=days, as_of=as_of, build=renewals_due)
    if by_customer:
        accounts = renewals_by_customer(store, listing)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "CONTRACTS", "VALUE", "PAST NOTICE", "SOONEST"),
            lambda row: (
                row.customer_code,
                str(row.contracts),
                format_money(row.value_cents),
                str(row.at_risk),
                f"{row.soonest_days} days",
            ),
            "nothing ending in the window",
            totals={
                "accounts": len(accounts),
                "contracts": len(listing.renewals),
                "value_cents": listing.value_cents,
                "at_risk": listing.at_risk,
            },
            summary=(
                f"{len(accounts)} accounts renewing {len(listing.renewals)} contracts,"
                f" {format_money(listing.value_cents)} at stake"
            ),
        )
        return 0
    if by_notice:
        bands = renewals_by_notice(listing, as_of=_day(store, as_of))
        emit_report(
            context,
            bands,
            ("BAND", "CONTRACTS", "VALUE", "SOONEST"),
            lambda row: (
                row.band,
                str(row.contracts),
                format_money(row.value_cents),
                f"{row.soonest_days} days",
            ),
            "nothing ending in the window",
            totals={
                "bands": len(bands),
                "contracts": len(listing.renewals),
                "value_cents": listing.value_cents,
                "at_risk": listing.at_risk,
            },
            summary=(
                f"{len(listing.renewals)} contracts ending,"
                f" {listing.at_risk} past their notice date,"
                f" {format_money(listing.value_cents)} at stake"
            ),
        )
        return 0
    if by_month:
        months = renewals_by_month(listing)
        emit_report(
            context,
            months,
            ("MONTH", "RENEWALS", "VALUE", "AT RISK"),
            lambda row: (
                row.month,
                str(row.renewals),
                format_money(row.value_cents),
                str(row.at_risk),
            ),
            "nothing ending in the window",
            totals={
                "renewals": len(listing.renewals),
                "window_days": listing.window_days,
                "value_cents": listing.value_cents,
                "at_risk": listing.at_risk,
            },
            summary=(
                f"{len(listing.renewals)} endings over {len(months)} months,"
                f" worth {format_money(listing.value_cents)}"
            ),
        )
        return 0
    emit_report(
        context,
        listing.renewals,
        ("CONTRACT", "ENDS", "DAYS LEFT", "PRICE", "NOTICE BY", ""),
        lambda row: (
            row.code,
            row.ends_on,
            str(row.days_left),
            format_money(row.price_cents),
            row.notice_deadline,
            "notice passed" if row.notice_passed else ("auto" if row.auto_renew else ""),
        ),
        "nothing ending in the window",
        totals={
            "renewals": len(listing.renewals),
            "window_days": listing.window_days,
            "value_cents": listing.value_cents,
            "at_risk": listing.at_risk,
        },
        summary=(
            f"{len(listing.renewals)} ending within {listing.window_days} days,"
            f" worth {format_money(listing.value_cents)},"
            f" {listing.at_risk} past their notice date"
        ),
    )
    return 0
