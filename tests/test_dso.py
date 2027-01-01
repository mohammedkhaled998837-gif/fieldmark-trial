"""How long the money took to arrive, per account."""

from __future__ import annotations

from tests.desk_day import advance_to
from tests.support import _issued


def test_the_days_to_pay_are_weighted_by_what_each_invoice_was_worth(
    store, account, site, contract, run
) -> None:
    """One large invoice paid in ninety days is a different fact from ninety small ones."""
    import json

    from tests.support import _pay

    billing, quick = _issued(store, account, site, contract, code="WO-D1", technician_code="T-D1")
    advance_to(store, "2026-03-12")
    _pay(billing, quick, amount=quick.total_cents, day="2026-03-12")
    billing, slow = _issued(store, account, site, contract, code="WO-D2", technician_code="T-D2")
    advance_to(store, "2026-05-01")
    _pay(billing, slow, amount=slow.total_cents, day="2026-05-01")

    status, out, err = run("--json", "report", "days-to-pay", "--days", "365")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["invoices"] == 2
    row = payload["data"][0]
    assert row["customer_code"] == "ACME"
    assert row["invoices"] == 2
    # 10 days and 60 days, the same money each side: the average is 35.
    assert row["average_days"] == 35
    assert row["slowest_days"] == 60
    assert payload["totals"]["average_days"] == 35
