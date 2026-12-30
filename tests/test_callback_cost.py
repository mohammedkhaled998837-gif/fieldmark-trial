"""What the return visits cost the trade."""

from __future__ import annotations

from datetime import datetime, timezone

from tests.support import _an_asset

UTC = timezone.utc


def test_a_return_visit_is_costed_against_the_account_it_came_back_to(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting.callback_cost import callback_costs
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    asset = _an_asset(store, site)
    technician = TechnicianRepository(store).create(code="T-61", name="Mona Rashad")
    orders = WorkOrderRepository(store)
    first = orders.create(
        code="WO-61",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        asset_id=asset,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    again = orders.create(
        code="WO-62",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        asset_id=asset,
        kind="corrective",
        priority="high",
        summary="Chiller tripped again",
        reported_at=datetime(2026, 3, 2, 10, tzinfo=UTC),
        follows_up_id=first.id,
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(again.id)
    WorkOrderLabour(store).add(
        work_order_id=again.id,
        technician_id=technician.id,
        started_at=datetime(2026, 3, 2, 10, tzinfo=UTC),
        ended_at=datetime(2026, 3, 2, 12, tzinfo=UTC),
        rate_cents=8_500,
        billable=True,
    )
    lifecycle.complete(again.id, resolution_note="Replaced the control board")

    report = callback_costs(store, days=365)
    assert report.callbacks == 1
    assert report.cost_cents == 17_000
    assert report.billed_cents == 0
    assert report.rows[0].code == account.code
