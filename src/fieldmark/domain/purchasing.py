"""Buying parts: who we buy from, what we asked for, and what arrived.

A purchase order is a promise in the other direction: the business has said it
will take a quantity at a price. Receiving it is the moment stock appears on a
shelf, so that is the only step that moves inventory, and it does so in one
transaction with the order's own state.
"""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.clock import format_instant, local_day
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.listing import Listing, listed
from fieldmark.domain.reporting.reorder import reorder_list
from fieldmark.domain.reporting.window import window
from fieldmark.domain.validation import (
    check_integer,
    event_day,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError, ValidationError

SUGGEST_WINDOW_DAYS = 90
SUGGEST_TARGET_DAYS = 30

ENTITY = "purchasing"
STATUSES = ("draft", "ordered", "received", "cancelled")

ORDER_LISTING = Listing(
    everything="SELECT * FROM purchase_orders ORDER BY number",
    in_status="SELECT * FROM purchase_orders WHERE status = ? ORDER BY number",
    allowed=STATUSES,
)


@dataclass(frozen=True)
class Supplier:
    """Somebody the business buys parts from."""

    id: str
    code: str
    name: str
    email: str | None
    lead_days: int
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Supplier:
        return cls(
            id=row.text("id"),
            code=row.text("code"),
            name=row.text("name"),
            email=row.optional_text("email"),
            lead_days=row.integer("lead_days"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


@dataclass(frozen=True)
class OrderLine:
    """One part asked for, at a price agreed with the supplier."""

    id: str
    part_id: str
    quantity: int
    unit_cost_cents: int

    @property
    def amount_cents(self) -> int:
        return self.quantity * self.unit_cost_cents


@dataclass(frozen=True)
class PurchaseOrder:
    """What was asked of a supplier, and where it stands."""

    id: str
    number: str
    supplier_id: str
    status: str
    ordered_on: str | None
    received_on: str | None
    note: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> PurchaseOrder:
        return cls(
            id=row.text("id"),
            number=row.text("number"),
            supplier_id=row.text("supplier_id"),
            status=row.text("status"),
            ordered_on=row.optional_text("ordered_on"),
            received_on=row.optional_text("received_on"),
            note=row.optional_text("note"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


class Purchasing:
    """Suppliers, purchase orders, and receiving what arrives."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._inventory = InventoryRepository(store)

    def add_supplier(
        self, *, code: str, name: str, email: str | None = None, lead_days: int = 7
    ) -> Supplier:
        """Add a supplier, refusing a code another supplier uses."""
        clean_code = normalise_code(code, minimum=2)
        clean_name = require_text(name, field="name", maximum=120)
        days = check_integer(lead_days, field="lead_days", minimum=0, maximum=365)
        if self.find_supplier(clean_code) is not None:
            raise ConflictError(
                f"supplier {clean_code} already exists", field="code", value=clean_code
            )
        supplier_id = self._store.ids.new("sup")
        now = format_instant(self._store.clock.now())
        with self._store.mutate("supplier.created", ENTITY, supplier_id, {"code": clean_code}):
            self._store.execute(
                "INSERT INTO suppliers (id, code, name, email, lead_days, created_at,"
                " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    supplier_id,
                    clean_code,
                    clean_name,
                    optional_text(email, field="email", maximum=200),
                    days,
                    now,
                    now,
                ),
            )
        return self.supplier(supplier_id)

    def find_supplier(self, code: str) -> Supplier | None:
        """One supplier by the code on the order, or nothing."""
        row = self._store.query_one(
            "SELECT * FROM suppliers WHERE code = ?", (normalise_code(code),)
        )
        return None if row is None else Supplier.from_row(row)

    def supplier(self, supplier_id: str) -> Supplier:
        """One supplier by id."""
        row = self._store.query_one("SELECT * FROM suppliers WHERE id = ?", (supplier_id,))
        if row is None:
            raise NotFoundError(
                f"no supplier with id {supplier_id}", entity="supplier", id=supplier_id
            )
        return Supplier.from_row(row)

    def suppliers(self) -> list[Supplier]:
        """Every supplier, by code."""
        rows = self._store.query_all("SELECT * FROM suppliers ORDER BY code")
        return [Supplier.from_row(row) for row in rows]

    def raise_order(
        self,
        *,
        number: str,
        supplier_id: str,
        lines: list[tuple[str, int, int]],
        note: str | None = None,
    ) -> PurchaseOrder:
        """Raise a draft order: a list of (part id, quantity, unit cost)."""
        self.supplier(supplier_id)
        clean_number = normalise_code(number)
        if self.find_order(clean_number) is not None:
            raise ConflictError(
                f"order {clean_number} already exists", field="number", value=clean_number
            )
        if not lines:
            raise ValidationError("an order needs at least one line", field="lines")
        prepared: list[tuple[str, int, int]] = []
        for part_id, quantity, unit_cost_cents in lines:
            part = self._inventory.get(part_id)
            if part.supplier_id is not None and part.supplier_id != supplier_id:
                # The part is listed under another supplier, so the order would
                # take it from somebody who does not sell it: the supplier's
                # lead time, its price movement and its score would all be
                # written against the wrong name.
                raise ConflictError(
                    "that part is bought from a different supplier",
                    field="part_id",
                    part_id=part.id,
                    supplier_id=part.supplier_id,
                )
            if not part.active:
                # A retired part is one the book has decided not to sell again,
                # so buying more puts money back on a shelf nothing will move:
                # it would sit in the stock value and count against the turns.
                raise ConflictError(
                    "that part is retired and cannot be ordered",
                    field="part_id",
                    part_id=part.id,
                )
            amount = check_integer(quantity, field="quantity", minimum=1)
            cost = check_integer(unit_cost_cents, field="unit_cost_cents", minimum=0)
            prepared.append((part.id, amount, cost))
        order_id = self._store.ids.new("po")
        now = format_instant(self._store.clock.now())
        with self._store.mutate(
            "purchase_order.raised",
            ENTITY,
            order_id,
            {"number": clean_number, "lines": len(prepared)},
        ):
            self._store.execute(
                "INSERT INTO purchase_orders (id, number, supplier_id, status, ordered_on,"
                " received_on, note, created_at, updated_at)"
                " VALUES (?, ?, ?, 'draft', NULL, NULL, ?, ?, ?)",
                (
                    order_id,
                    clean_number,
                    supplier_id,
                    optional_text(note, field="note", maximum=2000),
                    now,
                    now,
                ),
            )
            for position, (part_id, quantity, unit_cost_cents) in enumerate(prepared, start=1):
                self._store.execute(
                    "INSERT INTO purchase_order_lines (id, purchase_order_id, part_id,"
                    " quantity, unit_cost_cents, position) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        self._store.ids.new("pol"),
                        order_id,
                        part_id,
                        quantity,
                        unit_cost_cents,
                        position,
                    ),
                )
        return self.order(order_id)

    def order(self, order_id: str) -> PurchaseOrder:
        """One order by id."""
        row = self._store.query_one("SELECT * FROM purchase_orders WHERE id = ?", (order_id,))
        if row is None:
            raise NotFoundError(
                f"no purchase order with id {order_id}", entity="purchase_order", id=order_id
            )
        return PurchaseOrder.from_row(row)

    def find_order(self, number: str) -> PurchaseOrder | None:
        """One order by its number, or nothing."""
        row = self._store.query_one(
            "SELECT * FROM purchase_orders WHERE number = ?", (normalise_code(number),)
        )
        return None if row is None else PurchaseOrder.from_row(row)

    def orders(self, *, status: str | None = None) -> list[PurchaseOrder]:
        """Orders, oldest number first, optionally only those in one state."""
        return listed(
            self._store,
            queries=ORDER_LISTING,
            status=status,
            field="status",
            build=PurchaseOrder.from_row,
        )

    def lines(self, order_id: str) -> list[OrderLine]:
        """The lines of one order, in the order they were written."""
        rows = self._store.query_all(
            "SELECT * FROM purchase_order_lines WHERE purchase_order_id = ? ORDER BY position",
            (order_id,),
        )
        return [
            OrderLine(
                id=row.text("id"),
                part_id=row.text("part_id"),
                quantity=row.integer("quantity"),
                unit_cost_cents=row.integer("unit_cost_cents"),
            )
            for row in rows
        ]

    def value_cents(self, order_id: str) -> int:
        """What the order is worth at the agreed prices."""
        return sum(line.amount_cents for line in self.lines(order_id))

    def suggest(
        self, *, supplier_code: str | None = None, target_days: int = SUGGEST_TARGET_DAYS
    ) -> list[PurchaseOrder]:
        """Raise a draft order for everything the buying list says to order.

        The quantity comes from ``reorder_list``, which is the same rule the
        report shows: the rate the work consumes the part, the supplier's lead
        time, and the target cover. A suggestion that decided quantities its own
        way would disagree with the report printed beside it, which is how a
        buyer learns to trust neither.

        Only parts that name a supplier are ordered, because an order has to go
        somewhere. One order is raised per supplier, numbered by the day, so
        running the suggestion twice in a day raises nothing the second time.
        """
        span = window(self._store, days=SUGGEST_WINDOW_DAYS)
        wanted = reorder_list(self._store, window=span, target_days=target_days)
        grouped: dict[str, list[tuple[str, int, int]]] = {}
        for line in wanted.rows:
            supplier = self.find_supplier(line.supplier_code)
            if supplier is None:
                continue
            if supplier_code is not None and supplier.code != normalise_code(supplier_code):
                continue
            part = InventoryRepository(self._store).find_by_sku(line.sku)
            if part is None:
                continue
            grouped.setdefault(supplier.id, []).append(
                (part.id, line.suggested, line.unit_cost_cents)
            )
        raised: list[PurchaseOrder] = []
        day = local_day(self._store.clock.now(), self._store.zone).strftime("%y%m%d")
        for supplier_id, lines in grouped.items():
            supplier = self.supplier(supplier_id)
            number = f"AUTO-{day}-{supplier.code[:12]}"
            existing = self.find_order(number)
            if existing is not None:
                raised.append(existing)
                continue
            raised.append(
                self.raise_order(
                    number=number,
                    supplier_id=supplier_id,
                    lines=lines,
                    note="suggested from the reorder report",
                )
            )
        return raised

    def mark_ordered(self, order_id: str, *, ordered_on: str | None = None) -> PurchaseOrder:
        """Send the order to the supplier."""
        self.order(order_id)
        day = event_day(ordered_on, field="ordered_on", today=self._store.today())
        with self._store.mutate("purchase_order.sent", ENTITY, order_id, {"ordered_on": day}):
            # Read inside the write: two sends from one reading each passed and
            # the order went to the supplier twice under two dates.
            order = self.order(order_id)
            if order.status != "draft":
                raise ConflictError("only a draft can be sent", id=order_id, status=order.status)
            self._store.execute(
                "UPDATE purchase_orders SET status = 'ordered', ordered_on = ?, updated_at = ?"
                " WHERE id = ?",
                (day, format_instant(self._store.clock.now()), order_id),
            )
        return self.order(order_id)

    def receive(self, order_id: str, *, location_id: str) -> PurchaseOrder:
        """Book everything on the order onto a shelf, in one transaction."""
        order = self.order(order_id)
        lines = self.lines(order_id)
        if not lines:
            raise ConflictError("an order with no lines has nothing to receive", id=order_id)
        self._inventory.location(location_id)
        now = format_instant(self._store.clock.now())
        with self._store.mutate("purchase_order.received", ENTITY, order_id, {"lines": len(lines)}):
            # The state is read inside the write that moves it: read outside,
            # two receipts could each pass the same reading and the shelf would
            # take the delivery twice.
            order = self.order(order_id)
            if order.status != "ordered":
                raise ConflictError(
                    "only an order that went out can be received",
                    id=order_id,
                    status=order.status,
                )
            for line in lines:
                self._inventory.record_move(
                    part_id=line.part_id,
                    location_id=location_id,
                    kind="receipt",
                    quantity=line.quantity,
                    # The price on the order is what was paid, and it is not
                    # always the catalogue cost: a supplier raises a price on the
                    # delivery and a good buy lands under it. Booking the receipt
                    # at the catalogue cost would value the shelf at a figure
                    # nobody was charged and hide the movement the prices page
                    # exists to show.
                    unit_cost_cents=line.unit_cost_cents,
                    note=f"received on {order.number}",
                )
            self._store.execute(
                "UPDATE purchase_orders SET status = 'received', received_on = ?, updated_at = ?"
                " WHERE id = ?",
                (now, now, order_id),
            )
        return self.order(order_id)

    def cancel(self, order_id: str, *, reason: str) -> PurchaseOrder:
        """Call an order off before anything arrives."""
        order = self.order(order_id)
        if order.status not in {"draft", "ordered"}:
            # An order that has arrived cannot be called off, and one already
            # called off stays that way: cancelling it again would rewrite the
            # reason the supplier was given for work nobody will deliver.
            raise ConflictError(
                "only an order that has not arrived can be cancelled",
                id=order_id,
                status=order.status,
            )
        clean = require_text(reason, field="reason", maximum=200)
        with self._store.mutate("purchase_order.cancelled", ENTITY, order_id, {"reason": clean}):
            self._store.execute(
                "UPDATE purchase_orders SET status = 'cancelled', note = ?, "
                "cancelled_at = ?, updated_at = ?"
                " WHERE id = ?",
                (
                    clean,
                    format_instant(self._store.clock.now()),
                    format_instant(self._store.clock.now()),
                    order_id,
                ),
            )
        return self.order(order_id)
