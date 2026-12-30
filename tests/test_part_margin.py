"""What each part earned on the jobs it was issued to."""

from __future__ import annotations

from tests.support import _booked_job, _issued


def test_a_part_is_read_against_what_the_job_that_used_it_billed(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting.part_margin import part_margins

    _issued(store, account, site, contract, code="WO-41", technician_code="T-41", part=True)

    report = part_margins(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.sku == "FLT-900"
    assert only.issued == 1
    assert only.cost_cents == 1_500
    # The contract carries a tenth of parts markup, so the job billed 4,400.
    assert only.billed_cents == 4_400
    assert only.margin_cents == 2_900
    assert only.markup_bp == 19_333


def test_a_part_issued_to_a_job_nobody_billed_keeps_its_cost(
    store, account, site, contract
) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting.part_margin import part_margins
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-42", name="Hana Yusuf")
    parts = InventoryRepository(store)
    part = parts.add_part(
        sku="GASK-2",
        name="Gasket",
        category="consumable",
        unit_cost_cents=1_200,
        sell_price_cents=2_000,
    )
    shelf = parts.add_location(code="WH-3", name="Warehouse", kind="warehouse")
    parts.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=3)
    order, _lifecycle = _booked_job(store, account, site, contract, technician, code="WO-42")
    parts.record_move(
        part_id=part.id, location_id=shelf.id, kind="issue", quantity=2, work_order_id=order.id
    )

    report = part_margins(store)
    assert report.rows[0].cost_cents == 2_400
    assert report.rows[0].billed_cents == 0
    assert report.rows[0].margin_cents == -2_400
