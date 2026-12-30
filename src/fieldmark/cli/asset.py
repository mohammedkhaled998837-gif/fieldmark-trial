"""Commands for the equipment itself."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import customer_option, site_option
from fieldmark.cli.output import emit_record, emit_table, emit_text, render_record
from fieldmark.cli.resolve import asset as resolve_asset
from fieldmark.cli.resolve import locate
from fieldmark.domain.asset_history import asset_history
from fieldmark.domain.assets import AssetRepository

HEADERS = ("CODE", "NAME", "CATEGORY", "CRITICALITY", "STATUS", "METER", "ID")


@click.group(name="asset")
def group() -> None:
    """Manage equipment at a site."""


@group.command("add")
@customer_option()
@site_option()
@click.option("--code", required=True, help="Asset tag, unique within the site.")
@click.option("--name", required=True, help="What the equipment is called.")
@click.option("--category", required=True, help="Equipment class, for example chiller.")
@click.option("--manufacturer", default=None)
@click.option("--model", default=None)
@click.option("--serial-number", default=None)
@click.option("--installed-on", default=None, help="Installation date, YYYY-MM-DD.")
@click.option("--warranty-until", default=None, help="Warranty end date, YYYY-MM-DD.")
@click.option(
    "--criticality",
    default="normal",
    show_default=True,
    type=click.Choice(("low", "normal", "high", "critical")),
)
@click.pass_obj
def add(
    context: CliContext,
    customer_reference: str,
    site_reference: str,
    code: str,
    name: str,
    category: str,
    manufacturer: str | None,
    model: str | None,
    serial_number: str | None,
    installed_on: str | None,
    warranty_until: str | None,
    criticality: str,
) -> int:
    """Register a piece of equipment."""
    store = context.store(write=True)
    _, location = locate(store, customer_reference, site_reference)
    created = AssetRepository(store).create(
        site_id=location.id,
        code=code,
        name=name,
        category=category,
        manufacturer=manufacturer,
        model=model,
        serial_number=serial_number,
        installed_on=installed_on,
        warranty_until=warranty_until,
        criticality=criticality,
    )
    sentence = f"registered asset {created.code} ({created.id}) at {location.code}"
    emit_record(context, data=asdict(created), sentence=sentence)
    return 0


@group.command("list")
@customer_option()
@site_option()
@click.pass_obj
def list_assets(context: CliContext, customer_reference: str, site_reference: str) -> int:
    """List the equipment at one site."""
    store = context.store()
    _, location = locate(store, customer_reference, site_reference)
    assets = AssetRepository(store).list_for_site(location.id)
    emit_table(
        context,
        assets,
        HEADERS,
        lambda item: (
            item.code,
            item.name,
            item.category,
            item.criticality,
            item.status,
            str(item.meter_reading),
            item.id,
        ),
        f"no equipment registered at {location.code}",
    )
    return 0


@group.command("show")
@customer_option()
@site_option()
@click.argument("reference")
@click.pass_obj
def show(context: CliContext, customer_reference: str, site_reference: str, reference: str) -> int:
    """Show one asset by id or by its tag within the site."""
    store = context.store()
    _, location = locate(store, customer_reference, site_reference)
    fields = asdict(resolve_asset(store, location.id, reference))
    emit_record(context, data=fields, sentence=render_record(dict(fields)))
    return 0


@group.command("meter")
@customer_option()
@site_option()
@click.argument("reference")
@click.option("--reading", type=int, required=True, help="The meter value now shown on the unit.")
@click.pass_obj
def meter(
    context: CliContext, customer_reference: str, site_reference: str, reference: str, reading: int
) -> int:
    """Record a meter reading, which may only move forward."""
    store = context.store(write=True)
    _, location = locate(store, customer_reference, site_reference)
    found = resolve_asset(store, location.id, reference)
    updated = AssetRepository(store).record_meter_reading(found.id, reading)
    sentence = f"{updated.code} now reads {updated.meter_reading}"
    emit_record(context, data=asdict(updated), sentence=sentence)
    return 0


@group.command("status")
@customer_option()
@site_option()
@click.argument("reference")
@click.option(
    "--to", "status", required=True, type=click.Choice(("in_service", "out_of_service", "retired"))
)
@click.pass_obj
def change_status(
    context: CliContext, customer_reference: str, site_reference: str, reference: str, status: str
) -> int:
    """Move an asset between service states."""
    store = context.store(write=True)
    _, location = locate(store, customer_reference, site_reference)
    found = resolve_asset(store, location.id, reference)
    updated = AssetRepository(store).change_status(found.id, status)
    emit_record(context, data=asdict(updated), sentence=f"{updated.code} is now {updated.status}")
    return 0


@group.command("history")
@customer_option()
@site_option()
@click.argument("reference")
@click.option("--limit", type=int, default=20, show_default=True, help="Most entries to show.")
@click.pass_obj
def history(
    context: CliContext,
    customer_reference: str,
    site_reference: str,
    reference: str,
    limit: int,
) -> int:
    """What has been done to this machine, newest first."""
    store = context.store()
    _, location = locate(store, customer_reference, site_reference)
    asset = resolve_asset(store, location.id, reference)
    found = asset_history(store, asset.id, limit=limit)
    emit_table(
        context,
        found.entries,
        ("WHEN", "KIND", "REFERENCE", "DETAIL"),
        lambda entry: (entry.when, entry.kind, entry.reference, entry.detail),
        f"nothing recorded against {found.code} yet",
    )
    emit_text(
        context,
        f"{found.code} {found.name}: {len(found.entries)} entries, {found.open_jobs} still open",
    )
    return 0
