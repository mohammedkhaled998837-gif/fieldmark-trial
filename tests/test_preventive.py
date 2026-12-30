"""Preventive visits: what a cadence promises, written once."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date

import pytest

from fieldmark.domain.assets import AssetRepository
from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contract_lifecycle import ContractLifecycle
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.preventive import PreventivePlanner, summarise
from fieldmark.domain.sites import SiteRepository
from fieldmark.errors import ConflictError, ValidationError

Run = Callable[..., tuple[int, str, str]]


def _covered_contract(store, *, ends_on: str = "2027-02-28") -> str:
    customer = CustomerRepository(store).create(
        code="ACME", name="Acme Ltd", billing_email="ap@acme.example"
    )
    site = SiteRepository(store).create(
        customer_id=customer.id, code="HQ", name="Head office", timezone="Europe/Berlin"
    )
    asset = AssetRepository(store).create(
        site_id=site.id,
        code="CH-01",
        name="Rooftop chiller",
        category="hvac",
        criticality="high",
    )
    contracts = ContractRepository(store)
    contract = contracts.create(
        customer_id=customer.id,
        code="PM-9",
        name="Preventive cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45000,
        labour_rate_cents=8500,
        starts_on="2026-03-01",
        ends_on=ends_on,
    )
    ContractCoverage(store).cover_asset(contract.id, asset_id=asset.id)
    ContractLifecycle(store).activate(contract.id)
    return contract.id


def test_the_cadence_is_recorded_and_reported(prepared: Run) -> None:
    _draft(prepared)
    status, out, err = prepared(
        "plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "90"
    )
    assert status == 0, err
    assert "a visit every 90 days" in out


def test_a_cadence_under_a_week_is_refused(prepared: Run) -> None:
    _draft(prepared)
    status, _, err = prepared(
        "plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "3"
    )
    assert status == 2
    assert "standing visit, not a schedule" in err


def test_a_closed_contract_refuses_a_cadence(store) -> None:
    contract_id = _covered_contract(store)
    contracts = ContractRepository(store)
    ContractLifecycle(store).cancel(contract_id, reason="customer left")
    with pytest.raises(ConflictError) as refused:
        contracts.set_maintenance_cadence(contract_id, days=90)
    assert "closed contract" in str(refused.value)


def test_a_quarter_of_cover_promises_quarterly_visits(store) -> None:
    contract_id = _covered_contract(store)
    contracts = ContractRepository(store)
    contracts.set_maintenance_cadence(contract_id, days=90)
    planner = PreventivePlanner(store)
    visits = planner.run(contract_id, until=date(2026, 12, 31))
    assert [visit.due_on for visit in visits] == ["2026-05-30", "2026-08-28", "2026-11-26"]
    assert all(visit.created for visit in visits)
    assert visits[0].code == "PM-PM-9-CH-01-260530"
    assert summarise(visits) == {"planned": 3, "existing": 0}


def test_planning_again_writes_nothing(prepared: Run) -> None:
    _draft(prepared)
    prepared("plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "90")
    status, out, err = prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-12-31"
    )
    assert status == 0, err
    assert "wrote 3 visits" in out
    status, out, err = prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-12-31"
    )
    assert status == 0, err
    assert "wrote 0 visits, 3 already planned" in out


def test_the_calendar_shows_only_visits_falling_due(store) -> None:
    """The frozen clock stands at 2 March 2026, so a 40-day window holds one visit."""
    contract_id = _covered_contract(store)
    ContractRepository(store).set_maintenance_cadence(contract_id, days=30)
    planner = PreventivePlanner(store)
    planner.run(contract_id, until=date(2026, 6, 30))
    due = planner.calendar(contract_id, within_days=40)
    assert [visit.due_on for visit in due] == ["2026-03-31"]
    assert due[0].code == "PM-PM-9-CH-01-260331"
    assert planner.calendar(contract_id, within_days=1) == []


def test_the_calendar_command_reports_an_empty_window(prepared: Run) -> None:
    _draft(prepared)
    prepared("plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "30")
    prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-06-30"
    )
    status, out, err = prepared(
        "plan", "calendar", "--customer", "ACME", "--contract", "PM-2026", "--within-days", "40"
    )
    assert status == 0, err
    assert "no visits fall due in the next 40 days" in out


def test_a_contract_without_a_cadence_plans_nothing(prepared: Run) -> None:
    _draft(prepared)
    status, _, err = prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-12-31"
    )
    assert status == 2
    assert "states no preventive cadence" in err


def test_visits_stop_at_the_end_of_the_term(store) -> None:
    contract_id = _covered_contract(store, ends_on="2026-04-15")
    ContractRepository(store).set_maintenance_cadence(contract_id, days=30)
    planner = PreventivePlanner(store)
    dates = planner.due_dates(ContractRepository(store).get(contract_id), until=date(2027, 1, 1))
    assert [moment.isoformat() for moment in dates] == ["2026-03-31"]


def test_planning_further_than_two_years_ahead_is_refused(store) -> None:
    contract_id = _covered_contract(store, ends_on="2029-03-01")
    ContractRepository(store).set_maintenance_cadence(contract_id, days=30)
    planner = PreventivePlanner(store)
    with pytest.raises(ValidationError) as refused:
        planner.run(contract_id, until=date(2029, 3, 1))
    assert "at most 730 days ahead" in str(refused.value)


def test_a_contract_covering_nothing_in_service_plans_nothing(store) -> None:
    contract_id = _covered_contract(store)
    ContractRepository(store).set_maintenance_cadence(contract_id, days=90)
    covered = ContractCoverage(store).covered_assets(contract_id)
    AssetRepository(store).change_status(covered[0].id, "retired")
    planner = PreventivePlanner(store)
    with pytest.raises(ConflictError) as refused:
        planner.run(contract_id, until=date(2026, 12, 31))
    assert "still in service" in str(refused.value)


def _draft(run: Run) -> None:
    """One active contract covering the prepared chiller."""
    status, _, err = run(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-2026",
        "--name",
        "Preventive cover",
        "--coverage",
        "parts_and_labour",
        "--cadence",
        "monthly",
        "--price",
        "450.00",
        "--labour-rate",
        "85.00",
        "--starts",
        "2026-03-01",
        "--ends",
        "2027-02-28",
    )
    assert status == 0, err
    status, _, err = run(
        "contract", "cover", "--customer", "ACME", "PM-2026", "--site", "HQ", "--asset", "CH-01"
    )
    assert status == 0, err
    status, _, err = run("contract", "activate", "--customer", "ACME", "PM-2026")
    assert status == 0, err


def test_the_plan_gathers_into_adherence_bands(prepared: Run) -> None:
    """One contract behind is a row; the bands say how much of the plan is behind."""
    _draft(prepared)
    prepared("plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "30")
    prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-06-30"
    )

    status, out, err = prepared("--json", "report", "plan", "--days", "365")
    assert status == 0, err
    plain = json.loads(out)["data"]
    status, out, err = prepared("--json", "report", "plan", "--days", "365", "--by-band")
    assert status == 0, err
    bands = json.loads(out)["data"]

    assert sum(row["contracts"] for row in bands) == len(plain)
    assert sum(row["due"] for row in bands) == sum(row["due"] for row in plain)
    assert sum(row["overdue"] for row in bands) == sum(row["overdue"] for row in plain)
    assert bands[0]["band"] == "missed"


def test_the_band_table_prints_its_header(prepared: Run) -> None:
    """The table reads down the bands, worst first, with the adherence on each."""
    _draft(prepared)
    prepared("plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "30")
    prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-06-30"
    )

    status, out, err = prepared("report", "plan", "--days", "365", "--by-band")
    assert status == 0, err
    assert out.splitlines()[0].startswith("BAND")
    assert "bands over" in out


def test_the_plan_bands_go_out_as_a_sheet(prepared: Run, tmp_path) -> None:
    """The bands are what a manager takes to a meeting, so they can leave as CSV."""
    _draft(prepared)
    prepared("plan", "cadence", "--customer", "ACME", "--contract", "PM-2026", "--days", "30")
    prepared(
        "plan", "generate", "--customer", "ACME", "--contract", "PM-2026", "--until", "2026-06-30"
    )

    contracts = tmp_path / "plan.csv"
    status, _, err = prepared("export", "plan", "--out", str(contracts), "--days", "365")
    assert status == 0, err
    assert contracts.read_text(encoding="utf-8").splitlines()[0] == (
        "code,due,done,open_jobs,overdue,adherence_bp"
    )

    bands = tmp_path / "plan-bands.csv"
    status, _, err = prepared("export", "plan", "--out", str(bands), "--days", "365", "--by-band")
    assert status == 0, err
    assert bands.read_text(encoding="utf-8").splitlines()[0] == (
        "band,contracts,due,done,overdue,adherence_bp"
    )


def test_the_renewal_endings_gather_into_months(store) -> None:
    """A diary is one page per contract; the months say which one asks for the call."""
    from datetime import date

    from fieldmark.domain.reporting import renewals_by_month, renewals_due

    _covered_contract(store)
    listing = renewals_due(store, days=3650, as_of=date(2026, 3, 2))
    months = renewals_by_month(listing)
    assert [month.month for month in months] == ["2027-02"]
    assert months[0].renewals == 1
    assert months[0].value_cents == listing.value_cents
    assert sum(month.renewals for month in months) == len(listing.renewals)


def test_the_visit_calendar_reads_the_day_where_the_equipment_stands(store, account) -> None:
    """A visit due at midnight in Cairo is due today, not tomorrow."""
    from datetime import datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.preventive import PreventivePlanner
    from fieldmark.domain.sites import SiteRepository

    # Half past midnight on 3 March in Cairo is 22:30 on 2 March in UTC.
    store.clock = FrozenClock(instant=datetime(2026, 3, 2, 22, 30, tzinfo=timezone.utc))
    site = SiteRepository(store).create(
        customer_id=account.id, code="CAI", name="Cairo plant", timezone="Africa/Cairo"
    )
    chiller = AssetRepository(store).create(
        site_id=site.id, code="CH-41", name="Chiller", category="hvac"
    )
    repository = ContractRepository(store)
    drafted = repository.create(
        customer_id=account.id,
        code="PM-94",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-02-24",
        ends_on="2026-04-30",
    )
    ContractCoverage(store).cover_asset(drafted.id, chiller.id)
    repository.set_maintenance_cadence(drafted.id, days=7)
    from fieldmark.domain.contract_lifecycle import ContractLifecycle

    ContractLifecycle(store).activate(drafted.id)
    planner = PreventivePlanner(store)
    planner.run(drafted.id, until=date(2026, 3, 20))
    due = [visit.due_on for visit in planner.calendar(drafted.id, within_days=0)]
    assert due == ["2026-03-03"]
