"""The places stock can stand: warehouses and vans."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record
from fieldmark.cli.resolve import technician as resolve_technician
from fieldmark.cli.stock import group
from fieldmark.domain.inventory import InventoryRepository


@group.command("add-location")
@click.option("--code", required=True, help="Location code, unique in the database.")
@click.option("--name", required=True, help="What the place is called.")
@click.option("--kind", required=True, type=click.Choice(("warehouse", "van")))
@click.option(
    "--technician", "technician_reference", default=None, help="The technician whose van this is."
)
@click.pass_obj
def add_location(
    context: CliContext, code: str, name: str, kind: str, technician_reference: str | None
) -> int:
    """Add a shelf or a van."""
    store = context.store(write=True)
    technician_id = None
    if technician_reference is not None:
        technician_id = resolve_technician(store, technician_reference).id
    created = InventoryRepository(store).add_location(
        code=code, name=name, kind=kind, technician_id=technician_id
    )
    sentence = f"added {created.code} ({created.kind})"
    emit_record(context, data=asdict(created), sentence=sentence)
    return 0
