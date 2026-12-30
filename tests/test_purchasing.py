"""Buying parts: raise an order, send it, receive it onto a shelf."""

from __future__ import annotations

import pytest

from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.purchasing import Purchasing
from fieldmark.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def buying(store) -> Purchasing:
    return Purchasing(store)


@pytest.fixture
def part(store):
    return InventoryRepository(store).add_part(
        sku="FILT-1",
        name="Filter",
        category="consumable",
        unit_cost_cents=2_000,
        sell_price_cents=3_500,
    )


@pytest.fixture
def supplier(buying: Purchasing):
    return buying.add_supplier(code="SUP-1", name="Parts Ltd", email="sales@parts.example")


def test_a_supplier_is_added_once(buying: Purchasing, supplier) -> None:
    assert supplier.code == "SUP-1"
    assert [item.code for item in buying.suppliers()] == ["SUP-1"]
    with pytest.raises(ConflictError):
        buying.add_supplier(code="SUP-1", name="Another Ltd")


def test_an_order_carries_its_lines_and_value(buying: Purchasing, supplier, part) -> None:
    order = buying.raise_order(number="PO-1", supplier_id=supplier.id, lines=[(part.id, 5, 1_800)])
    assert order.status == "draft"
    assert buying.value_cents(order.id) == 9_000
    assert buying.lines(order.id)[0].quantity == 5


def test_an_order_needs_lines(buying: Purchasing, supplier) -> None:
    with pytest.raises(ValidationError):
        buying.raise_order(number="PO-2", supplier_id=supplier.id, lines=[])


def test_receiving_puts_the_stock_on_the_shelf(buying: Purchasing, supplier, part, store) -> None:
    shelf = InventoryRepository(store).add_location(code="WH", name="Warehouse", kind="warehouse")
    order = buying.raise_order(number="PO-3", supplier_id=supplier.id, lines=[(part.id, 4, 1_900)])
    buying.mark_ordered(order.id, ordered_on="2026-03-02")
    received = buying.receive(order.id, location_id=shelf.id)
    assert received.status == "received"
    assert received.received_on is not None
    assert InventoryRepository(store).on_hand(part.id, shelf.id) == 4


def test_an_order_that_never_went_out_cannot_be_received(
    buying: Purchasing, supplier, part, store
) -> None:
    shelf = InventoryRepository(store).add_location(code="WH", name="Warehouse", kind="warehouse")
    order = buying.raise_order(number="PO-4", supplier_id=supplier.id, lines=[(part.id, 1, 2_000)])
    with pytest.raises(ConflictError):
        buying.receive(order.id, location_id=shelf.id)
    assert InventoryRepository(store).on_hand(part.id, shelf.id) == 0


def test_a_received_order_cannot_be_cancelled(buying: Purchasing, supplier, part, store) -> None:
    shelf = InventoryRepository(store).add_location(code="WH", name="Warehouse", kind="warehouse")
    order = buying.raise_order(number="PO-5", supplier_id=supplier.id, lines=[(part.id, 1, 2_000)])
    buying.mark_ordered(order.id)
    buying.receive(order.id, location_id=shelf.id)
    with pytest.raises(ConflictError):
        buying.cancel(order.id, reason="changed our mind")


def test_an_order_can_be_found_by_number_and_filtered_by_status(
    buying: Purchasing, supplier, part
) -> None:
    buying.raise_order(number="PO-6", supplier_id=supplier.id, lines=[(part.id, 2, 1_000)])
    assert buying.find_order("PO-6") is not None
    assert [order.number for order in buying.orders(status="draft")] == ["PO-6"]
    with pytest.raises(ValidationError):
        buying.orders(status="lost")


def test_an_unknown_supplier_is_reported(buying: Purchasing) -> None:
    with pytest.raises(NotFoundError):
        buying.supplier("sup_missing")


def test_suggestions_order_only_what_has_a_supplier(
    buying: Purchasing, supplier, part, store
) -> None:
    InventoryRepository(store).set_supplier(part.id, supplier_id=supplier.id)
    raised = buying.suggest()
    assert len(raised) == 1
    assert raised[0].status == "draft"
    assert buying.lines(raised[0].id)[0].quantity == 1


def test_the_suggested_quantity_covers_the_gap_to_the_point(
    buying: Purchasing, supplier, store
) -> None:
    """A part that did not move has no rate to project, so the gap is the order."""
    stocked = InventoryRepository(store).add_part(
        sku="BELT-1",
        name="Belt",
        category="drive",
        unit_cost_cents=1_000,
        sell_price_cents=2_000,
        reorder_point=5,
    )
    shelf = InventoryRepository(store).add_location(code="WH", name="Warehouse", kind="warehouse")
    InventoryRepository(store).record_move(
        part_id=stocked.id, location_id=shelf.id, kind="receipt", quantity=2
    )
    InventoryRepository(store).set_supplier(stocked.id, supplier_id=supplier.id)
    raised = buying.suggest()
    assert buying.lines(raised[0].id)[0].quantity == 3


