"""The certificates a technician holds, and when they run out.

A certificate is the piece of paper that lets somebody attend certain work, so
the page answers two questions: what runs out next, and who holds what.
"""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import dated
from fieldmark.domain.reporting import (
    certificates_by_month,
    certificates_by_technician,
    expiring_certificates,
)
from fieldmark.domain.reporting.certificates import certificates_by_band, certificates_by_name


@group.command("certificates")
@click.option(
    "--days",
    type=click.IntRange(min=1),
    default=60,
    show_default=True,
    help="How far ahead to look.",
)
@click.option("--as-of", "as_of", default=None, help="Day to measure from, YYYY-MM-DD.")
@click.option(
    "--by-technician",
    "by_technician",
    is_flag=True,
    help="Gather the certificates under the person who holds them.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the certificates under the month they run out.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the certificates by how much cover is left.",
)
@click.option(
    "--by-name",
    "by_name",
    is_flag=True,
    help="Gather the certificates by the permission they grant.",
)
@click.pass_obj
def show_certificates(
    context: CliContext,
    days: int,
    as_of: str | None,
    by_technician: bool,
    by_month: bool,
    by_band: bool,
    by_name: bool,
) -> int:
    """Certificates running out, and the ones already lapsed."""
    listing = dated(context.store(), days=days, as_of=as_of, build=expiring_certificates)
    if by_name:
        kinds = certificates_by_name(listing)
        emit_report(
            context,
            kinds,
            ("CERTIFICATE", "CERTIFICATES", "PEOPLE", "SOONEST"),
            lambda row: (
                row.name,
                str(row.certificates),
                str(row.people),
                f"{row.soonest_days} days",
            ),
            "nothing running out in the window",
            totals={
                "kinds": len(kinds),
                "certificates": len(listing.rows),
                "people": len({row.technician_id for row in listing.rows}),
                "expired": sum(1 for row in listing.rows if row.expired),
            },
            summary=(
                f"{len(listing.rows)} certificates of {len(kinds)} kinds running out,"
                f" {sum(1 for row in listing.rows if row.expired)} already lapsed"
            ),
        )
        return 0
    if by_band:
        bands = certificates_by_band(listing)
        emit_report(
            context,
            bands,
            ("BAND", "CERTIFICATES", "PEOPLE", "SOONEST"),
            lambda row: (
                row.band,
                str(row.certificates),
                str(row.people),
                f"{row.soonest_days} days",
            ),
            "nothing running out in the window",
            totals={
                "bands": len(bands),
                "certificates": len(listing.rows),
                "people": len({row.technician_id for row in listing.rows}),
                "expired": sum(1 for row in listing.rows if row.expired),
            },
            summary=(
                f"{len(listing.rows)} certificates across {len(bands)} bands,"
                f" {sum(1 for row in listing.rows if row.expired)} already lapsed"
            ),
        )
        return 0
    if by_month:
        months = certificates_by_month(listing)
        emit_report(
            context,
            months,
            ("MONTH", "CERTIFICATES", "PEOPLE", "LAPSED"),
            lambda row: (
                row.month,
                str(row.certificates),
                str(row.people),
                str(row.expired),
            ),
            "nothing expiring in the window",
            totals={
                "months": len(months),
                "certificates": len(listing.rows),
                "lapsed": listing.expired,
            },
            summary=(
                f"{len(listing.rows)} certificates over {len(months)} months,"
                f" {listing.expired} already lapsed"
            ),
        )
        return 0
    if by_technician:
        gathered = certificates_by_technician(listing)
        emit_report(
            context,
            gathered,
            ("TECHNICIAN", "NAME", "CERTIFICATES", "LAPSED", "SOONEST", "DAYS"),
            lambda row: (
                row.technician_code,
                row.technician_name,
                str(row.certificates),
                str(row.expired),
                row.soonest_on,
                str(row.soonest_days),
            ),
            "nothing expiring in the window",
            totals={
                "technicians": len(gathered),
                "certificates": len(listing.rows),
                "lapsed": listing.expired,
            },
            summary=(
                f"{len(gathered)} technicians hold {len(listing.rows)} certificates inside"
                f" {days} days, {listing.expired} already lapsed"
            ),
        )
        return 0
    emit_report(
        context,
        listing.rows,
        ("TECHNICIAN", "NAME", "CERTIFICATE", "ISSUER", "EXPIRES", "DAYS"),
        lambda row: (
            row.technician_code,
            row.technician_name,
            row.name,
            row.issuer or "-",
            row.expires_on,
            str(row.days_left),
        ),
        "nothing expiring in the window",
        totals={
            "expiring": len(listing.rows),
            "window_days": listing.window_days,
            "expired": listing.expired,
        },
        summary=(
            f"{len(listing.rows)} expiring within {listing.window_days} days,"
            f" {listing.expired} already lapsed"
        ),
    )
    return 0
