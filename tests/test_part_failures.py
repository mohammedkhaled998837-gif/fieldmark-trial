"""Parts fitted to the same machine more than once."""

from __future__ import annotations

from fieldmark.domain.reporting.part_failures import part_failures
from tests.support import _an_asset, _booked_job, _issued


def test_a_part_fitted_twice_to_one_machine_is_named(store, account, site, contract) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.technicians import TechnicianRepository

    asset = _an_asset(store, site)
    parts = InventoryRepository(store)
    part = parts.add_part(
        sku="PUMP-7",
        name="Circulation pump",
        category="motor",
        unit_cost_cents=9_000,
        sell_price_cents=14_000,
    )
    shelf = parts.add_location(code="WH-71", name="Warehouse", kind="warehouse")
    parts.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    technicians = TechnicianRepository(store)
    for code, technician_code in (("WO-401", "T-401"), ("WO-402", "T-402")):
        technician = technicians.create(code=technician_code, name=f"Fitter {technician_code}")
        order, lifecycle = _booked_job(store, account, site, contract, technician, code=code)
        store.execute("UPDATE work_orders SET asset_id = ? WHERE id = ?", (asset, order.id))
        parts.record_move(
            part_id=part.id,
            location_id=shelf.id,
            kind="issue",
            quantity=1,
            work_order_id=order.id,
        )
        lifecycle.complete(order.id, resolution_note="Changed the pump")

    report = part_failures(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.sku == "PUMP-7"
    assert only.fittings == 2
    assert only.cost_cents == 18_000
    assert report.cost_cents == 18_000


def test_one_fitting_is_not_a_failure(store, account, site, contract) -> None:
    _issued(store, account, site, contract, code="WO-411", technician_code="T-411", part=True)
    store.execute(
        "UPDATE work_orders SET asset_id = ? WHERE code = 'WO-411'", (_an_asset(store, site),)
    )
    assert part_failures(store).rows == []
