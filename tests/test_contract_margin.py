"""What a contract billed, what serving it cost, and what was left."""

from __future__ import annotations

from datetime import datetime, timezone

from fieldmark.db.store import Store
from fieldmark.domain.billing import BillingService
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.reporting.contract_margin import contract_margins
from fieldmark.domain.reporting.window import window
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import WorkOrderRepository


def _job_under(store: Store, account, site, contract, technician, *, code: str):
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


def test_a_contract_is_read_against_what_serving_it_cost(
    store: Store, account, site, contract
) -> None:
    """Two hours of labour at the technician's own rate, against what was billed."""
    technician = TechnicianRepository(store).create(code="T-901", name="Nour Hany")
    TechnicianRepository(store).set_cost_rate(technician.id, cost_rate_cents=6_000)
    order, lifecycle = _job_under(store, account, site, contract, technician, code="WO-901")
    inventory = InventoryRepository(store)
    shelf = inventory.add_location(code="WH-1", name="Store", kind="warehouse")
    part = inventory.add_part(
        sku="MOT-1",
        name="Motor",
        unit="each",
        category="motors",
        unit_cost_cents=10_000,
        sell_price_cents=15_000,
    )
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    inventory.reserve(work_order_id=order.id, part_id=part.id, location_id=shelf.id, quantity=2)
    inventory.issue(inventory.reservations_for(order.id)[0].id)
    lifecycle.complete(order.id, "replaced the fan motor")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="IN-901")
    billing.issue(invoice.id, issued_on="2026-03-01")

    report = contract_margins(store, window=window(store, days=90))

    assert [row.code for row in report.rows] == [contract.code]
    row = report.rows[0]
    assert row.jobs == 1
    assert row.labour_cost_cents == 12_000
    assert row.parts_cost_cents == 20_000
    assert row.billed_cents == invoice.total_cents
    assert row.margin_cents == row.billed_cents - 32_000


def test_a_contract_that_never_billed_is_not_a_row(store: Store, account, site, contract) -> None:
    """Nothing billed and nothing worked means there is no margin to read."""
    report = contract_margins(store, window=window(store, days=90))
    assert report.rows == []
    assert report.margin_bp == 0