def test_the_suggested_quantity_covers_the_lead_time_and_the_target(
    buying: Purchasing, supplier, store
) -> None:
    """A part the work takes one a day is ordered for the lead time plus the target."""
    from datetime import timedelta

    stocked = InventoryRepository(store).add_part(
        sku="BELT-2",
        name="Belt",
        category="drive",
        unit_cost_cents=1_000,
        sell_price_cents=2_000,
        reorder_point=5,
    )
    shelf = InventoryRepository(store).add_location(code="WH2", name="Warehouse", kind="warehouse")
    today = store.clock.now().date()
    InventoryRepository(store).record_move(
        part_id=stocked.id,
        location_id=shelf.id,
        kind="receipt",
        quantity=90,
        recorded_on=today - timedelta(days=89),
    )
    for day in range(90):
        InventoryRepository(store).record_move(
            part_id=stocked.id,
            location_id=shelf.id,
            kind="issue",
            quantity=1,
            recorded_on=today - timedelta(days=89 - day),
        )
    InventoryRepository(store).set_supplier(stocked.id, supplier_id=supplier.id)
    raised = buying.suggest()
    line = next(line for line in buying.lines(raised[0].id) if line.part_id == stocked.id)
    assert line.quantity == 37


def test_a_second_suggestion_on_the_same_day_raises_nothing_new(
    buying: Purchasing, supplier, part, store
) -> None:
    InventoryRepository(store).set_supplier(part.id, supplier_id=supplier.id)
    first = buying.suggest()
    second = buying.suggest()
    assert [order.id for order in second] == [order.id for order in first]
    assert len(buying.orders(status="draft")) == 1


def test_a_part_with_no_supplier_is_left_alone(buying: Purchasing, part) -> None:
    assert buying.suggest() == []


def test_suggestions_can_be_narrowed_to_one_supplier(
    buying: Purchasing, supplier, part, store
) -> None:
    other = buying.add_supplier(code="SUP-9", name="Other Ltd")
    InventoryRepository(store).set_supplier(part.id, supplier_id=other.id)
    assert buying.suggest(supplier_code="SUP-1") == []
    assert len(buying.suggest(supplier_code="SUP-9")) == 1


def test_a_part_cannot_be_ordered_from_a_supplier_that_does_not_sell_it(
    buying: Purchasing, supplier, part, store
) -> None:
    """The part is listed under one supplier; another's order would write the wrong name."""
    other = buying.add_supplier(code="SUP-2", name="Second Supply")
    store.execute("UPDATE parts SET supplier_id = ? WHERE id = ?", (supplier.id, part.id))
    with pytest.raises(ConflictError):
        buying.raise_order(number="PO-9", supplier_id=other.id, lines=[(part.id, 1, 1_000)])
    order = buying.raise_order(number="PO-10", supplier_id=supplier.id, lines=[(part.id, 1, 1_000)])
    assert order.number == "PO-10"


def test_a_receipt_lands_at_the_price_the_order_was_placed_at(
    buying: Purchasing, part, store
) -> None:
    """The delivery is worth what was paid for it, not the catalogue cost."""
    supplier = buying.add_supplier(code="SUP-3", name="Third Supply")
    shelf = InventoryRepository(store).add_location(code="WH-P", name="Store", kind="warehouse")
    order = buying.raise_order(number="PO-31", supplier_id=supplier.id, lines=[(part.id, 5, 2_400)])
    buying.mark_ordered(order.id)
    buying.receive(order.id, location_id=shelf.id)
    moved = store.query_one(
        "SELECT unit_cost_cents AS cost FROM stock_moves WHERE part_id = ? AND kind = 'receipt'",
        (part.id,),
    )
    assert moved.integer("cost") == 2_400


def test_a_retired_part_cannot_be_ordered(buying: Purchasing, supplier, part, store) -> None:
    """Retiring is the book saying it will not sell the part again."""
    store.execute("UPDATE parts SET active = 0 WHERE id = ?", (part.id,))
    with pytest.raises(ConflictError):
        buying.raise_order(number="PO-11", supplier_id=supplier.id, lines=[(part.id, 2, 1_000)])
    assert buying.find_order("PO-11") is None


def test_a_cancelled_order_stays_cancelled(buying, part, store) -> None:
    """Calling an order off twice would rewrite the reason it was called off."""
    supplier = buying.add_supplier(code="SUP-9", name="Parts Ltd")
    order = buying.raise_order(number="PO-90", supplier_id=supplier.id, lines=[(part.id, 2, 800)])
    buying.cancel(order.id, reason="supplier out of stock")
    with pytest.raises(ConflictError) as refused:
        buying.cancel(order.id, reason="changed my mind")
    assert "has not arrived" in str(refused.value)


def test_a_purchase_order_cannot_be_sent_on_a_day_that_is_not_a_day(store, account) -> None:
    """A day written by hand is checked, not stored as it was typed."""
    from fieldmark.domain.purchasing import Purchasing
    from fieldmark.errors import ValidationError

    buying = Purchasing(store)
    made = buying.add_supplier(code="SUP-9", name="Parts Ltd", email="sales@parts.example")
    item = InventoryRepository(store).add_part(
        sku="FILT-9",
        name="Filter",
        category="consumable",
        unit_cost_cents=2_000,
        sell_price_cents=3_500,
    )
    order = buying.raise_order(number="PO-9", supplier_id=made.id, lines=[(item.id, 2, 2_000)])
    with pytest.raises(ValidationError):
        buying.mark_ordered(order.id, ordered_on="next tuesday")
