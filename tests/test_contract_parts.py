"""The parts a contract fitted, what they cost, and what they were billed at."""

from __future__ import annotations

from datetime import datetime, timezone

from fieldmark.db.store import Store
from fieldmark.domain.billing import BillingService
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.reporting.contract_parts import contract_parts
from fieldmark.domain.reporting.window import window
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import WorkOrderRepository


def _worked_job(store: Store, account, site, contract, *, code: str):
    technician = TechnicianRepository(store).create(code=f"T-{code}", name="Nour Hany")
    order = WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 1, 8, tzinfo=timezone.utc),
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=datetime(2026, 3, 1, 9, tzinfo=timezone.utc),
        ended_at=datetime(2026, 3, 1, 11, tzinfo=timezone.utc),
        rate_cents=8_500,
        billable=True,
    )
    return order, lifecycle


def test_parts_are_read_at_cost_against_what_the_contract_billed(
    store: Store, account, site, contract
) -> None:
    """Two motors at cost, billed with the contract's markup, is what the gap is."""
    inventory = InventoryRepository(store)
    shelf = inventory.add_location(code="WH-1", name="Store", kind="warehouse")
    motor = inventory.add_part(
        sku="MOT-1",
        name="Motor",
        unit="each",
        category="motors",
        unit_cost_cents=10_000,
        sell_price_cents=15_000,
    )
    inventory.record_move(part_id=motor.id, location_id=shelf.id, kind="receipt", quantity=4)
    order, lifecycle = _worked_job(store, account, site, contract, code="WO-911")
    inventory.reserve(work_order_id=order.id, part_id=motor.id, location_id=shelf.id, quantity=2)
    inventory.issue(inventory.reservations_for(order.id)[0].id)
    lifecycle.complete(order.id, "replaced the motor")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="IN-911")
    billing.issue(invoice.id, issued_on="2026-03-02")

    report = contract_parts(store, window=window(store, days=90))

    assert [row.code for row in report.rows] == [contract.code]
    row = report.rows[0]
    assert row.units == 2
    assert row.cost_cents == 20_000
    # The contract carries a ten per cent parts markup on the catalogue price.
    assert row.charged_cents == 33_000
    assert row.markup_cents == 13_000
    assert row.markup_bp == 6_500


def test_a_contract_with_no_parts_is_not_a_row(store: Store) -> None:
    """Nothing fitted and nothing billed means there is no markup to read."""
    report = contract_parts(store, window=window(store, days=90))
    assert report.rows == []
    assert report.markup_bp == 0
