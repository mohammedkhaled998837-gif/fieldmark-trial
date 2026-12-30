"""What the warranty promise cost while it stood."""

from __future__ import annotations

from datetime import datetime, timezone

from tests.support import _an_asset

UTC = timezone.utc


def test_work_done_under_cover_is_costed_against_the_account(
    store, account, site, contract
) -> None:
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.reporting.warranty_cost import warranty_costs
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    asset = AssetRepository(store).get(_an_asset(store, site))
    store.execute("UPDATE assets SET warranty_until = '2026-06-30' WHERE id = ?", (asset.id,))
    technician = TechnicianRepository(store).create(code="T-91", name="Ola Kamal")
    order = WorkOrderRepository(store).create(
        code="WO-91",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        asset_id=asset.id,
        kind="corrective",
        priority="high",
        summary="Compressor seized",
        reported_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
        ended_at=datetime(2026, 3, 2, 11, tzinfo=UTC),
        rate_cents=8_500,
        billable=True,
    )
    lifecycle.complete(order.id, resolution_note="Freed the compressor")

    report = warranty_costs(store, days=365)
    assert report.jobs == 1
    assert report.cost_cents == 17_000
    assert report.billed_cents == 0
