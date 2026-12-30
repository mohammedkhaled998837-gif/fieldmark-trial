"""What the reports say about the work: dispatch, plan, backlog and fixes."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from tests.support import _booked_job

UTC = timezone.utc


def test_the_dispatch_board_shows_room_and_the_waiting_queue(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting import dispatch_board
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = TechnicianRepository(store).create(
        code="T-19", name="Hala Fathy", daily_capacity_minutes=480
    )

    orders = WorkOrderRepository(store)
    quiet = orders.create(
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        code="WO-91",
        kind="corrective",
        priority="low",
        summary="Loose shelf",
    )
    urgent = orders.create(
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        code="WO-92",
        kind="corrective",
        priority="critical",
        summary="Cold room down",
    )
    day = orders.get(urgent.id).reported.date()
    board = dispatch_board(store, day)
    assert [load.technician_id for load in board.loads] == [technician.id]
    assert board.loads[0].free_minutes == technician.daily_capacity_minutes
    assert [job.code for job in board.waiting] == [urgent.code, quiet.code]
    assert board.free_minutes == technician.daily_capacity_minutes


def test_renewals_lead_with_the_contract_that_ends_first(store, account, site, asset) -> None:
    from datetime import date

    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.reporting import renewals_due

    contracts = ContractRepository(store)
    lifecycle = ContractLifecycle(store)
    late = contracts.create(
        customer_id=account.id,
        code="C-81",
        name="Late cover",
        coverage="comprehensive",
        billing_cadence="monthly",
        price_cents=40_000,
        labour_rate_cents=5_000,
        starts_on="2026-01-01",
        ends_on="2026-04-20",
        notice_days=60,
    )
    soon = contracts.create(
        customer_id=account.id,
        code="C-82",
        name="Soon cover",
        coverage="comprehensive",
        billing_cadence="monthly",
        price_cents=60_000,
        labour_rate_cents=5_000,
        starts_on="2026-01-01",
        ends_on="2026-03-20",
        notice_days=7,
        auto_renew=True,
    )
    coverage = ContractCoverage(store)
    for contract in (late, soon):
        coverage.cover_asset(contract.id, asset.id)
        lifecycle.activate(contract.id)
    listing = renewals_due(store, days=60, as_of=date(2026, 3, 1))
    assert [row.code for row in listing.renewals] == [soon.code, late.code]
    assert listing.value_cents == 100_000
    assert listing.renewals[0].days_left == 19
    assert listing.renewals[0].notice_deadline == "2026-03-13"
    assert listing.renewals[0].notice_passed is False
    assert listing.renewals[1].notice_passed is True
    assert listing.at_risk == 1


def test_the_renewal_window_can_be_empty(store) -> None:
    from fieldmark.domain.reporting import renewals_due

    listing = renewals_due(store, days=10)
    assert listing.renewals == []
    assert listing.value_cents == 0
    assert listing.at_risk == 0


def test_trouble_counts_only_corrective_visits(store, account, site, asset, contract) -> None:
    from datetime import date

    from fieldmark.domain.reporting import trouble_assets
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    for code, kind in (("WO-93", "corrective"), ("WO-94", "corrective"), ("WO-95", "preventive")):
        orders.create(
            code=code,
            customer_id=account.id,
            site_id=site.id,
            asset_id=asset.id,
            contract_id=contract.id,
            kind=kind,
            priority="high",
            summary="Chiller tripped",
            reported_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
        )
    listing = trouble_assets(store, days=30, until=date(2026, 3, 5))
    assert [row.code for row in listing.assets] == [asset.code]
    assert listing.assets[0].jobs == 2
    assert listing.assets[0].open_jobs == 2
    assert listing.assets[0].last_reported_on == "2026-03-02"
    assert listing.labour_cents == 0


def test_a_quiet_asset_is_not_trouble(store) -> None:
    from fieldmark.domain.reporting import trouble_assets

    listing = trouble_assets(store)
    assert listing.assets == []
    assert listing.labour_cents == 0


def test_the_crew_report_reads_labour_not_the_rota(store, account, site, contract) -> None:
    from datetime import date

    from fieldmark.domain.reporting import crew_report
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-21", name="Mariam Adel")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-96")
    lifecycle.complete(order.id, resolution_note="Fixed")
    report = crew_report(store, days=365, until=date(2026, 3, 5))
    assert [row.code for row in report.rows] == [technician.code]
    assert report.rows[0].visits == 1
    assert report.rows[0].jobs == 1
    assert report.rows[0].minutes == 120
    assert report.minutes == 120
    assert report.value_cents == report.rows[0].value_cents > 0


def test_stock_value_reads_the_balance_not_the_moves(store) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import stock_valuation

    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="FLT-77",
        name="Filter pad",
        category="filters",
        unit_cost_cents=1_500,
        sell_price_cents=2_500,
    )
    warehouse = inventory.add_location(code="WH-2", name="Main store", kind="warehouse")
    inventory.record_move(part_id=part.id, location_id=warehouse.id, kind="receipt", quantity=10)
    inventory.record_move(part_id=part.id, location_id=warehouse.id, kind="issue", quantity=4)
    valuation = stock_valuation(store)
    assert [row.code for row in valuation.rows] == ["WH-2"]
    assert valuation.rows[0].quantity == 6
    assert valuation.rows[0].cost_cents == 9_000
    assert valuation.rows[0].retail_cents == 15_000
    assert valuation.rows[0].margin_cents == 6_000
    assert valuation.cost_cents == 9_000
    assert valuation.retail_cents == 15_000


def test_a_location_emptied_out_drops_off_the_valuation(store) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import stock_valuation

    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="FLT-78",
        name="Filter pad",
        category="filters",
        unit_cost_cents=1_000,
        sell_price_cents=2_000,
    )
    warehouse = inventory.add_location(code="WH-3", name="Main store", kind="warehouse")
    inventory.record_move(part_id=part.id, location_id=warehouse.id, kind="receipt", quantity=3)
    inventory.record_move(part_id=part.id, location_id=warehouse.id, kind="issue", quantity=3)
    valuation = stock_valuation(store)
    assert valuation.rows == []
    assert valuation.cost_cents == 0


def test_the_response_report_compares_speed_with_the_promise(
    store, account, site, contract
) -> None:
    from datetime import date

    from fieldmark.domain.reporting import response_report
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-22", name="Yara Kamal")
    _booked_job(store, account, site, contract, technician, code="WO-97")
    report = response_report(store, days=365, until=date(2026, 3, 5))
    assert [row.priority for row in report.rows] == ["high"]
    assert report.rows[0].jobs == 1
    assert report.rows[0].answered == 1
    assert report.rows[0].promised_minutes > 0
    assert report.late == 0


def test_an_asset_drops_off_the_uncovered_list_once_a_contract_covers_it(
    store, account, site, asset, contract
) -> None:
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.reporting import uncovered_assets

    spare = AssetRepository(store).create(
        site_id=site.id, code="CH-02", name="Standby chiller", category="chiller"
    )
    listing = uncovered_assets(store)
    assert [row.code for row in listing.rows] == ["CH-02"]
    assert listing.rows[0].customer_id == account.id
    assert listing.rows[0].last_service_on is None
    assert listing.critical == 0

    ContractCoverage(store).cover_asset(contract.id, spare.id)
    assert uncovered_assets(store).rows == []


def test_a_retired_asset_is_not_counted_as_uncovered(store, site) -> None:
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.reporting import uncovered_assets

    assets = AssetRepository(store)
    old = assets.create(site_id=site.id, code="CH-09", name="Old chiller", category="chiller")
    assert [row.code for row in uncovered_assets(store).rows] == ["CH-09"]
    assets.change_status(old.id, "retired")
    assert uncovered_assets(store).rows == []


def test_the_plan_report_counts_a_visit_once_it_falls_due(store, account, site, asset) -> None:
    from datetime import date

    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.preventive import PreventivePlanner
    from fieldmark.domain.reporting import plan_report

    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-7",
        name="Planned cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=50_000,
        labour_rate_cents=8_000,
        starts_on="2026-01-01",
        ends_on="2026-12-31",
    )
    ContractRepository(store).set_maintenance_cadence(drafted.id, days=90)
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    ContractLifecycle(store).activate(drafted.id)
    PreventivePlanner(store).run(drafted.id, until=date(2026, 6, 30))

    report = plan_report(store, days=365, until=date(2026, 6, 30))
    assert [row.code for row in report.rows] == ["PM-7"]
    assert report.due >= 2
    assert report.rows[0].done == 0
    assert report.rows[0].overdue == 1
    assert report.overdue == 1
    assert report.rows[0].adherence_bp == 0
    assert report.adherence_bp == 0


def test_an_empty_plan_window_reports_nothing(store) -> None:
    from fieldmark.domain.reporting import plan_report

    report = plan_report(store, days=30)
    assert report.rows == []
    assert report.due == 0
    assert report.adherence_bp == 0


def test_the_backlog_bands_by_age(store, account, site, contract) -> None:
    from datetime import datetime, timedelta

    from fieldmark.domain.reporting import backlog_report
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    now = datetime(2026, 3, 20, 9, tzinfo=UTC)
    orders.create(
        code="WO-101",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="critical",
        summary="Fresh call",
        reported_at=now - timedelta(hours=3),
    )
    orders.create(
        code="WO-102",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="normal",
        summary="Old call",
        reported_at=now - timedelta(days=45),
    )
    report = backlog_report(store, as_of=now)
    bands = {band.label: band for band in report.bands}
    assert bands["today"].jobs == 1
    assert bands["today"].critical == 1
    assert bands["this quarter"].jobs == 1
    assert bands["this quarter"].oldest_code == "WO-102"
    assert report.jobs == 2
    assert report.oldest_days == 45


def test_an_empty_backlog_still_shows_its_bands(store) -> None:
    from fieldmark.domain.reporting import backlog_report

    report = backlog_report(store)
    assert report.jobs == 0
    assert len(report.bands) == 5
    assert all(band.oldest_code is None for band in report.bands)


def test_an_account_line_reads_contracts_billing_and_debt(
    store, account, site, asset, contract
) -> None:
    from datetime import date

    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import account_report
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-23", name="Salma Hosny")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-110")
    lifecycle.complete(order.id, resolution_note="Fixed")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-110")
    billing.issue(invoice.id, issued_on="2026-03-02")

    report = account_report(store, days=365, until=date(2026, 3, 5))
    row = report.rows[0]
    assert row.code == account.code
    assert row.contracts == 1
    assert row.open_jobs == 0
    assert row.billed_cents == invoice.total_cents
    assert row.owed_cents == invoice.total_cents
    assert row.oldest_due_on is not None
    assert report.billed_cents == invoice.total_cents
    assert report.owed_cents == invoice.total_cents


def test_the_fix_report_counts_a_reopened_job_against_its_technician(
    store, account, site, contract
) -> None:
    from datetime import date

    from fieldmark.domain.reporting import fix_report
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    keeper = technicians.create(code="T-24", name="Adel Shawky")
    caller = technicians.create(code="T-25", name="Rania Fouad")
    first, lifecycle = _booked_job(store, account, site, contract, keeper, code="WO-120")
    lifecycle.complete(first.id, resolution_note="Changed the pump")
    second, _ = _booked_job(store, account, site, contract, caller, code="WO-121")
    lifecycle.complete(second.id, resolution_note="Changed the seal")
    lifecycle.reopen(first.id, reason="Same fault came back")

    report = fix_report(store, days=365, until=date(2026, 3, 5))
    rows = {row.code: row for row in report.rows}
    assert rows["T-24"].closed == 1
    assert rows["T-24"].reopened == 1
    assert rows["T-24"].stuck_bp == 0
    assert rows["T-25"].reopened == 0
    assert rows["T-25"].stuck_bp == 10000
    assert report.closed == 2
    assert report.reopened == 1
    assert report.stuck_bp == 5000


def test_a_fix_window_with_no_work_reports_nothing(store) -> None:
    from fieldmark.domain.reporting import fix_report

    report = fix_report(store)
    assert report.rows == []
    assert report.closed == 0
    assert report.stuck_bp == 0


def test_dispatch_can_be_narrowed_to_a_skill(store, account, site, contract) -> None:
    from datetime import date

    from fieldmark.domain.reporting import dispatch_board
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    able = technicians.create(code="T-26", name="Hossam Nabil")
    other = technicians.create(code="T-27", name="Laila Sabry")
    technicians.set_skill(able.id, skill="refrigeration", level=4)
    technicians.set_skill(other.id, skill="electrical", level=2)

    board = dispatch_board(store, date(2026, 3, 2), skill="refrigeration")
    assert [load.code for load in board.loads] == ["T-26"]
    board = dispatch_board(store, date(2026, 3, 2), skill="refrigeration", level=5)
    assert board.loads == []
    board = dispatch_board(store, date(2026, 3, 2))
    assert {load.code for load in board.loads} == {"T-26", "T-27"}


def test_certificates_report_the_ones_running_out(store) -> None:
    from datetime import date

    from fieldmark.domain.reporting import expiring_certificates
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-30", name="Wael Amin")
    repository = TechnicianRepository(store)
    repository.add_certification(
        technician.id,
        name="F-gas",
        issued_on="2024-04-01",
        expires_on="2026-04-01",
        issuer="City guild",
    )
    repository.add_certification(
        technician.id, name="Ladder", issued_on="2020-01-01", expires_on="2026-01-01"
    )

    listing = expiring_certificates(store, days=60, as_of=date(2026, 3, 1))
    assert [row.name for row in listing.rows] == ["Ladder", "F-gas"]
    assert listing.rows[0].days_left < 0
    assert listing.rows[0].expired is True
    assert listing.rows[1].days_left == 31
    assert listing.rows[1].expired is False
    assert listing.expired == 1
    assert listing.window_days == 60


def test_the_variance_report_reads_what_the_counts_found(store) -> None:
    from datetime import date

    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import variance_report

    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="GSK-4", name="Gasket", category="seals", unit_cost_cents=1_200, sell_price_cents=2_000
    )
    shelf = inventory.add_location(code="WH-4", name="Main store", kind="warehouse")
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=12)
    inventory.count(part.id, shelf.id, counted=9, note="Three split")

    report = variance_report(store, days=3650, until=date(2026, 12, 31))
    assert [row.sku for row in report.rows] == ["GSK-4"]
    assert report.rows[0].units == -3
    assert report.rows[0].cost_cents == -3_600
    assert report.rows[0].location_code == "WH-4"
    assert report.units == -3
    assert report.cost_cents == -3_600


def test_the_adjustments_gather_under_the_place(store) -> None:
    """A part that keeps going missing is a part; a place where many do is a room."""
    from datetime import date

    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import variance_by_location, variance_report

    inventory = InventoryRepository(store)
    gasket = inventory.add_part(
        sku="GSK-5", name="Gasket", category="seals", unit_cost_cents=1_000, sell_price_cents=1_800
    )
    filter_ = inventory.add_part(
        sku="FLT-5",
        name="Filter",
        category="filters",
        unit_cost_cents=2_000,
        sell_price_cents=3_000,
    )
    shelf = inventory.add_location(code="WH-5", name="Main store", kind="warehouse")
    from fieldmark.domain.technicians import TechnicianRepository

    fitter = TechnicianRepository(store).create(code="T-70", name="Sami Fouad")
    van = inventory.add_location(code="VAN-5", name="Van five", kind="van", technician_id=fitter.id)
    inventory.record_move(part_id=gasket.id, location_id=shelf.id, kind="receipt", quantity=10)
    inventory.record_move(part_id=filter_.id, location_id=shelf.id, kind="receipt", quantity=4)
    inventory.record_move(part_id=gasket.id, location_id=van.id, kind="receipt", quantity=6)
    inventory.count(gasket.id, shelf.id, counted=8, note="Two short")
    inventory.count(filter_.id, shelf.id, counted=3, note="One short")
    inventory.count(gasket.id, van.id, counted=5, note="One short")

    report = variance_report(store, days=3650, until=date(2026, 12, 31))
    places = variance_by_location(report)
    assert [place.location_code for place in places] == ["WH-5", "VAN-5"]
    assert places[0].lines == 2
    assert places[0].cost_cents == sum(
        row.cost_cents for row in report.rows if row.location_code == "WH-5"
    )
    assert sum(place.cost_cents for place in places) == report.cost_cents
    assert sum(place.units for place in places) == report.units


def test_a_window_without_counts_has_no_variance(store) -> None:
    from fieldmark.domain.reporting import variance_report

    report = variance_report(store)
    assert report.rows == []
    assert report.units == 0


def test_the_promise_report_separates_kept_missed_and_at_risk(
    store, account, site, contract
) -> None:
    from datetime import date

    from fieldmark.domain.reporting import promise_report
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    first = technicians.create(code="T-60", name="Heba Nabil")
    second = technicians.create(code="T-61", name="Ihab Saeed")
    kept, lifecycle = _booked_job(store, account, site, contract, first, code="WO-400")
    lifecycle.complete(kept.id, resolution_note="Fixed inside the promise")
    _booked_job(store, account, site, contract, second, code="WO-401")

    report = promise_report(store, days=3650, until=date(2026, 3, 5))
    row = next(row for row in report.rows if row.priority == "high")
    assert row.promised >= 2
    assert row.kept == 1
    assert row.missed == 0
    assert row.at_risk >= 1
    assert report.kept_bp == 10000


def test_a_window_without_promises_reports_nothing(store) -> None:
    from fieldmark.domain.reporting import promise_report

    report = promise_report(store)
    assert report.rows == []
    assert report.promised == 0
    assert report.kept_bp == 0


def test_warranty_lists_cover_that_is_running_out(store, account, site) -> None:
    from datetime import date

    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.reporting import warranty_running_out

    assets = AssetRepository(store)
    assets.create(
        site_id=site.id,
        code="CH-31",
        name="Chiller",
        category="chiller",
        warranty_until="2026-04-01",
    )
    assets.create(
        site_id=site.id,
        code="CH-32",
        name="Pump",
        category="pump",
        warranty_until="2026-01-15",
    )
    assets.create(site_id=site.id, code="CH-33", name="Fan", category="fan")

    listing = warranty_running_out(store, days=90, as_of=date(2026, 3, 1))
    assert [row.code for row in listing.rows] == ["CH-32", "CH-31"]
    assert listing.rows[0].days_left < 0
    assert listing.rows[0].lapsed is True
    assert listing.rows[1].days_left == 31
    assert listing.lapsed == 1
    assert listing.window_days == 90


def test_the_cover_left_gathers_into_bands(store, site) -> None:
    """A list of expiry dates is a diary; the bands are the decision in front of a manager."""
    from datetime import date

    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.reporting import warranty_by_band, warranty_running_out

    assets = AssetRepository(store)
    assets.create(
        site_id=site.id,
        code="CH-41",
        name="Chiller",
        category="chiller",
        warranty_until="2026-01-15",
    )
    assets.create(
        site_id=site.id, code="CH-42", name="Pump", category="pump", warranty_until="2026-03-20"
    )
    assets.create(
        site_id=site.id, code="CH-43", name="Fan", category="fan", warranty_until="2026-05-20"
    )

    listing = warranty_running_out(store, days=120, as_of=date(2026, 3, 1))
    bands = warranty_by_band(listing)
    assert [band.band for band in bands] == ["lapsed", "this month", "this quarter"]
    assert [band.machines for band in bands] == [1, 1, 1]
    assert sum(band.machines for band in bands) == len(listing.rows)
    assert bands[0].soonest_days < 0
    assert bands[1].soonest_days == 19


def test_the_callback_report_counts_return_visits(store, account, site, asset, contract) -> None:
    from datetime import date

    from fieldmark.domain.reporting import callback_report
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    first = orders.create(
        code="WO-700",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    orders.create(
        code="WO-701",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Return visit",
        reported_at=datetime(2026, 3, 4, 9, tzinfo=UTC),
        follows_up_id=first.id,
    )
    report = callback_report(store, days=30, until=date(2026, 3, 5))
    assert [row.code for row in report.rows] == [asset.code]
    assert report.rows[0].jobs == 2
    assert report.rows[0].callbacks == 1
    assert report.rows[0].rate_bp == 5000
    assert report.callbacks == 1
    assert report.rate_bp == 5000


def test_the_return_visits_gather_under_the_account(store, account, site, asset, contract) -> None:
    """A callback per machine is a note; per account it is what the customer asks about."""
    from datetime import date

    from fieldmark.domain.reporting import callback_report, callbacks_by_customer
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    first = orders.create(
        code="WO-710",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    orders.create(
        code="WO-711",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Back again",
        reported_at=datetime(2026, 3, 4, 9, tzinfo=UTC),
        follows_up_id=first.id,
    )

    report = callback_report(store, days=30, until=date(2026, 3, 5))
    accounts = callbacks_by_customer(store, days=30, until=date(2026, 3, 5))
    assert [row.code for row in accounts] == [account.code]
    assert accounts[0].jobs == report.jobs
    assert accounts[0].callbacks == report.callbacks
    assert accounts[0].assets == 1
    assert accounts[0].rate_bp == report.rate_bp


def test_an_account_without_a_return_visit_is_left_out(
    store, account, site, asset, contract
) -> None:
    """The grouping is the accounts worth a conversation, not every account."""
    from datetime import date

    from fieldmark.domain.reporting import callbacks_by_customer
    from fieldmark.domain.workorders import WorkOrderRepository

    WorkOrderRepository(store).create(
        code="WO-712",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
    )
    assert callbacks_by_customer(store, days=30, until=date(2026, 3, 5)) == []


def test_a_window_without_return_visits_is_empty(store) -> None:
    from fieldmark.domain.reporting import callback_report

    report = callback_report(store)
    assert report.rows == []
    assert report.rate_bp == 0


def test_the_revision_report_reads_both_versions(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.reporting import revision_report

    quotes = Quotes(store)
    first = quotes.raise_quote(
        number="Q-700",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Two hours", 2, 8_500)],
    )
    quotes.revise(first.id, number="Q-701")
    report = revision_report(store)
    assert [row.revised_number for row in report.rows] == ["Q-701"]
    assert report.rows[0].original_number == "Q-700"
    assert report.rows[0].original_cents == 17_000
    assert report.rows[0].revised_cents == 17_000
    assert report.rows[0].change_cents == 0
    assert report.rows[0].revised_status == "draft"
    assert report.change_cents == 0


def test_a_book_without_revisions_reports_nothing(store) -> None:
    from fieldmark.domain.reporting import revision_report

    report = revision_report(store)
    assert report.rows == []
    assert report.change_cents == 0


def test_margin_over_a_window_counts_only_that_window(store, account, site, contract) -> None:
    """A window answers for a period; work outside it belongs to another one."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import margin
    from fieldmark.domain.reporting.window import window
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-03", name="Nada Farouk")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-9")
    lifecycle.complete(order.id, resolution_note="Replaced the belt")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-2")
    today = store.clock.now().date()
    billing.issue(invoice.id, issued_on=today.isoformat())

    whole = margin(store, contract.id)
    inside = margin(store, contract.id, window=window(store, days=1, until=today))
    before = margin(
        store, contract.id, window=window(store, days=7, until=today - timedelta(days=30))
    )

    assert whole.billed_cents == invoice.subtotal_cents
    assert inside.billed_cents == whole.billed_cents
    assert inside.cost_cents == whole.cost_cents
    assert inside.margin_cents == whole.margin_cents
    assert before.billed_cents == 0
    assert before.cost_cents == 0


