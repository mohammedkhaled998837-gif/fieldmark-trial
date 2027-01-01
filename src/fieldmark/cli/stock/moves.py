"""What moves: transfers, reservations, issues, counts, receipts, adjustments."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record
from fieldmark.cli.report.helpers import parse_day
from fieldmark.cli.resolve import part as resolve_part
from fieldmark.cli.resolve import stock_location as resolve_location
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.cli.stock import group
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.money import parse_cents


@dataclass(frozen=True)
class Movement:
    """One way stock can move, as a row rather than a copy of the same command."""

    name: str
    help: str
    kind: str
    quantity_help: str
    needs_note: bool = False

    def build(self) -> click.Command:
        """Turn the row into the command that records this movement."""

        def callback(
            context: CliContext,
            part_reference: str,
            location_reference: str,
            quantity: int,
            note: str = "",
            cost: str | None = None,
            on: str | None = None,
        ) -> int:
            return _record(
                context,
                self.kind,
                part_reference,
                location_reference,
                quantity,
                note,
                cost=cost,
                on=on,
            )

        parameters: list[click.Parameter] = [
            click.Option(["--part", "part_reference"], required=True, help="Part id or SKU."),
            click.Option(
                ["--location", "location_reference"],
                required=True,
                help="Location id or code.",
            ),
            click.Option(["--quantity"], type=int, required=True, help=self.quantity_help),
        ]
        if self.needs_note:
            parameters.append(
                click.Option(["--note"], required=True, help="Why the count changed.")
            )
        if self.kind == "receipt":
            parameters.append(
                click.Option(
                    ["--cost"], default=None, help="Unit cost it arrived at, for example 18.40."
                )
            )
            parameters.append(
                click.Option(["--on"], default=None, help="The day it arrived, YYYY-MM-DD.")
            )
        return click.Command(
            name=self.name,
            callback=click.pass_obj(callback),
            params=parameters,
            help=self.help,
        )


def _record(
    context: CliContext,
    kind: str,
    part_reference: str,
    location_reference: str,
    quantity: int,
    note: str = "",
    *,
    cost: str | None = None,
    on: str | None = None,
) -> int:
    """Record one movement and report the shelf afterwards."""
    store = context.store(write=True)
    inventory = InventoryRepository(store)
    part = resolve_part(store, part_reference)
    location = resolve_location(store, location_reference)
    on_hand = inventory.record_move(
        part_id=part.id,
        location_id=location.id,
        kind=kind,
        quantity=quantity,
        note=note or None,
        unit_cost_cents=parse_cents(cost, field="cost") if cost is not None else None,
        recorded_on=parse_day(on) if on is not None else None,
    )
    sentence = f"{location.code} now holds {on_hand} of {part.sku}"
    emit_record(context, data={"part": part.sku, "on_hand": on_hand}, sentence=sentence)
    return 0


MOVEMENTS = (
    Movement("receive", "Record stock arriving on a shelf.", "receipt", "How many arrived."),
    Movement(
        "adjust",
        "Correct a stock count, saying why.",
        "adjustment",
        "Signed correction, for example -1.",
        needs_note=True,
    ),
)


for _movement in MOVEMENTS:
    group.add_command(_movement.build())


@group.command("transfer")
@click.option("--part", "part_reference", required=True, help="Part id or SKU.")
@click.option("--from", "from_reference", required=True, help="Place the stock leaves.")
@click.option("--to", "to_reference", required=True, help="Place the stock arrives.")
@click.option("--quantity", type=int, required=True, help="How many to move.")
@click.pass_obj
def transfer(
    context: CliContext,
    part_reference: str,
    from_reference: str,
    to_reference: str,
    quantity: int,
) -> int:
    """Move stock between a shelf and a van, both legs at once."""
    store = context.store(write=True)
    inventory = InventoryRepository(store)
    part = resolve_part(store, part_reference)
    leaving = resolve_location(store, from_reference)
    arriving = resolve_location(store, to_reference)
    left, arrived = inventory.transfer(
        part.id,
        from_location_id=leaving.id,
        to_location_id=arriving.id,
        quantity=quantity,
    )
    sentence = f"{leaving.code} holds {left}, {arriving.code} holds {arrived} of {part.sku}"
    emit_record(
        context,
        data={"part": part.sku, "from_on_hand": left, "to_on_hand": arrived},
        sentence=sentence,
    )
    return 0


@group.command("reserve")
@click.option("--work-order", "work_order_reference", required=True, help="Work order code.")
@click.option("--part", "part_reference", required=True, help="Part id or SKU.")
@click.option("--location", "location_reference", required=True, help="Location id or code.")
@click.option("--quantity", type=int, required=True, help="How many to promise.")
@click.pass_obj
def reserve(
    context: CliContext,
    work_order_reference: str,
    part_reference: str,
    location_reference: str,
    quantity: int,
) -> int:
    """Promise parts to a job."""
    store = context.store(write=True)
    job = resolve_workorder(store, work_order_reference)
    part = resolve_part(store, part_reference)
    location = resolve_location(store, location_reference)
    reservation = InventoryRepository(store).reserve(
        work_order_id=job.id, part_id=part.id, location_id=location.id, quantity=quantity
    )
    sentence = f"held {reservation.quantity} of {part.sku} for {job.code} as {reservation.id}"
    emit_record(context, data=asdict(reservation), sentence=sentence)
    return 0


@group.command("issue")
@click.argument("reservation_id")
@click.pass_obj
def issue(context: CliContext, reservation_id: str) -> int:
    """Fit the reserved parts: the shelf loses them and the job gains them."""
    store = context.store(write=True)
    on_hand = InventoryRepository(store).issue(reservation_id)
    emit_record(
        context,
        data={"reservation": reservation_id, "on_hand": on_hand},
        sentence=f"issued {reservation_id}; the shelf now holds {on_hand}",
    )
    return 0


@group.command("count")
@click.option("--part", "part_reference", required=True, help="Part id or SKU.")
@click.option("--location", "location_reference", required=True, help="Location id or code.")
@click.option("--counted", type=int, required=True, help="What the shelf actually holds.")
@click.option("--note", default=None, help="Why the book was wrong.")
@click.pass_obj
def count(
    context: CliContext,
    part_reference: str,
    location_reference: str,
    counted: int,
    note: str | None,
) -> int:
    """Record a stocktake, adjusting the balance to what was counted."""
    store = context.store(write=True)
    inventory = InventoryRepository(store)
    part = resolve_part(store, part_reference)
    location = resolve_location(store, location_reference)
    expected, difference = inventory.count(part.id, location.id, counted=counted, note=note)
    sentence = (
        f"{location.code} held {expected} of {part.sku}, counted {counted},"
        f" adjusted by {difference}"
    )
    emit_record(
        context,
        data={"part": part.sku, "expected": expected, "counted": counted, "difference": difference},
        sentence=sentence,
    )
    return 0


@group.command("receipts")
@click.option("--part", required=True)
@click.option("--location", required=True)
@click.pass_obj
def receipts(context: CliContext, part: str, location: str) -> int:
    """List receipts with their latest quantity and cost."""
    from fieldmark.cli.output import emit_collection
    from fieldmark.money import format_money

    store = context.store()
    sku = resolve_part(store, part)
    place = resolve_location(store, location)
    rows = store.query_all(
        """SELECT id,desk_day(recorded_at) AS day,units,cost
          FROM current_receipts WHERE part_id=? AND location_id=? ORDER BY recorded_at,id""",
        (sku.id, place.id),
    )
    emit_collection(
        context,
        records=[
            {
                "id": row.text("id"),
                "day": row.text("day"),
                "quantity": row.integer("units"),
                "cost_cents": row.integer("cost"),
            }
            for row in rows
        ],
        headers=("RECEIPT", "DAY", "QUANTITY", "UNIT COST"),
        rows=[
            (r.text("id"), r.text("day"), str(r.integer("units")), format_money(r.integer("cost")))
            for r in rows
        ],
        empty="no receipts here",
    )
    return 0


@group.command("correct-receipt")
@click.argument("entry")
@click.option("--quantity", type=click.IntRange(min=0))
@click.option("--cost")
@click.option("--reason", required=True)
@click.pass_obj
def correct_receipt(
    context: CliContext, entry: str, quantity: int | None, cost: str | None, reason: str
) -> int:
    """Correct a receipt's quantity or unit cost on today's shelf."""
    from fieldmark.money import format_money

    store = context.store(write=True)
    delta = InventoryRepository(store).correct_receipt(
        entry,
        quantity=quantity,
        cost=parse_cents(cost, field="cost") if cost is not None else None,
        reason=reason,
    )
    emit_record(
        context,
        data={"id": entry, "change_cents": delta, "day": store.today().isoformat()},
        sentence=f"{store.today()} receipt {entry} changed shelf value by {format_money(delta)}",
    )
    return 0
