"""The monthly run: bill every contract in force, once."""

from __future__ import annotations

import pytest

from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contract_lifecycle import ContractLifecycle
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.run import InvoiceRun, month_bounds
from fieldmark.errors import ValidationError


def _active(store, account, asset, *, code: str, starts_on: str, ends_on: str, price: int):
    contracts = ContractRepository(store)
    drafted = contracts.create(
        customer_id=account.id,
        code=code,
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=price,
        labour_rate_cents=8_500,
        starts_on=starts_on,
        ends_on=ends_on,
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    ContractLifecycle(store).activate(drafted.id)
    return drafted


def test_a_month_is_billed_once_per_contract(store, account, asset) -> None:
    _active(
        store,
        account,
        asset,
        code="PM-1",
        starts_on="2026-03-01",
        ends_on="2026-08-31",
        price=45_000,
    )
    run = InvoiceRun(store)
    report = run.run(month="2026-04")
    assert report.billed == 1
    assert report.failed == 0
    assert report.lines[0].invoice_number == "PM-1-202604"
    # A whole month bills a whole period, not 29/30 of one: both ends of the
    # range are days the customer had cover.
    assert report.total_cents == 45_000


def test_running_the_same_month_twice_bills_nothing_more(store, account, asset) -> None:
    _active(
        store,
        account,
        asset,
        code="PM-2",
        starts_on="2026-03-01",
        ends_on="2026-08-31",
        price=45_000,
    )
    run = InvoiceRun(store)
    run.run(month="2026-05")
    second = run.run(month="2026-05")
    assert second.billed == 0
    assert second.skipped == 1
    assert second.lines[0].note == "already billed for this month"


def test_a_contract_that_has_not_started_does_not_break_the_run(store, account, asset) -> None:
    _active(
        store,
        account,
        asset,
        code="PM-3",
        starts_on="2026-06-01",
        ends_on="2026-12-31",
        price=30_000,
    )
    report = InvoiceRun(store).run(month="2026-03")
    assert report.billed == 0
    assert report.lines[0].status in {"skipped", "failed"}


def test_a_month_must_read_year_and_month() -> None:
    first, last = month_bounds("2026-02")
    assert (first.isoformat(), last.isoformat()) == ("2026-02-01", "2026-02-28")
    with pytest.raises(ValidationError):
        month_bounds("2026-13")
    with pytest.raises(ValidationError):
        month_bounds("February")


def test_the_last_day_of_the_month_is_right() -> None:
    first, last = month_bounds("2028-02")
    assert first.isoformat() == "2028-02-01"
    assert last.isoformat() == "2028-02-29"
    first, last = month_bounds("2026-12")
    assert last.isoformat() == "2026-12-31"


def test_a_contract_that_starts_mid_month_is_billed_for_its_first_month(
    store, account, asset
) -> None:
    _active(
        store,
        account,
        asset,
        code="PM-4",
        starts_on="2026-03-16",
        ends_on="2026-08-31",
        price=31_000,
    )
    report = InvoiceRun(store).run(month="2026-03")
    assert report.failed == 0
    assert report.billed == 1
    # 16 days of a 31 day period, March 16 to March 31.
    assert report.total_cents == 16_000


def test_a_contract_that_ends_mid_month_bills_only_its_last_days(store, account, asset) -> None:
    _active(
        store,
        account,
        asset,
        code="PM-5",
        starts_on="2026-01-01",
        ends_on="2026-03-10",
        price=31_000,
    )
    report = InvoiceRun(store).run(month="2026-03")
    assert report.failed == 0
    assert report.billed == 1
    assert report.total_cents == 10_000
