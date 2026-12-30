"""What one visit under a contract is worth and costs."""

from __future__ import annotations

from datetime import date

from tests.support import _issued


def test_the_fee_is_spread_over_the_visits_a_contract_carried(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting.contract_visits import visit_values

    _issued(store, account, site, contract, code="WO-11", technician_code="T-11")
    _issued(store, account, site, contract, code="WO-12", technician_code="T-12")

    report = visit_values(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == contract.code
    assert only.visits == 2
    assert only.fee_per_visit_cents == only.billed_cents // 2
    assert only.cost_per_visit_cents == only.cost_cents // 2
    assert report.visits == 2


def test_a_contract_with_no_visit_in_the_window_is_left_out(store, account, site, contract) -> None:
    from fieldmark.domain.reporting.contract_visits import visit_values
    from fieldmark.domain.reporting.window import Window

    _issued(store, account, site, contract, code="WO-13", technician_code="T-13")

    report = visit_values(store, window=Window(start=date(2026, 6, 1), end=date(2026, 6, 30)))
    assert report.rows == []
    assert report.visits == 0
