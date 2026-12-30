"""The contract fee served and not yet billed."""

from __future__ import annotations

from datetime import timedelta


def test_a_served_contract_period_is_fee_waiting_to_be_billed(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting.contract_unbilled import contract_unbilled

    store.clock.advance(timedelta(days=45))
    report = contract_unbilled(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == contract.code
    # March served in full, April served to the sixteenth: both are unbilled.
    assert only.unbilled == 2
    assert only.value_cents == contract.price_cents + contract.price_cents // 2
    assert only.first_unbilled == "2026-03-01"
