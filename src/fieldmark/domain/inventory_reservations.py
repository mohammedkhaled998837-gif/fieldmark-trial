"""Holding stock for a job, and letting it go again."""

# The declarations below say what this mixin calls on the repository it joins;
# they are not bodies, so pylint reads them as returning nothing.
# pylint: disable=unused-argument,assignment-from-no-return

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.inventory_reads import InventoryReads
from fieldmark.domain.inventory_types import (
    CLOSED_WORK_ORDERS,
    ENTITY,
    Reservation,
)
from fieldmark.domain.stock_cost import fit, share, shelf_cost
from fieldmark.domain.validation import check_integer
from fieldmark.errors import ConflictError
from fieldmark.ids import PART

if TYPE_CHECKING:
    from fieldmark.domain.inventory_types import StockLocation
    from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository


class InventoryReservations(InventoryReads):
    """What a job has been promised out of the shelf or the van."""

    _store: Store
    _orders: WorkOrderRepository

    if TYPE_CHECKING:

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
        ) -> int: ...

        def on_hand(self, part_id: str, location_id: str) -> int: ...

        def available(self, part_id: str, location_id: str) -> int: ...

        def _refuse_a_van_off_the_road(self, place: StockLocation, signed: int) -> None: ...

        def _refuse_parts_for_a_cancelled_contract(self, order: WorkOrder) -> None: ...

    def reserve(
        self, *, work_order_id: str, part_id: str, location_id: str, quantity: int
    ) -> Reservation:
        """Promise parts to a job, if the shelf can spare them."""
        self._orders.get(work_order_id)
        place = self._location(location_id)
        amount = check_integer(quantity, field="quantity", minimum=1)
        with self._store.write(ENTITY):
            # Every rule the promise leans on is asked inside the write that
            # makes it: the job's state, the part still being on the catalogue,
            # and the van being on the road. Asked first, a job cancelled or a
            # part retired in between still took the promise.
            order = self._orders.get(work_order_id)
            if order.status in CLOSED_WORK_ORDERS:
                raise ConflictError(
                    "a closed job cannot reserve stock", id=work_order_id, status=order.status
                )
            self._refuse_parts_for_a_cancelled_contract(order)
            if not self.get(part_id).active:
                # Retiring takes a part off the catalogue, so nothing new may be
                # promised from it: the promise would be fitted from stock that is
                # only there because nobody has taken it off the shelf yet.
                raise ConflictError("a retired part cannot be promised to a job", part_id=part_id)
            # A promise made off a leaver's van is stock nobody will fit: the van
            # is off the road, so the same rule that keeps stock from landing on
            # it keeps it from being promised away from it.
            self._refuse_a_van_off_the_road(place, amount)
            available = self.available(part_id, location_id)
            if available < amount:
                raise ConflictError(
                    "there are not enough free parts on that shelf",
                    part_id=part_id,
                    location_id=location_id,
                    available=available,
                    requested=amount,
                )
            reservation_id = self._store.ids.new(PART)
            self._store.execute(
                "INSERT INTO part_reservations (id, work_order_id, part_id, location_id,"
                " quantity, status, created_at) VALUES (?, ?, ?, ?, ?, 'held', ?)",
                (
                    reservation_id,
                    work_order_id,
                    part_id,
                    location_id,
                    amount,
                    format_instant(self._store.clock.now()),
                ),
            )
            self._store.audit(
                "stock.reserved",
                ENTITY,
                reservation_id,
                {"work_order_id": work_order_id, "part_id": part_id, "quantity": amount},
            )
        return Reservation(
            id=reservation_id,
            work_order_id=work_order_id,
            part_id=part_id,
            location_id=location_id,
            quantity=amount,
            status="held",
        )

    def issue(self, reservation_id: str) -> int:
        """Fit the reserved parts: the shelf loses them and the job gains them.

        The reservation and the stock move are one transaction. A move the book
        refuses - a closed job, a shelf that no longer holds them - leaves the
        reservation held rather than marked as fitted with nothing behind it.
        """
        with self._store.transaction():
            return self._issue(reservation_id)

    def _issue(self, reservation_id: str) -> int:
        """The issue itself, always run inside the caller's transaction."""
        reservation = self._reservation(reservation_id)
        if reservation.status != "held":
            raise ConflictError(
                "only a held reservation can be issued",
                id=reservation_id,
                status=reservation.status,
            )
        with self._store.mutate(
            "stock.issued", ENTITY, reservation_id, {"quantity": reservation.quantity}
        ):
            part = self.get(reservation.part_id)
            value = shelf_cost(
                self._store,
                part.id,
                reservation.location_id,
                reservation.quantity,
                part.unit_cost_cents,
            )
            fit(self._store, reservation.id, reservation.quantity, value)
            self._store.execute(
                "UPDATE part_reservations SET status = 'issued', resolved_at = "
                "?,sale_cents=?,cost_cents=? WHERE id = ?",
                (
                    format_instant(self._store.clock.now()),
                    part.sell_price_cents,
                    share(value, reservation.quantity, 1),
                    reservation_id,
                ),
            )
        return self.record_move(
            part_id=reservation.part_id,
            location_id=reservation.location_id,
            kind="issue",
            quantity=reservation.quantity,
            work_order_id=reservation.work_order_id,
        )

    def release(self, reservation_id: str) -> Reservation:
        """Give the parts back to the shelf's free stock."""
        reservation = self._reservation(reservation_id)
        if reservation.status != "held":
            raise ConflictError(
                "only a held reservation can be released",
                id=reservation_id,
                status=reservation.status,
            )
        with self._store.mutate("stock.released", ENTITY, reservation_id, {}):
            self._store.execute(
                "UPDATE part_reservations SET status = 'released', resolved_at = ? WHERE id = ?",
                (format_instant(self._store.clock.now()), reservation_id),
            )
        return replace(reservation, status="released")

    def reservations_for(self, work_order_id: str) -> list[Reservation]:
        rows = self._store.query_all(
            "SELECT * FROM part_reservations WHERE work_order_id = ? ORDER BY created_at",
            (work_order_id,),
        )
        return [self._as_reservation(row) for row in rows]
