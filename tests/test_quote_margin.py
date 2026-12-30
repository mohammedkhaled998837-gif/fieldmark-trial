"""What an accepted quote left once its job was done."""

from __future__ import annotations

from datetime import datetime, timezone

UTC = timezone.utc


def test_a_quote_is_read_against_what_the_job_it_opened_cost(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.reporting.quote_margin import quote_margins
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    quotes = Quotes(store)
    quoted = quotes.raise_quote(
        number="Q-81",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Two hours on the chiller", 1, 10_000)],
    )
    _accepted, order = quotes.accept(quoted.id, code="WO-81")
    technician = TechnicianRepository(store).create(code="T-81", name="Dalia Nabil")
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
    lifecycle.complete(order.id, resolution_note="Cleared the blockage")

    report = quote_margins(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.number == "Q-81"
    assert only.work_order_code == "WO-81"
    assert only.quoted_cents == 10_000
    assert only.cost_cents == 17_000
    assert only.margin_cents == -7_000
