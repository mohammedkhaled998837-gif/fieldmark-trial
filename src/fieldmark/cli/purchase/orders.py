"""The orders raised on a supplier, and what comes back on them."""

from __future__ import annotations

from dataclasses import asdict
from typing import cast

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_document, emit_record, emit_table
from fieldmark.cli.purchase import group
from fieldmark.cli.report.helpers import parse_day
from fieldmark.cli.resolve import part as resolve_part
from fieldmark.cli.resolve import required
from fieldmark.cli.resolve import stock_location as resolve_location
from fieldmark.db.store import Store
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.purchasing import PurchaseOrder, Purchasing
from fieldmark.money import format_money, parse_cents

ORDER_HEADERS = ("NUMBER", "STATUS", "ORDERED", "RECEIVED", "VALUE", "ID")
LINE_HEADERS = ("PART", "QUANTITY", "UNIT COST", "AMOUNT")


@group.command("raise")
@click.option("--number", required=True, help="Order number, unique in the database.")
@click.option("--supplier", "supplier_code", required=True, help="Supplier code.")
@click.option(
    "--line",
    "lines",
    multiple=True,
    required=True,
    help="PART:QUANTITY:COST, for example FILT-1:5:18.00.",
)
@click.option("--note", default=None, help="Anything the supplier should know.")
@click.pass_obj
def raise_order(
    context: CliContext, number: str, supplier_code: str, lines: tuple[str, ...], note: str | None
) -> int:
    """Raise a draft order with one line per --line."""
    store = context.store(write=True)
    buying = Purchasing(store)
    supplier = buying.find_supplier(supplier_code)
    if supplier is None:
        raise click.UsageError(f"no supplier with code {supplier_code}")
    prepared: list[tuple[str, int, int]] = []
    for line in lines:
        part_reference, quantity, cost = line.split(":")
        prepared.append(
            (
                resolve_part(store, part_reference).id,
                int(quantity),
                parse_cents(cost, field="cost"),
            )
        )
    order = buying.raise_order(number=number, supplier_id=supplier.id, lines=prepared, note=note)
    sentence = f"raised {order.number} worth {format_money(buying.value_cents(order.id))}"
    emit_record(context, data=asdict(order), sentence=sentence)
    return 0


def _show_orders(
    context: CliContext, buying: Purchasing, orders: list[PurchaseOrder], *, empty: str
) -> None:
    """Show a list of orders with what each is worth."""
    emit_table(
        context,
        orders,
        ORDER_HEADERS,
        lambda order: (
            order.number,
            order.status,
            order.ordered_on or "-",
            order.received_on or "-",
            format_money(buying.value_cents(order.id)),
            order.id,
        ),
        empty,
    )


@group.command("orders")
@click.option(
    "--status", default=None, type=click.Choice(("draft", "ordered", "received", "cancelled"))
)
@click.pass_obj
def list_orders(context: CliContext, status: str | None) -> int:
    """List purchase orders, newest number last."""
    store = context.store()
    buying = Purchasing(store)
    _show_orders(context, buying, buying.orders(status=status), empty="no purchase orders")
    return 0


@group.command("send")
@click.argument("number")
@click.option("--on", "on_date", default=None, help="The day it went out, YYYY-MM-DD.")
@click.pass_obj
def send(context: CliContext, number: str, on_date: str | None) -> int:
    """Mark an order as sent to the supplier, on the day it went out."""
    buying = Purchasing(context.store(write=True))
    found = buying.find_order(number)
    if found is None:
        raise click.UsageError(f"no order with number {number}")
    sent = buying.mark_ordered(
        found.id, ordered_on=parse_day(on_date).isoformat() if on_date else None
    )
    emit_record(
        context,
        data=asdict(sent),
        sentence=f"{sent.number} went out on {sent.ordered_on}",
    )
    return 0


@group.command("receive")
@click.argument("number")
@click.option("--location", "location_reference", required=True, help="Shelf the parts arrive on.")
@click.pass_obj
def receive(context: CliContext, number: str, location_reference: str) -> int:
    """Book everything on the order onto a shelf."""
    store = context.store(write=True)
    buying = Purchasing(store)
    found = buying.find_order(number)
    if found is None:
        raise click.UsageError(f"no order with number {number}")
    location = resolve_location(store, location_reference)
    received = buying.receive(found.id, location_id=location.id)
    emit_record(
        context,
        data=asdict(received),
        sentence=f"{received.number} received into {location.code}",
    )
    return 0


@group.command("cancel")
@click.argument("number")
@click.option("--reason", required=True, help="Why the order is called off.")
@click.pass_obj
def cancel(context: CliContext, number: str, reason: str) -> int:
    """Call an order off before anything arrives."""
    buying = Purchasing(context.store(write=True))
    found = buying.find_order(number)
    if found is None:
        raise click.UsageError(f"no order with number {number}")
    cancelled = buying.cancel(found.id, reason=reason)
    emit_record(
        context,
        data=asdict(cancelled),
        sentence=f"{cancelled.number} is now {cancelled.status}",
    )
    return 0


@group.command("suggest")
@click.option("--supplier", "supplier_code", default=None, help="Only this supplier.")
@click.pass_obj
def suggest(context: CliContext, supplier_code: str | None) -> int:
    """Raise draft orders for everything at or below its reorder point."""
    store = context.store(write=True)
    buying = Purchasing(store)
    _show_orders(
        context,
        buying,
        buying.suggest(supplier_code=supplier_code),
        empty="nothing is at its reorder point",
    )
    return 0


@group.command("set-supplier")
@click.argument("sku")
@click.option("--supplier", "supplier_code", required=True, help="Supplier code.")
@click.pass_obj
def set_supplier(context: CliContext, sku: str, supplier_code: str) -> int:
    """Name the supplier a part is usually bought from."""
    store = context.store(write=True)
    buying = Purchasing(store)
    supplier = buying.find_supplier(supplier_code)
    if supplier is None:
        raise click.UsageError(f"no supplier with code {supplier_code}")
    part = resolve_part(store, sku)
    InventoryRepository(store).set_supplier(part.id, supplier_id=supplier.id)
    emit_record(
        context,
        data={"part": part.sku, "supplier": supplier.code},
        sentence=f"{part.sku} is bought from {supplier.code}",
    )
    return 0


@group.command("show")
@click.argument("number")
@click.pass_obj
def show(context: CliContext, number: str) -> int:
    """Show one order with its lines and what it is worth."""
    store = context.store()
    buying = Purchasing(store)
    found = _by_number(store, number)
    emit_document(
        context,
        found,
        f"{found.number} {found.status}",
        buying.lines(found.id),
        LINE_HEADERS,
        lambda line: (
            line.part_id,
            str(line.quantity),
            format_money(line.unit_cost_cents),
            format_money(line.amount_cents),
        ),
        format_money(buying.value_cents(found.id)),
        "this order has no lines",
    )
    return 0


def _by_number(store: Store, number: str) -> PurchaseOrder:
    """Find an order by its number, or say there is none."""
    return cast(
        PurchaseOrder,
        required(Purchasing(store).find_order(number), kind="order", reference=number),
    )
