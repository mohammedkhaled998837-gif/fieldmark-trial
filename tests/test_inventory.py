"""Stock: the catalogue, the shelves, the moves and the promises to a job."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fieldmark.db.store import Store
from fieldmark.domain.assets import AssetRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.technicians import Technician, TechnicianRepository
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def inventory(store: Store) -> InventoryRepository:
    return InventoryRepository(store)


@pytest.fixture
def part(inventory: InventoryRepository):
    return inventory.add_part(
        sku="fan-motor-40",
        name="Fan motor 40W",
        category="motor",
        unit_cost_cents=4_200,
        sell_price_cents=6_500,
        reorder_point=2,
    )


@pytest.fixture
def shelf(inventory: InventoryRepository):
    return inventory.add_location(code="WH-1", name="Main store", kind="warehouse")


@pytest.fixture
def van(inventory: InventoryRepository, technician: Technician):
    return inventory.add_location(
        code="VAN-T01", name="Sam's van", kind="van", technician_id=technician.id
    )


@pytest.fixture
def technician(store: Store) -> Technician:
    return TechnicianRepository(store).create(code="T-01", name="Sam Rivera")


@pytest.fixture
def job(store: Store) -> WorkOrder:
    account = CustomerRepository(store).create(code="ACME", name="Acme Ltd")
    site = SiteRepository(store).create(
        customer_id=account.id, code="HQ", name="Head office", timezone="UTC"
    )
    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-01", name="Chiller", category="chiller"
    )
    return WorkOrderRepository(store).create(
        code="WO-1",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        kind="corrective",
        priority="normal",
        summary="Fan motor failed",
    )


def test_a_part_keeps_its_cost_and_price(inventory: InventoryRepository) -> None:
    created = inventory.add_part(
        sku="fan-motor-40",
        name="Fan motor 40W",
        category="Motor",
        unit_cost_cents=4_200,
        sell_price_cents=6_500,
    )
    assert created.sku == "FAN-MOTOR-40"
    assert created.category == "motor"
    assert created.unit == "each"
    assert created.active is True


def test_a_part_cannot_sell_below_cost(inventory: InventoryRepository) -> None:
    with pytest.raises(ValidationError) as raised:
        inventory.add_part(
            sku="X-1",
            name="Cheap thing",
            category="misc",
            unit_cost_cents=1_000,
            sell_price_cents=900,
        )
    assert raised.value.context["field"] == "sell_price_cents"


def test_a_sku_is_used_once(inventory: InventoryRepository) -> None:
    inventory.add_part(
        sku="X-1", name="Thing", category="misc", unit_cost_cents=100, sell_price_cents=200
    )
    with pytest.raises(ConflictError):
        inventory.add_part(
            sku="x-1", name="Other", category="misc", unit_cost_cents=100, sell_price_cents=200
        )


def test_a_van_belongs_to_a_technician(inventory: InventoryRepository) -> None:
    with pytest.raises(ValidationError):
        inventory.add_location(code="VAN-X", name="Nobody's van", kind="van")


def _move(
    inventory: InventoryRepository,
    part,
    shelf,
    kind: str,
    quantity: int,
    *,
    work_order_id: str | None = None,
) -> int:
    """Record one stock move against the same part and shelf."""
    return inventory.record_move(
        part_id=part.id,
        location_id=shelf.id,
        kind=kind,
        quantity=quantity,
        work_order_id=work_order_id,
    )


def test_receipts_and_issues_change_the_shelf(inventory: InventoryRepository, part, shelf) -> None:
    assert inventory.on_hand(part.id, shelf.id) == 0
    assert _move(inventory, part, shelf, "receipt", 10) == 10
    assert _move(inventory, part, shelf, "issue", 3) == 7
    assert inventory.available(part.id, shelf.id) == 7


def test_a_shelf_cannot_go_below_zero(inventory: InventoryRepository, part, shelf) -> None:
    _move(inventory, part, shelf, "receipt", 2)
    with pytest.raises(ConflictError) as raised:
        _move(inventory, part, shelf, "issue", 3)
    assert raised.value.context["on_hand"] == -1
    assert inventory.on_hand(part.id, shelf.id) == 2


def test_an_adjustment_must_say_why(inventory: InventoryRepository, part, shelf) -> None:
    with pytest.raises(ValidationError):
        _move(inventory, part, shelf, "adjustment", -1)
    with pytest.raises(ValidationError):
        _move(inventory, part, shelf, "adjustment", 1)


def test_a_transfer_moves_between_two_places(
    inventory: InventoryRepository, part, shelf, van
) -> None:
    _move(inventory, part, shelf, "receipt", 5)
    _move(inventory, part, shelf, "transfer_out", 2)
    _move(inventory, part, van, "transfer_in", 2)
    assert inventory.on_hand(part.id, shelf.id) == 3
    assert inventory.on_hand(part.id, van.id) == 2


def test_reserved_parts_leave_the_free_stock(
    inventory: InventoryRepository, part, shelf, job: WorkOrder
) -> None:
    _move(inventory, part, shelf, "receipt", 4)
    reservation = inventory.reserve(
        work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=3
    )
    assert reservation.status == "held"
    assert inventory.on_hand(part.id, shelf.id) == 4
    assert inventory.available(part.id, shelf.id) == 1
    with pytest.raises(ConflictError) as raised:
        inventory.reserve(work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=2)
    assert raised.value.context["available"] == 1


def test_issuing_a_reservation_takes_the_stock(
    inventory: InventoryRepository, part, shelf, job: WorkOrder
) -> None:
    _move(inventory, part, shelf, "receipt", 4)
    reservation = inventory.reserve(
        work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=3
    )
    assert inventory.issue(reservation.id) == 1
    assert inventory.on_hand(part.id, shelf.id) == 1
    with pytest.raises(ConflictError):
        inventory.issue(reservation.id)


def test_releasing_a_reservation_returns_the_parts(
    inventory: InventoryRepository, part, shelf, job: WorkOrder
) -> None:
    _move(inventory, part, shelf, "receipt", 4)
    reservation = inventory.reserve(
        work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=3
    )
    released = inventory.release(reservation.id)
    assert released.status == "released"
    assert inventory.available(part.id, shelf.id) == 4


def test_a_closed_job_takes_no_more_stock(
    inventory: InventoryRepository, part, shelf, job: WorkOrder, store: Store
) -> None:
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    lifecycle = WorkOrderLifecycle(store)
    lifecycle.cancel(job.id, "customer withdrew the request")
    with pytest.raises(ConflictError):
        inventory.reserve(work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=1)


def test_stock_is_valued_at_cost(inventory: InventoryRepository, part, shelf, van) -> None:
    _move(inventory, part, shelf, "receipt", 5)
    _move(inventory, part, van, "receipt", 2)
    assert inventory.valuation_cents() == 7 * 4_200


def test_parts_at_or_below_their_reorder_point_are_listed(
    inventory: InventoryRepository, part, shelf
) -> None:
    _move(inventory, part, shelf, "receipt", 2)
    assert [item[0].sku for item in inventory.below_reorder_point()] == ["FAN-MOTOR-40"]
    _move(inventory, part, shelf, "receipt", 1)
    assert inventory.below_reorder_point() == []


def test_unknown_records_are_reported(inventory: InventoryRepository) -> None:
    with pytest.raises(NotFoundError):
        inventory.get("prt_00000000000000000000000000")
    with pytest.raises(NotFoundError):
        inventory.record_move(
            part_id="prt_00000000000000000000000000",
            location_id="prt_00000000000000000000000000",
            kind="receipt",
            quantity=1,
        )


def test_a_transfer_moves_both_sides_or_neither(
    inventory: InventoryRepository, part, shelf, van
) -> None:
    _move(inventory, part, shelf, "receipt", 6)
    out, into = inventory.transfer(
        part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=4
    )
    assert (out, into) == (2, 4)


def test_a_transfer_needs_two_different_places(inventory: InventoryRepository, part, shelf) -> None:
    with pytest.raises(ValidationError):
        inventory.transfer(part.id, from_location_id=shelf.id, to_location_id=shelf.id, quantity=1)


def test_a_transfer_beyond_the_shelf_leaves_nothing_behind(
    inventory: InventoryRepository, part, shelf, van
) -> None:
    _move(inventory, part, shelf, "receipt", 2)
    with pytest.raises(ConflictError):
        inventory.transfer(part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=5)
    assert inventory.on_hand(part.id, shelf.id) == 2
    assert inventory.on_hand(part.id, van.id) == 0


def test_a_stocktake_adjusts_the_balance_to_what_was_counted(store) -> None:
    import pytest

    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.errors import ConflictError

    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="BLT-9", name="Belt", category="belts", unit_cost_cents=2_000, sell_price_cents=3_500
    )
    shelf = inventory.add_location(code="WH-9", name="Main store", kind="warehouse")
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=10)

    expected, difference = inventory.count(part.id, shelf.id, counted=7, note="Three missing")
    assert expected == 10
    assert difference == -3
    assert inventory.on_hand(part.id, shelf.id) == 7

    expected, difference = inventory.count(part.id, shelf.id, counted=9)
    assert expected == 7
    assert difference == 2
    assert inventory.on_hand(part.id, shelf.id) == 9

    with pytest.raises(ConflictError):
        inventory.count(part.id, shelf.id, counted=9)


def test_an_issue_the_book_refuses_leaves_the_reservation_held(
    inventory: InventoryRepository, part, shelf, job: WorkOrder, store: Store
) -> None:
    """Stock that never left the shelf must not look fitted."""
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    _move(inventory, part, shelf, "receipt", 4)
    reservation = inventory.reserve(
        work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=3
    )
    WorkOrderLifecycle(store).cancel(job.id, "customer withdrew the request")
    with pytest.raises(ConflictError):
        inventory.issue(reservation.id)
    held = [item for item in inventory.reservations_for(job.id) if item.id == reservation.id]
    assert held[0].status == "held"
    assert inventory.on_hand(part.id, shelf.id) == 4
    assert inventory.available(part.id, shelf.id) == 1


def test_stock_moves_group_by_what_the_parts_were_for(
    inventory: InventoryRepository, part, shelf, job: WorkOrder, store: Store
) -> None:
    """Receipts and issues are both traffic; the report is not the balance."""
    from fieldmark.domain.reporting import stock_moves

    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=5)
    reservation = inventory.reserve(
        work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=2
    )
    inventory.issue(reservation.id)

    report = stock_moves(store)
    by_kind = {row.kind: row for row in report.rows}
    assert by_kind["receipt"].quantity == 5
    assert by_kind["issue"].quantity == 2
    assert by_kind["issue"].cost_cents == 2 * part.unit_cost_cents
    assert report.quantity == 7


def test_stock_moves_leave_out_what_happened_before_the_window(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """A window that counted every move ever made would hide a change in trend."""
    from fieldmark.domain.reporting import stock_moves

    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=5)
    store.execute(
        "UPDATE stock_moves SET recorded_at = '2020-01-01T09:00:00' WHERE part_id = ?",
        (part.id,),
    )
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="return", quantity=1)

    report = stock_moves(store, days=7)
    assert [row.kind for row in report.rows] == ["return"]
    assert report.quantity == 1


def test_stock_cannot_land_on_the_van_of_a_leaver(
    inventory: InventoryRepository, part, shelf, van, technician: Technician, store: Store
) -> None:
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=5)
    inventory.transfer(
        part_id=part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=2
    )
    # The van goes back to the store first: a van holding stock keeps its technician on.
    inventory.transfer(
        part_id=part.id, from_location_id=van.id, to_location_id=shelf.id, quantity=2
    )
    TechnicianRepository(store).change_status(technician.id, "inactive")
    with pytest.raises(ConflictError):
        inventory.transfer(
            part_id=part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=1
        )
    assert inventory.on_hand(part.id, van.id) == 0
    assert inventory.on_hand(part.id, shelf.id) == 5


def test_stock_promised_to_a_job_cannot_be_transferred_away(
    inventory: InventoryRepository, part, shelf, van, store: Store
) -> None:
    """What is promised to a job is not stock the shelf can spare."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.workorders import WorkOrderRepository

    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    customer = CustomerRepository(store).create(code="ACME-9", name="Acme")
    site = SiteRepository(store).create(
        customer_id=customer.id, code="HQ-9", name="Head office", timezone="Africa/Cairo"
    )
    order = WorkOrderRepository(store).create(
        code="WO-91",
        customer_id=customer.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    inventory.reserve(work_order_id=order.id, part_id=part.id, location_id=shelf.id, quantity=2)
    with pytest.raises(ConflictError):
        inventory.transfer(
            part_id=part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=2
        )
    inventory.transfer(
        part_id=part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=1
    )
    assert inventory.on_hand(part.id, van.id) == 1


def test_a_part_comes_off_the_catalogue_only_once_the_shelf_is_clear(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """Retiring a part with stock left hides money the book still holds."""
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=2)
    with pytest.raises(ConflictError):
        inventory.retire(part.id)
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="issue", quantity=2)
    assert inventory.retire(part.id) == 0
    assert inventory.get(part.id).active is False


