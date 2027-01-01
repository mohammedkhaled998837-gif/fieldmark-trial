"""How long finished work waited for its bill."""

from __future__ import annotations

from tests.support import _issued


def test_the_billing_lag_counts_the_days_between_the_close_and_the_bill(
    store, account, site, contract, run
) -> None:
    """A fortnight between the visit and the bill is a fortnight of the trade's own money."""
    import json

    from fieldmark.domain.technicians import TechnicianRepository
    from tests.desk_day import advance_to
    from tests.support import _invoice

    tech = TechnicianRepository(store).create(code="T-BL", name="Team")
    billing, invoice = _invoice(store, account, site, contract, tech, code="WO-BL")
    advance_to(store, "2026-03-16")
    billing.issue(invoice.id, issued_on="2026-03-16")

    status, out, err = run("--json", "report", "billing-lag", "--days", "365")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["jobs"] == 1
    assert payload["totals"]["average_days"] == 14
    row = payload["data"][0]
    assert row["month"] == "2026-03"
    assert row["average_days"] == 14
    assert row["worst_days"] == 14
    assert row["value_cents"] > 0


def test_the_wait_is_counted_where_the_work_happens(store, account, site, contract) -> None:
    """A job closed after midnight in Cairo and billed that day waited no days."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock, format_instant
    from fieldmark.domain.reporting.billing_lag import billing_lag

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc))
    _billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-LAG",
        technician_code="T-LAG",
        issued_on="2026-03-01",
    )
    job = store.query_one(
        "SELECT work_order_id FROM invoice_lines WHERE invoice_id = ?"
        " AND work_order_id IS NOT NULL",
        (invoice.id,),
    )
    assert job is not None
    store.execute(
        "UPDATE work_orders SET completed_at = ? WHERE id = ?",
        (
            format_instant(datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc)),
            job.text("work_order_id"),
        ),
    )
    report = billing_lag(store, days=30, until=date(2026, 3, 2))
    assert [(row.month, row.jobs, row.average_days) for row in report.rows] == [("2026-03", 1, 0)]
