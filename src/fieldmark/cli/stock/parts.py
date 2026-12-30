"""The part catalogue, and what it is worth."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_collection, emit_record, emit_table
from fieldmark.cli.resolve import part as resolve_part
from fieldmark.cli.stock import group
from fieldmark.domain.inventory import UNITS, InventoryRepository
from fieldmark.money import format_money, parse_cents

PART_HEADERS = ("SKU", "NAME", "UNIT", "COST", "PRICE", "REORDER", "ID")
REORDER_HEADERS = ("SKU", "NAME", "ON HAND", "REORDER POINT")


@group.command("add-part")
@click.option("--sku", required=True, help="Stock code, unique in the database.")
@click.option("--name", required=True, help="What the part is called.")
@click.option("--category", required=True, help="Part family, for example motor.")
@click.option("--cost", required=True, help="What it costs you, for example 42.00.")
@click.option("--price", required=True, help="What you charge for it, for example 65.00.")
@click.option("--unit", default="each", show_default=True, type=click.Choice(UNITS))
@click.option(
    "--reorder-point",
    type=int,
    default=0,
    show_default=True,
    help="Stock level at which to reorder.",
)
@click.option(
    "--allow-below-cost",
    "allow_below_cost",
    is_flag=True,
    help="Price it under cost on purpose, which is a loss on every unit.",
)
@click.pass_obj
def add_part(
    context: CliContext,
    sku: str,
    name: str,
    category: str,
    cost: str,
    price: str,
    unit: str,
    reorder_point: int,
    allow_below_cost: bool,
) -> int:
    """Add a part to the catalogue."""
    created = InventoryRepository(context.store(write=True)).add_part(
        sku=sku,
        name=name,
        category=category,
        unit_cost_cents=parse_cents(cost, field="cost"),
        sell_price_cents=parse_cents(price, field="price"),
        unit=unit,
        reorder_point=reorder_point,
        allow_below_cost=allow_below_cost,
    )
    sentence = f"added {created.sku} at {format_money(created.sell_price_cents)}"
    emit_record(context, data=asdict(created), sentence=sentence)
    return 0


@group.command("parts")
@click.pass_obj
def list_parts(context: CliContext) -> int:
    """List the catalogue."""
    parts = InventoryRepository(context.store()).list_parts()
    emit_table(
        context,
        parts,
        PART_HEADERS,
        lambda item: (
            item.sku,
            item.name,
            item.unit,
            format_money(item.unit_cost_cents),
            format_money(item.sell_price_cents),
            str(item.reorder_point),
            item.id,
        ),
        "no parts in the catalogue",
    )
    return 0


@group.command("valuation")
@click.pass_obj
def valuation(context: CliContext) -> int:
    """What the whole stock is worth at cost."""
    total = InventoryRepository(context.store()).valuation_cents()
    emit_record(
        context,
        data={"valuation_cents": total},
        sentence=f"stock is worth {format_money(total)} at cost",
    )
    return 0


@group.command("reorder")
@click.pass_obj
def reorder(context: CliContext) -> int:
    """Parts whose total stock has reached their reorder point."""
    low = InventoryRepository(context.store()).below_reorder_point()
    emit_collection(
        context,
        records=[{"sku": part.sku, "on_hand": on_hand} for part, on_hand in low],
        headers=REORDER_HEADERS,
        rows=[
            (part.sku, part.name, str(on_hand), str(part.reorder_point)) for part, on_hand in low
        ],
        empty="nothing at its reorder point",
    )
    return 0


@group.command("retire")
@click.argument("reference")
@click.pass_obj
def retire(context: CliContext, reference: str) -> int:
    """Take a part off the catalogue once nothing of it is left."""
    store = context.store(write=True)
    part = resolve_part(store, reference)
    InventoryRepository(store).retire(part.id)
    emit_record(context, data=asdict(part), sentence=f"{part.sku} is off the catalogue")
    return 0
