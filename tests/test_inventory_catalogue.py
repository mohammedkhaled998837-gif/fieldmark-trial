"""The catalogue and the shelves: adding a part, a place, and retiring one."""

from __future__ import annotations

import pytest


def test_a_part_and_a_shelf_land_in_the_book(store) -> None:
    from fieldmark.domain.inventory import InventoryRepository

    repository = InventoryRepository(store)
    part = repository.add_part(
        sku="FLT-01",
        name="Filter",
        category="Consumable",
        unit_cost_cents=800,
        sell_price_cents=1_500,
    )
    place = repository.add_location(code="WH-1", name="Warehouse", kind="warehouse")
    assert repository.get(part.id).sku == "FLT-01"
    assert repository.location(place.id).code == "WH-1"


def test_a_part_cannot_be_retired_while_it_stands_on_a_shelf(store) -> None:
    """Retiring hides money, so the shelf has to be clear first."""
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.errors import ConflictError

    repository = InventoryRepository(store)
    part = repository.add_part(
        sku="FLT-02",
        name="Filter",
        category="Consumable",
        unit_cost_cents=800,
        sell_price_cents=1_500,
    )
    place = repository.add_location(code="WH-2", name="Warehouse", kind="warehouse")
    repository.record_move(
        part_id=part.id, location_id=place.id, kind="receipt", quantity=4, unit_cost_cents=800
    )
    with pytest.raises(ConflictError) as refused:
        repository.retire(part.id)
    assert "still stands on a shelf" in str(refused.value)


def test_a_van_needs_a_technician_who_works_here(store) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.errors import ValidationError

    with pytest.raises(ValidationError):
        InventoryRepository(store).add_location(code="VAN-9", name="Van nine", kind="van")


def test_a_part_on_a_draft_order_cannot_be_retired(store) -> None:
    """The buyer is one click from sending it, and the receipt would be refused."""
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.purchasing import Purchasing
    from fieldmark.errors import ConflictError

    repository = InventoryRepository(store)
    part = repository.add_part(
        sku="FLT-03",
        name="Filter",
        category="Consumable",
        unit_cost_cents=800,
        sell_price_cents=1_500,
    )
    supplier = Purchasing(store).add_supplier(code="SUP-3", name="Parts Ltd")
    Purchasing(store).raise_order(number="PO-3", supplier_id=supplier.id, lines=[(part.id, 2, 800)])
    with pytest.raises(ConflictError) as refused:
        repository.retire(part.id)
    assert "still on order" in str(refused.value)
