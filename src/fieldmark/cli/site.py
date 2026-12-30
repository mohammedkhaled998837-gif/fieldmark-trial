"""Commands for sites."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import customer_option
from fieldmark.cli.output import emit_record, emit_table, render_record
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import locate
from fieldmark.domain.sites import SiteRepository

HEADERS = ("CODE", "NAME", "TIMEZONE", "WINDOW", "CITY", "ID")


@click.group(name="site")
def group() -> None:
    """Manage serviced locations."""


@group.command("add")
@customer_option()
@click.option("--code", required=True, help="Site code, unique within the customer.")
@click.option("--name", required=True, help="Name shown to dispatchers.")
@click.option("--timezone", required=True, help="IANA zone, for example Europe/Berlin.")
@click.option("--address-line1", default=None)
@click.option("--address-line2", default=None)
@click.option("--city", default=None)
@click.option("--region", default=None)
@click.option("--postal-code", default=None)
@click.option("--country", default="", help="Two-letter country code.")
@click.option(
    "--opens",
    "service_window_start",
    default="08:00",
    show_default=True,
    help="Earliest attendance time, HH:MM local.",
)
@click.option(
    "--closes",
    "service_window_end",
    default="18:00",
    show_default=True,
    help="Latest attendance time, HH:MM local.",
)
@click.pass_obj
def add(
    context: CliContext,
    customer_reference: str,
    code: str,
    name: str,
    timezone: str,
    address_line1: str | None,
    address_line2: str | None,
    city: str | None,
    region: str | None,
    postal_code: str | None,
    country: str,
    service_window_start: str,
    service_window_end: str,
) -> int:
    """Add a serviced location to an account."""
    store = context.store(write=True)
    account = resolve_customer(store, customer_reference)
    created = SiteRepository(store).create(
        customer_id=account.id,
        code=code,
        name=name,
        timezone=timezone,
        address_line1=address_line1,
        address_line2=address_line2,
        city=city,
        region=region,
        postal_code=postal_code,
        country=country,
        service_window_start=service_window_start,
        service_window_end=service_window_end,
    )
    sentence = f"created site {created.code} ({created.id}) for {account.code}"
    emit_record(context, data=asdict(created), sentence=sentence)
    return 0


@group.command("list")
@customer_option()
@click.pass_obj
def list_sites(context: CliContext, customer_reference: str) -> int:
    """List the sites of one account."""
    store = context.store()
    account = resolve_customer(store, customer_reference)
    sites = SiteRepository(store).list_for_customer(account.id)
    emit_table(
        context,
        sites,
        HEADERS,
        lambda item: (
            item.code,
            item.name,
            item.timezone,
            f"{item.service_window_start}-{item.service_window_end}",
            item.city or "-",
            item.id,
        ),
        f"{account.code} has no sites yet",
    )
    return 0


@group.command("show")
@customer_option()
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, customer_reference: str, reference: str) -> int:
    """Show one site by id or by its code within the customer."""
    _, location = locate(context.store(), customer_reference, reference)
    fields = asdict(location)
    emit_record(context, data=fields, sentence=render_record(dict(fields)))
    return 0


@group.command("set-window")
@customer_option()
@click.argument("reference")
@click.option("--opens", required=True, help="Earliest attendance time, HH:MM local.")
@click.option("--closes", required=True, help="Latest attendance time, HH:MM local.")
@click.pass_obj
def set_window(
    context: CliContext, customer_reference: str, reference: str, opens: str, closes: str
) -> int:
    """Change the hours a technician may attend a site."""
    store = context.store(write=True)
    _, location = locate(store, customer_reference, reference)
    updated = SiteRepository(store).set_service_window(location.id, start=opens, end=closes)
    sentence = (
        f"{updated.code} now opens at {updated.service_window_start} "
        f"and closes at {updated.service_window_end}"
    )
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0
