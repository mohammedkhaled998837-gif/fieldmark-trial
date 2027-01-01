"""Parts, where they stand, and what is promised to which job.

# The reservation mixin declares the calls it makes on this class; pylint reads
# those declarations as functions that return nothing.
# pylint: disable=assignment-from-no-return

Stock is the sum of its moves: nothing stores an on-hand figure, because a
stored figure can disagree with the history that produced it. What a job needs
is held in a reservation, so a part cannot be promised to two jobs at once and
then found missing on the day.
"""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from fieldmark.clock import format_instant, local_day
from fieldmark.db.store import Store
from fieldmark.domain.inventory_catalogue import InventoryCatalogue
from fieldmark.domain.inventory_reservations import InventoryReservations
from fieldmark.domain.inventory_types import (
    CLOSED_WORK_ORDERS,
    ENTITY,
    LOCATION_KINDS,
    MOVE_KINDS,
    RESERVATION_STATES,
    UNITS,
    Part,
    Reservation,
    StockLocation,
)
from fieldmark.domain.stock_cost import share, shelf_cost
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    optional_text,
)
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.ids import PART

__all__ = [
    "CLOSED_WORK_ORDERS",
    "ENTITY",
    "LOCATION_KINDS",
    "MOVE_KINDS",
    "RESERVATION_STATES",
    "UNITS",
    "InventoryRepository",
    "Part",
    "Reservation",
    "StockLocation",
]