def test_a_month_report_refuses_a_window_of_no_months(store) -> None:
    """A report asked for nothing must say so, not answer with an empty book."""
    from fieldmark.domain.reporting import revenue_by_month

    with pytest.raises(ValueError, match="months must be positive"):
        revenue_by_month(store, months=0)


def test_a_tax_year_that_starts_after_the_cut_has_no_quarters(store) -> None:
    """Filing through a day before the year began leaves the year empty."""
    from fieldmark.domain.reporting import tax_by_quarter

    assert tax_by_quarter(store, year=2026, until=date(2025, 6, 30)).quarters == []


def test_the_monthly_pack_says_when_nobody_worked(store, account, contract) -> None:
    """A pack with no technicians still prints the section, and says none."""
    from fieldmark.domain.reporting import monthly_pack

    pack = monthly_pack(store, account.id, month="2026-03")
    assert "| Technician | Days | Capacity (min) | Booked (min) | Billable share | Jobs |" in pack
    assert "| none | 0 | 0 | 0 | 0% | 0 |" in pack


def test_the_crew_value_is_hours_at_an_hourly_rate(store, account, site, contract) -> None:
    """A rate is money per hour; minutes multiplied by it and left there is sixty times.

    The crew report read that way for a while, so every value on the page was
    wrong by the same factor while the job report beside it was right.
    """
    from datetime import date

    from fieldmark.domain.reporting import crew_report
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-40", name="Rania Fouad")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-140")
    lifecycle.complete(order.id, resolution_note="Fixed")
    report = crew_report(store, days=365, until=date(2026, 3, 5))
    row = next(item for item in report.rows if item.code == "T-40")
    assert row.minutes == 120
    assert row.value_cents == 2 * 8_500
