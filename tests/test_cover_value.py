"""What a contract earns for the equipment it looks after."""

from __future__ import annotations

from fieldmark.domain.reporting.cover_value import cover_values


def test_the_fee_is_spread_over_the_machines_a_contract_covers(
    store, account, site, contract
) -> None:
    report = cover_values(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == contract.code
    assert only.customer_code == account.code
    assert only.machines == 1
    # A monthly contract: twelve periods of the fee make the year.
    assert only.annual_cents == contract.price_cents * 12
    assert only.fee_per_machine_cents == contract.price_cents * 12
    assert only.jobs == 0


def test_a_contract_with_no_equipment_on_it_is_left_out(store, account) -> None:
    from fieldmark.domain.contracts import ContractRepository

    ContractRepository(store).create(
        customer_id=account.id,
        code="PM-EMPTY",
        name="Empty cover",
        coverage="labour_only",
        billing_cadence="annual",
        price_cents=10_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    assert cover_values(store).rows == []
