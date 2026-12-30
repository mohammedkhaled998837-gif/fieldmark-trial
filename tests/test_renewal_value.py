"""What the contracts coming up for renewal are worth."""

from __future__ import annotations

from fieldmark.domain.reporting.renewal_value import renewal_values
from tests.support import _issued


def test_a_renewal_is_worth_the_year_it_billed(store, account, site, contract) -> None:
    _issued(store, account, site, contract, code="WO-121", technician_code="T-121")
    report = renewal_values(store, days=400)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == contract.code
    assert only.customer_code == account.code
    assert only.billed_cents > 0
    assert only.fee_cents == 0
    assert only.work_cents == only.billed_cents


def test_a_contract_ending_outside_the_window_is_left_out(store, account, site, contract) -> None:
    _issued(store, account, site, contract, code="WO-122", technician_code="T-122")
    report = renewal_values(store, days=30)
    assert report.rows == []
    assert report.billed_cents == 0