def test_a_typed_correction_cannot_eat_what_a_job_is_promised(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """The count is the honest way to record less; an adjustment is somebody's correction."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.workorders import WorkOrderRepository

    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    customer = CustomerRepository(store).create(code="ACME-7", name="Acme")
    site = SiteRepository(store).create(
        customer_id=customer.id, code="HQ-7", name="Head office", timezone="Africa/Cairo"
    )
    order = WorkOrderRepository(store).create(
        code="WO-701",
        customer_id=customer.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    inventory.reserve(work_order_id=order.id, part_id=part.id, location_id=shelf.id, quantity=2)
    with pytest.raises(ConflictError):
        inventory.record_move(
            part_id=part.id,
            location_id=shelf.id,
            kind="adjustment",
            quantity=-2,
            note="shelf looked short",
        )
    inventory.record_move(
        part_id=part.id,
        location_id=shelf.id,
        kind="adjustment",
        quantity=-1,
        note="one went missing",
    )
    assert inventory.on_hand(part.id, shelf.id) == 2


def test_a_stock_move_cannot_be_dated_after_today(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    today = store.clock.now().date()
    with pytest.raises(ValidationError) as refused:
        inventory.record_move(
            part_id=part.id,
            location_id=shelf.id,
            kind="receipt",
            quantity=3,
            recorded_on=today + timedelta(days=1),
        )
    assert "dated after today" in str(refused.value)
    assert inventory.on_hand(part.id, shelf.id) == 0
    # The whole of today still lands, and so does a move written late.
    assert (
        inventory.record_move(
            part_id=part.id,
            location_id=shelf.id,
            kind="receipt",
            quantity=3,
            recorded_on=today,
        )
        == 3
    )
    assert (
        inventory.record_move(
            part_id=part.id,
            location_id=shelf.id,
            kind="receipt",
            quantity=2,
            recorded_on=today - timedelta(days=9),
        )
        == 5
    )


def test_a_move_out_cannot_carry_its_own_price(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """A figure typed on the way out rewrites what the job was costed at."""
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    with pytest.raises(ValidationError):
        inventory.record_move(
            part_id=part.id,
            location_id=shelf.id,
            kind="issue",
            quantity=2,
            unit_cost_cents=9_900,
        )
    assert inventory.on_hand(part.id, shelf.id) == 4
    # A receipt still lands at the price the delivery note carried.
    inventory.record_move(
        part_id=part.id,
        location_id=shelf.id,
        kind="receipt",
        quantity=2,
        unit_cost_cents=4_900,
    )
    assert inventory.on_hand(part.id, shelf.id) == 6


def test_a_job_under_a_cancelled_contract_cannot_take_parts(
    inventory: InventoryRepository, part, shelf, account, site, contract, store: Store
) -> None:
    """Cancelling ends the cover; parts promised after it have nothing to bill to."""
    from fieldmark.domain.workorders import WorkOrderRepository

    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    order = WorkOrderRepository(store).create(
        code="WO-901",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Belt slipped",
    )
    store.execute("UPDATE service_contracts SET status = 'cancelled' WHERE id = ?", (contract.id,))
    with pytest.raises(ConflictError):
        inventory.reserve(work_order_id=order.id, part_id=part.id, location_id=shelf.id, quantity=2)
    assert inventory.available(part.id, shelf.id) == 4


def test_a_retired_part_cannot_be_promised_to_a_job(
    inventory: InventoryRepository, part, shelf, account, site, store: Store
) -> None:
    """Retiring takes the part off the catalogue, so nothing new is promised from it."""
    from fieldmark.domain.workorders import WorkOrderRepository

    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    order = WorkOrderRepository(store).create(
        code="WO-902",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Belt slipped",
    )
    store.execute("UPDATE parts SET active = 0 WHERE id = ?", (part.id,))
    with pytest.raises(ConflictError):
        inventory.reserve(work_order_id=order.id, part_id=part.id, location_id=shelf.id, quantity=1)
    assert inventory.available(part.id, shelf.id) == 4


def test_a_retired_part_cannot_take_stock(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """Retiring says the book will not sell it again; a receipt puts money back on the shelf."""
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=2)
    store.execute("UPDATE parts SET active = 0 WHERE id = ?", (part.id,))
    with pytest.raises(ConflictError):
        inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=1)
    assert inventory.on_hand(part.id, shelf.id) == 2


def test_a_retired_part_is_not_counted_back_in(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """Retiring says the book will not sell it; a count that finds some is a write-off."""
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    store.execute("UPDATE parts SET active = 0 WHERE id = ?", (part.id,))
    with pytest.raises(ConflictError):
        inventory.count(part.id, shelf.id, counted=5)
    assert inventory.on_hand(part.id, shelf.id) == 3


def test_a_live_part_is_still_counted(inventory: InventoryRepository, part, shelf) -> None:
    """The refusal is about the retired part, not about stocktakes."""
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    assert inventory.count(part.id, shelf.id, counted=2) == (3, -1)


def test_a_van_cannot_be_opened_for_a_leaver(
    inventory: InventoryRepository, technician: Technician, store: Store
) -> None:
    """Stock cannot land on a leaver's van, so the van is not opened for one either."""
    TechnicianRepository(store).change_status(technician.id, "inactive")
    with pytest.raises(ConflictError) as refused:
        inventory.add_location(
            code="VAN-9", name="Van nine", kind="van", technician_id=technician.id
        )
    assert "inactive technician" in str(refused.value)


def test_a_van_is_still_opened_for_someone_on_the_rota(
    inventory: InventoryRepository, technician: Technician
) -> None:
    """The refusal is about the leaver, not about vans."""
    van = inventory.add_location(
        code="VAN-10", name="Van ten", kind="van", technician_id=technician.id
    )
    assert van.kind == "van"
    assert van.technician_id == technician.id


def test_parts_cannot_be_promised_off_a_leavers_van(
    inventory: InventoryRepository, part, van, technician: Technician, store: Store
) -> None:
    """A promise made off a van that is off the road is stock nobody will fit."""
    inventory.record_move(part_id=part.id, location_id=van.id, kind="receipt", quantity=4)
    # A van that went off the road with stock already on it: the book refuses
    # that today, so the row is set directly to reach the legacy state.
    store.execute("UPDATE technicians SET status = 'inactive' WHERE id = ?", (technician.id,))
    order = _job_for(store, "WO-601")
    with pytest.raises(ConflictError) as refused:
        inventory.reserve(work_order_id=order.id, part_id=part.id, location_id=van.id, quantity=2)
    assert "van of an inactive technician" in str(refused.value)
    assert inventory.available(part.id, van.id) == 4


def _job_for(store: Store, code: str):
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.workorders import WorkOrderRepository

    account = CustomerRepository(store).create(code=f"C-{code}", name="Acme")
    site = SiteRepository(store).create(
        customer_id=account.id, code=f"S-{code}", name="Site", timezone="UTC"
    )
    return WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )


