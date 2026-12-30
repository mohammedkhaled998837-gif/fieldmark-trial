"""Who the business buys from."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record, emit_table
from fieldmark.cli.purchase import group
from fieldmark.domain.purchasing import Purchasing

SUPPLIER_HEADERS = ("CODE", "NAME", "EMAIL", "LEAD DAYS", "ID")


@group.command("add-supplier")
@click.option("--code", required=True, help="Supplier code, unique in the database.")
@click.option("--name", required=True, help="Who the business buys from.")
@click.option("--email", default=None, help="Where orders are sent.")
@click.option(
    "--lead-days", type=int, default=7, show_default=True, help="Days they usually take to deliver."
)
@click.pass_obj
def add_supplier(
    context: CliContext, code: str, name: str, email: str | None, lead_days: int
) -> int:
    """Add a supplier."""
    created = Purchasing(context.store(write=True)).add_supplier(
        code=code, name=name, email=email, lead_days=lead_days
    )
    emit_record(context, data=asdict(created), sentence=f"added supplier {created.code}")
    return 0


@group.command("suppliers")
@click.pass_obj
def list_suppliers(context: CliContext) -> int:
    """List the suppliers."""
    suppliers = Purchasing(context.store()).suppliers()
    emit_table(
        context,
        suppliers,
        SUPPLIER_HEADERS,
        lambda supplier: (
            supplier.code,
            supplier.name,
            supplier.email or "-",
            str(supplier.lead_days),
            supplier.id,
        ),
        "no suppliers yet",
    )
    return 0