class InventoryRepository(InventoryReservations, InventoryCatalogue):
    """The shelves, the moves and the reservations, on the catalogue next door."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._orders = WorkOrderRepository(store)
        self._technicians = TechnicianRepository(store)

    def _refuse_a_van_off_the_road(self, place: StockLocation, signed: int) -> None:
        """Stock cannot be put on the van of somebody who no longer works here.

        A van is a shelf that travels with a person. Stock moved onto the van of
        a leaver leaves the warehouse books, counts as held on the shelf page,
        and is found again months later in a yard nobody looks at. Nothing lands
        on a van that is off the road; the shelf it came from keeps it instead.
        """
        if signed <= 0 or place.kind != "van" or place.technician_id is None:
            return
        technician = TechnicianRepository(self._store).get(place.technician_id)
        if technician.status != "active":
            raise ConflictError(
                "stock cannot go onto the van of an inactive technician",
                location_id=place.id,
                technician_id=technician.id,
                status=technician.status,
            )

    def _refuse_a_correction_below_the_promises(
        self, part_id: str, location_id: str, kind: str, signed: int
    ) -> None:
        """A typed correction cannot take the shelf below what a job is promised.

        The promise would stand with nothing behind it, and the technician would
        arrive to find the shelf short. A stocktake that really found less is
        recorded with ``count``, which says so on the record; a typed adjustment
        is a correction somebody made up.
        """
        if kind != "adjustment" or signed >= 0:
            return
        free = self.available(part_id, location_id)
        if free + signed < 0:
            raise ConflictError(
                "that correction would leave less than a job is promised",
                part_id=part_id,
                location_id=location_id,
                available=free,
            )

    def _refuse_a_cost_on_a_move_out(self, kind: str, unit_cost_cents: int | None) -> None:
        """Only stock arriving carries a price; stock leaving is costed as it stands.

        A receipt is where a delivery note's price lands, because the catalogue
        price is not always what the supplier charged. An issue or a transfer out
        has no price of its own: the part already has one, and a figure typed on
        the way out would rewrite what the job was costed at and what the shelf
        still holds, without any delivery behind it.
        """
        if unit_cost_cents is None or kind not in {"issue", "transfer_out"}:
            return
        raise ValidationError(
            "only a receipt can carry a cost; stock leaving is costed as it stands",
            field="unit_cost_cents",
            kind=kind,
        )

    def _refuse_a_move_from_the_future(self, recorded_on: date | None) -> None:
        """Stock leaves when it leaves, so a move cannot be dated ahead.

        A receipt or an issue written for a day to come is counted at once:
        the shelf shows the parts gone, the job it was issued to is costed for
        stock nobody has fitted, and the month the move is reported in is not
        the month it happened. The whole of today is allowed, because a move is
        usually written the evening it was made.
        """
        if recorded_on is None:
            return
        today = local_day(self._store.clock.now(), self._store.zone)
        if recorded_on > today:
            raise ValidationError(
                "a stock move cannot be dated after today",
                field="recorded_on",
                latest=today.isoformat(),
            )

    def record_move(
        self,
        *,
        part_id: str,
        location_id: str,
        kind: str,
        quantity: int,
        work_order_id: str | None = None,
        note: str | None = None,
        unit_cost_cents: int | None = None,
        recorded_on: date | None = None,
        transfer_value: int | None = None,
    ) -> int:
        """Move stock, returning the on-hand figure afterwards.

        The sign is decided by the kind of move, not by the caller: a receipt
        adds, an issue takes away, and an adjustment carries its own sign. A
        receipt can carry the cost it actually arrived at, and the day it
        arrived, because a supplier raises a price on the delivery note and the
        stock that lands is not always the catalogue price.
        """
        part = self.get(part_id)
        place = self._location(location_id)
        chosen_kind = check_choice(kind, field="kind", allowed=MOVE_KINDS)
        signed = _signed_quantity(chosen_kind, quantity, note)
        self._refuse_a_van_off_the_road(place, signed)
        self._refuse_a_correction_below_the_promises(part_id, place.id, chosen_kind, signed)
        self._refuse_a_move_from_the_future(recorded_on)
        self._refuse_a_cost_on_a_move_out(chosen_kind, unit_cost_cents)
        cost = (
            part.unit_cost_cents
            if unit_cost_cents is None
            else check_integer(unit_cost_cents, field="cost", minimum=0)
        )
        recorded_at = format_instant(
            self._store.clock.now()
            if recorded_on is None
            else datetime.combine(recorded_on, time(), tzinfo=ZoneInfo(self._store.zone))
        )
        with self._store.write(ENTITY):
            # The job's state and the part still being on the catalogue are read
            # inside the write that lands the move: read first, a job closed or a
            # part retired in between still took stock, and the shelf was valued
            # for something no job would ever be quoted.
            if work_order_id is not None:
                order = self._orders.get(work_order_id)
                if order.status in CLOSED_WORK_ORDERS:
                    raise ConflictError(
                        "a closed job cannot take more stock",
                        id=work_order_id,
                        status=order.status,
                    )
            if chosen_kind == "receipt" and not self.get(part_id).active:
                # Retiring takes a part off the catalogue. A receipt after it
                # puts money back on a shelf the book has stopped selling from.
                raise ConflictError(
                    "a retired part cannot take stock", part_id=part_id, kind=chosen_kind
                )
            value = abs(signed) * cost
            if signed < 0 or chosen_kind == "adjustment":
                value = shelf_cost(self._store, part_id, location_id, abs(signed), cost)
            elif chosen_kind == "transfer_in" and transfer_value is not None:
                value = transfer_value
            move_id = self._store.ids.new(PART)
            self._store.execute(
                "INSERT INTO stock_moves (id, part_id, location_id, kind, quantity,"
                " work_order_id, note, recorded_at, created_at, unit_cost_cents,extended_cents)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    move_id,
                    part_id,
                    location_id,
                    chosen_kind,
                    signed,
                    work_order_id,
                    optional_text(note, field="note", maximum=500),
                    recorded_at,
                    format_instant(self._store.clock.now()),
                    share(value, abs(signed), 1),
                    -value if signed < 0 else value,
                ),
            )
            on_hand = self.on_hand(part_id, location_id)
            if on_hand < 0:
                raise ConflictError(
                    "that move would take the shelf below zero",
                    part_id=part_id,
                    location_id=location_id,
                    on_hand=on_hand,
                )
            self._store.audit(
                "stock.moved",
                ENTITY,
                move_id,
                {
                    "part_id": part_id,
                    "location_id": location_id,
                    "kind": chosen_kind,
                    "quantity": signed,
                },
            )
        return on_hand

    def correct_receipt(
        self, entry: str, *, quantity: int | None, cost: int | None, reason: str
    ) -> int:
        """Post only the difference today, leaving earlier moves and jobs intact."""
        from fieldmark.domain.validation import require_text

        clean = require_text(reason, field="reason", maximum=500)
        with self._store.transaction():
            row = self._store.query_one("SELECT * FROM current_receipts WHERE id=?", (entry,))
            if not row:
                raise ConflictError(
                    "Unknown receipt. Use stock receipts --part SKU --location CODE"
                )
            part, place = row.text("part_id"), row.text("location_id")
            units = (
                row.integer("units")
                if quantity is None
                else check_integer(quantity, field="quantity", minimum=0)
            )
            price = (
                row.integer("cost")
                if cost is None
                else check_integer(cost, field="cost", minimum=0)
            )
            delta = units - row.integer("units")
            value = units * price - row.integer("units") * row.integer("cost")
            if not delta and not value:
                raise ConflictError(
                    f"No change. Use stock correct-receipt {entry} "
                    "with a changed --quantity or --cost and --reason TEXT"
                )
            self._refuse_a_van_off_the_road(self._location(place), delta)
            self._refuse_a_correction_below_the_promises(part, place, "adjustment", delta)
            if delta > 0 and not self.get(part).active:
                raise ConflictError("Retired part. Check stock parts for the current code")
            left = self.on_hand(part, place) + delta
            balance = (
                self._store.count(
                    "SELECT sum(value_cents) FROM stock_ledger WHERE part_id=? AND location_id=?",
                    (part, place),
                )
                + value
            )
            if balance < 0 or (left == 0 and balance):
                raise ConflictError(
                    "The remaining stock cannot carry that cost change. "
                    "Check stock receipts --part SKU --location CODE and report stock-moves"
                )
            self._store.execute(
                """INSERT INTO receipt_changes(receipt_id,quantity,cost,
                   delta_units,delta_value,recorded_at,reason) VALUES(?,?,?,?,?,?,?)""",
                (entry, units, price, delta, value, format_instant(self._store.clock.now()), clean),
            )
            self._store.audit(
                "stock.receipt_corrected",
                ENTITY,
                entry,
                {"units": units, "cost_cents": price, "reason": clean, "change_cents": value},
            )
            return value

    def on_hand(self, part_id: str, location_id: str) -> int:
        """How many of a part stand in one place, as the sum of its moves."""
        return self._store.count(
            "SELECT coalesce(sum(quantity), 0) FROM stock_ledger"
            " WHERE part_id = ? AND location_id = ?",
            (part_id, location_id),
        )

    def available(self, part_id: str, location_id: str) -> int:
        """On hand, less what is already promised to a job."""
        held = self._store.count(
            "SELECT coalesce(sum(quantity), 0) FROM part_reservations"
            " WHERE part_id = ? AND location_id = ? AND status = 'held'",
            (part_id, location_id),
        )
        return self.on_hand(part_id, location_id) - held

    def count(
        self, part_id: str, location_id: str, *, counted: int, note: str | None = None
    ) -> tuple[int, int]:
        """Record what a stocktake found, adjusting the balance to match.

        Counting is the only way the ledger learns it was wrong: the difference
        between the expected balance and the counted one becomes an adjustment,
        so the shelf and the book agree again. A count that matches changes
        nothing and says so rather than writing an empty move.
        """
        self.get(part_id)
        found = check_integer(counted, field="counted", minimum=0)
        with self._store.transaction():
            # The balance the count is measured against is read inside the
            # transaction that writes the adjustment: read first, a receipt or
            # an issue landing between the reading and the write turned the
            # difference into stock nobody counted.
            part = self.get(part_id)
            if not part.active:
                # A retired part is one the book has stopped selling, so a
                # stocktake that finds some is a write-off to record rather than a
                # balance to keep: counting it back in hides stock nobody will use.
                raise ConflictError("a retired part is not counted back in", part_id=part_id)
            place = self._location(location_id)
            expected = self.on_hand(part_id, location_id)
            difference = found - expected
            if difference > 0:
                # Counting more onto a van that is off the road puts stock where
                # it cannot be fitted, and the shelf it came from has lost it. The
                # move path already refuses a raise there; the stocktake asks the
                # same.
                self._refuse_a_van_off_the_road(place, difference)
            if difference == 0:
                raise ConflictError(
                    "the count matches the book, so there is nothing to adjust",
                    part=part.sku,
                    on_hand=expected,
                )
            self.record_move(
                part_id=part_id,
                location_id=location_id,
                kind="adjustment",
                quantity=difference,
                note=optional_text(note, field="note", maximum=500) or f"stocktake counted {found}",
            )
        return expected, difference

    def transfer(
        self, part_id: str, *, from_location_id: str, to_location_id: str, quantity: int
    ) -> tuple[int, int]:
        """Move stock between two places, both legs in one transaction.

        Either both sides of the move land or neither does: a shelf that lost
        stock while the van never gained it is worse than a refused transfer.
        """
        if from_location_id == to_location_id:
            raise ValidationError("a transfer needs two different places", field="to_location_id")
        with self._store.write(ENTITY):
            if not self.get(part_id).active:
                # A retired part is off the catalogue: moving what is left of it
                # between places keeps money on a shelf the book has stopped
                # selling from. What is there is written off with a stocktake,
                # not shuffled. Read inside the write, so a part retired between
                # the check and the move is still refused.
                raise ConflictError(
                    "a retired part cannot be moved between places", part_id=part_id
                )
            free = self.available(part_id, from_location_id)
            if free < check_integer(quantity, field="quantity", minimum=1):
                # What is promised to a job is not stock the shelf can spare: a
                # transfer that takes it leaves the promise standing and the
                # shelf empty, and the technician arrives to find nothing.
                raise ConflictError(
                    "that shelf has not got that many free parts: they are promised to a job",
                    part_id=part_id,
                    location_id=from_location_id,
                    available=free,
                )
            value = shelf_cost(self._store, part_id, from_location_id, quantity, 0)
            out = self.record_move(
                part_id=part_id,
                location_id=from_location_id,
                kind="transfer_out",
                quantity=quantity,
            )
            into = self.record_move(
                part_id=part_id,
                location_id=to_location_id,
                kind="transfer_in",
                transfer_value=value,
                quantity=quantity,
            )
        return out, into

    def _refuse_parts_for_a_cancelled_contract(self, order: WorkOrder) -> None:
        """A job under a contract that was cancelled is work the book let go.

        Cancelling ends the cover the job was booked under. Parts promised after
        it would be fitted against a promise nobody is paying for, and their
        cost would land on a contract with no period left to bill it in.
        """
        if order.contract_id is None:
            return
        row = self._store.query_one(
            "SELECT status FROM service_contracts WHERE id = ?", (order.contract_id,)
        )
        if row is not None and row.text("status") == "cancelled":
            raise ConflictError(
                "a job under a cancelled contract cannot take parts",
                work_order_id=order.id,
                contract_id=order.contract_id,
            )


def _signed_quantity(chosen_kind: str, quantity: int, note: str | None) -> int:
    """Only counts take a signed quantity from the desk."""
    floor = -1_000_000 if chosen_kind == "adjustment" else 0
    amount = check_integer(quantity, field="quantity", minimum=floor)
    if chosen_kind == "adjustment":
        if amount == 0:
            raise ValidationError("an adjustment must move at least one unit", field="quantity")
        if optional_text(note, field="note", maximum=500) is None:
            raise ValidationError("an adjustment needs a note saying why", field="note")
        signed = amount
    else:
        if amount == 0:
            raise ValidationError("a move must move at least one unit", field="quantity")
        signed = -amount if chosen_kind in {"issue", "transfer_out"} else amount
    return signed
