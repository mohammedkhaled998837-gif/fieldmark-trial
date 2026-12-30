"""What each machine billed against what it cost to keep."""

from __future__ import annotations

from datetime import datetime, timezone

from tests.support import _an_asset

UTC = timezone.utc


def test_a_machine_is_read_against_the_jobs_it_carried(store, account, site, contract) -> None:
    from fieldmark.domain.reporting.asset_cost import asset_costs
    from fieldmark.domain.technicians import TechnicianRepository

    asset = _an_asset(store, site)
    technician = TechnicianRepository(store).create(code="T-51", name="Rami Adel")
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    order = WorkOrderRepository(store).create(
        code="WO-51",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        asset_id=asset,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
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
    lifecycle.complete(order.id, resolution_note="Reset the control board")

    report = asset_costs(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.jobs == 1
    assert only.labour_value_cents == 17_000
    assert only.billed_cents == 0
    assert only.margin_cents == -17_000