def test_a_retired_part_cannot_be_shuffled_between_places(
    inventory: InventoryRepository, part, shelf, store: Store
) -> None:
    """Retiring takes it off the catalogue; what is left is written off, not moved."""
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    other = inventory.add_location(code="WH-2", name="Second store", kind="warehouse")
    store.execute("UPDATE parts SET active = 0 WHERE id = ?", (part.id,))
    with pytest.raises(ConflictError) as refused:
        inventory.transfer(
            part_id=part.id, from_location_id=shelf.id, to_location_id=other.id, quantity=1
        )
    assert "retired part" in str(refused.value)
    assert inventory.on_hand(part.id, shelf.id) == 3


def test_a_part_on_order_cannot_be_retired(
    inventory: InventoryRepository, part, store: Store
) -> None:
    """The stock is bought and on its way; retiring leaves the delivery nowhere to land."""
    from fieldmark.domain.purchasing import Purchasing

    buying = Purchasing(store)
    supplier = buying.add_supplier(code="SUP-91", name="Supply")
    order = buying.raise_order(number="PO-91", supplier_id=supplier.id, lines=[(part.id, 4, 1_000)])
    buying.mark_ordered(order.id)
    with pytest.raises(ConflictError) as refused:
        inventory.retire(part.id)
    assert "still on order" in str(refused.value)
    assert inventory.get(part.id).active is True


def test_a_stocktake_cannot_raise_stock_on_a_leavers_van(
    inventory: InventoryRepository, part, van, technician: Technician, store: Store
) -> None:
    """A count that finds more on a van off the road puts stock where it cannot be fitted."""
    inventory.record_move(part_id=part.id, location_id=van.id, kind="receipt", quantity=2)
    store.execute("UPDATE technicians SET status = 'inactive' WHERE id = ?", (technician.id,))
    with pytest.raises(ConflictError) as refused:
        inventory.count(part.id, van.id, counted=5)
    assert "van of an inactive technician" in str(refused.value)
    assert inventory.on_hand(part.id, van.id) == 2
