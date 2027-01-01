"""Invoices built from work, and the money that follows them."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fieldmark.db.store import Store
from fieldmark.domain.assets import Asset
from fieldmark.domain.billing import BillingService
from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contract_lifecycle import ContractLifecycle
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.customers import Customer
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.sites import Site
from fieldmark.domain.technicians import Technician, TechnicianRepository
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from tests.desk_day import advance_to


@pytest.fixture
def technician(store: Store) -> Technician:
    return TechnicianRepository(store).create(code="T-01", name="Sam Rivera")


@pytest.fixture
def billing(store: Store) -> BillingService:
    return BillingService(store)


@pytest.fixture
def completed_job(
    store: Store, account: Customer, site: Site, asset: Asset, technician: Technician
) -> WorkOrder:
    order = WorkOrderRepository(store).create(
        code="WO-1",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        kind="corrective",
        priority="normal",
        summary="Fan motor failed",
    )
    WorkOrderLifecycle(store).start(order.id)
    WorkOrderLabour(store).add(
        order.id,
        technician_id=technician.id,
        started_at=store.clock.now(),
        ended_at=store.clock.now() + timedelta(minutes=120),
        rate_cents=8_500,
    )
    return WorkOrderLifecycle(store).complete(order.id, "motor replaced")


def test_a_completed_job_is_billed_from_its_hours(
    billing: BillingService, completed_job: WorkOrder, store: Store
) -> None:
    invoice = billing.invoice_work_order(completed_job.id, number="INV-1", tax_rate_bp=1_900)
    assert invoice.status == "draft"
    assert invoice.subtotal_cents == 17_000
    assert invoice.tax_cents == 3_230
    assert invoice.total_cents == 20_230
    lines = billing.lines(invoice.id)
    assert [line.kind for line in lines] == ["labour"]
    assert lines[0].quantity == 1
    assert lines[0].unit_price_cents == lines[0].amount_cents == 17_000
    assert "120 min" in lines[0].description
    assert WorkOrderRepository(store).get(completed_job.id).status == "invoiced"


def _agreement(store: Store, account: Customer, asset: Asset, coverage: str) -> Contract:
    draft = ContractRepository(store).create(
        customer_id=account.id,
        code="COVER",
        name="Service agreement",
        coverage=coverage,
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=12_000,
        parts_markup_bp=1_000,
        starts_on="2026-03-01",
        ends_on="2026-04-01",
    )
    ContractCoverage(store).cover_asset(draft.id, asset.id, covered_from="2026-03-02")
    return ContractLifecycle(store).activate(draft.id)


@pytest.mark.parametrize("coverage", ["labour_only", "parts_and_labour", "comprehensive"])
def test_covered_work_is_shown_without_charging_the_customer(
    store, account, site, asset, technician, billing, coverage, run
) -> None:
    contract = _agreement(store, account, asset, coverage)
    order = WorkOrderRepository(store).create(
        code="WO-COVER",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="normal",
        summary="Replace filter",
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        order.id,
        technician_id=technician.id,
        started_at=store.clock.now(),
        ended_at=store.clock.now() + timedelta(hours=1),
        rate_cents=12_000,
    )
    stock = InventoryRepository(store)
    part = stock.add_part(
        sku="FILTER", name="Filter", category="parts", unit_cost_cents=500, sell_price_cents=1_000
    )
    shelf = stock.add_location(code="WH", name="Store", kind="warehouse")
    stock.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=2)
    hold = stock.reserve(work_order_id=order.id, part_id=part.id, location_id=shelf.id, quantity=2)
    stock.issue(hold.id)
    lifecycle.complete(order.id, "Fitted")
    invoice = billing.invoice_work_order(order.id, number="INV-COVER", tax_rate_bp=1_000)
    labour, parts = billing.lines(invoice.id)
    assert labour.amount_cents == labour.unit_price_cents == 0
    assert "covered" in labour.description.lower()
    assert parts.quantity == 2
    if coverage == "labour_only":
        assert "covered" not in parts.description.lower()
        assert parts.amount_cents == 2_200
        assert (invoice.tax_cents, invoice.total_cents) == (220, 2_420)
    else:
        assert "covered" in parts.description.lower()
        assert parts.amount_cents == parts.unit_price_cents == 0
        assert invoice.tax_cents == invoice.total_cents == 0
    advance_to(store, "2026-03-03")
    assert billing.issue(invoice.id, issued_on="2026-03-03").status == "issued"
    status, output, err = run("invoice", "show", "INV-COVER")
    assert status == 0, err
    assert "Attended WO-COVER (60 min) (covered)" in output
    assert ("FILTER Filter (covered)" in output) == (coverage != "labour_only")


@pytest.mark.parametrize("reason", ["before_cover", "lapsed", "outside", "suspended"])
def test_labour_outside_the_agreement_remains_chargeable(
    store, account, site, asset, technician, billing, reason
) -> None:
    contract = _agreement(store, account, asset, "labour_only")
    if reason == "lapsed":
        store.clock.advance(timedelta(days=31))
    reported = store.clock.now() - timedelta(days=1 if reason == "before_cover" else 0)
    order = WorkOrderRepository(store).create(
        code="WO-OUT",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="normal",
        summary="Repair",
        reported_at=reported,
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        order.id,
        technician_id=technician.id,
        started_at=reported,
        ended_at=reported + timedelta(hours=1),
        rate_cents=12_000,
    )
    lifecycle.complete(order.id, "Repaired")
    if reason == "outside":
        ContractCoverage(store).uncover_asset(contract.id, asset.id)
    elif reason == "suspended":
        ContractLifecycle(store).suspend(contract.id, "On hold")
    invoice = billing.invoice_work_order(order.id, number="INV-OUT", tax_rate_bp=1_000)
    assert invoice.subtotal_cents == 12_000
    assert (invoice.tax_cents, invoice.total_cents) == (1_200, 13_200)
    assert "covered" not in billing.lines(invoice.id)[0].description.lower()


def test_a_job_done_inside_the_term_stays_covered_when_billed_after_it(
    store, account, site, asset, technician, billing
) -> None:
    contract = _agreement(store, account, asset, "labour_only")
    order = WorkOrderRepository(store).create(
        code="WO-LATE",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="normal",
        summary="Repair",
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        order.id,
        technician_id=technician.id,
        started_at=store.clock.now(),
        ended_at=store.clock.now() + timedelta(hours=1),
        rate_cents=12_000,
    )
    lifecycle.complete(order.id, "Repaired")
    billing.invoice_contract_period(
        contract.id, number="FEE", first="2026-03-01", last="2026-04-01"
    )
    store.clock.advance(timedelta(days=31))
    ContractLifecycle(store).expire(contract.id)
    invoice = billing.invoice_work_order(order.id, number="INV-LATE", tax_rate_bp=1_000)
    assert invoice.total_cents == 0
    assert "covered" in billing.lines(invoice.id)[0].description.lower()


def test_parts_are_billed_with_the_contract_markup(
    billing: BillingService,
    store: Store,
    account: Customer,
    site: Site,
    asset: Asset,
    technician: Technician,
) -> None:
    """Parts are fitted before the job closes, so they are issued first."""
    contract = _agreement(store, account, asset, "labour_only")
    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="MOTOR-40",
        name="Fan motor",
        category="motor",
        unit_cost_cents=4_000,
        sell_price_cents=6_000,
    )
    shelf = inventory.add_location(code="WH-1", name="Store", kind="warehouse")
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=5)
    job = WorkOrderRepository(store).create(
        code="WO-9",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        kind="corrective",
        priority="normal",
        summary="Fan motor failed",
        contract_id=contract.id,
    )
    WorkOrderLifecycle(store).start(job.id)
    reservation = inventory.reserve(
        work_order_id=job.id, part_id=part.id, location_id=shelf.id, quantity=2
    )
    inventory.issue(reservation.id)
    WorkOrderLabour(store).add(
        job.id,
        technician_id=technician.id,
        started_at=store.clock.now(),
        ended_at=store.clock.now() + timedelta(minutes=60),
        rate_cents=8_500,
    )
    WorkOrderLifecycle(store).complete(job.id, "motor replaced")
    invoice = billing.invoice_work_order(job.id, number="INV-2", tax_rate_bp=1_900)
    parts = [line for line in billing.lines(invoice.id) if line.kind == "parts"]
    assert parts[0].unit_price_cents == 6_600
    assert parts[0].amount_cents == 13_200


def test_only_a_completed_job_is_billed(
    billing: BillingService, account: Customer, site: Site, store: Store
) -> None:
    job = WorkOrderRepository(store).create(
        code="WO-2",
        customer_id=account.id,
        site_id=site.id,
        kind="inspection",
        priority="low",
        summary="Look at it",
    )
    with pytest.raises(ConflictError):
        billing.invoice_work_order(job.id, number="INV-3")


def test_a_job_with_nothing_on_it_cannot_be_billed(
    billing: BillingService, account: Customer, site: Site, store: Store
) -> None:
    job = WorkOrderRepository(store).create(
        code="WO-3",
        customer_id=account.id,
        site_id=site.id,
        kind="inspection",
        priority="low",
        summary="Look at it",
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(job.id)
    lifecycle.complete(job.id, "nothing to do")
    with pytest.raises(ConflictError):
        billing.invoice_work_order(job.id, number="INV-4")


def test_the_same_job_cannot_be_billed_twice(
    billing: BillingService, completed_job: WorkOrder
) -> None:
    billing.invoice_work_order(completed_job.id, number="INV-5")
    with pytest.raises(ConflictError):
        billing.invoice_work_order(completed_job.id, number="INV-6")


def test_a_contract_period_is_billed_with_its_tax(
    billing: BillingService, contract: Contract
) -> None:
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-7", first="2026-03-01", last="2026-05-31"
    )
    lines = billing.lines(invoice.id)
    assert len(lines) == 3
    assert invoice.subtotal_cents == 135_000
    assert invoice.tax_cents == 25_650
    assert all(line.kind == "contract_fee" for line in lines)


def test_a_partial_period_is_prorated(billing: BillingService, contract: Contract) -> None:
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-8", first="2026-03-16", last="2026-03-31"
    )
    assert invoice.subtotal_cents == 23_226


def test_issuing_sets_the_due_date_from_the_terms(
    billing: BillingService, completed_job: WorkOrder, store: Store
) -> None:
    invoice = billing.invoice_work_order(completed_job.id, number="INV-9")
    advance_to(store, "2026-03-10")
    issued = billing.issue(invoice.id, issued_on="2026-03-10")
    assert issued.status == "issued"
    assert issued.due_on == "2026-04-09"


def test_payments_move_the_invoice_to_paid(
    billing: BillingService, completed_job: WorkOrder, store: Store
) -> None:
    invoice = billing.invoice_work_order(completed_job.id, number="INV-10")
    advance_to(store, "2026-03-21")
    billing.issue(invoice.id, issued_on="2026-03-10")
    part = billing.record_payment(
        invoice.id, amount_cents=10_000, received_on="2026-03-20", method="bank_transfer"
    )
    assert part.status == "part_paid"
    assert billing.outstanding_cents(invoice.id) == invoice.total_cents - 10_000
    with pytest.raises(ConflictError):
        billing.record_payment(
            invoice.id,
            amount_cents=invoice.total_cents,
            received_on="2026-03-21",
            method="cash",
        )
    done = billing.record_payment(
        invoice.id,
        amount_cents=invoice.total_cents - 10_000,
        received_on="2026-03-21",
        method="cash",
    )
    assert done.status == "paid"
    assert billing.outstanding_cents(invoice.id) == 0


def test_a_draft_cannot_take_a_payment(billing: BillingService, completed_job: WorkOrder) -> None:
    invoice = billing.invoice_work_order(completed_job.id, number="INV-11")
    with pytest.raises(ConflictError):
        billing.record_payment(
            invoice.id, amount_cents=100, received_on="2026-03-20", method="cash"
        )


def test_a_draft_can_be_voided_once(billing: BillingService, completed_job: WorkOrder) -> None:
    invoice = billing.invoice_work_order(completed_job.id, number="INV-12")
    voided = billing.void(invoice.id, "raised against the wrong account")
    assert voided.status == "void"
    with pytest.raises(ConflictError):
        billing.void(invoice.id, "again")


def test_an_unknown_invoice_is_reported(billing: BillingService) -> None:
    with pytest.raises(NotFoundError):
        billing.get("inv_00000000000000000000000000")


def test_a_range_without_a_billable_period_is_refused(
    billing: BillingService, contract: Contract
) -> None:
    with pytest.raises(ValidationError):
        billing.invoice_contract_period(
            contract.id, number="INV-13", first="2026-05-01", last="2026-04-01"
        )


def _issued_invoice(store, contract, asset, billing, *, code: str, number: str):
    """A completed, invoiced and issued job, ready to be credited."""
    from datetime import timedelta

    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = TechnicianRepository(store).create(code=f"T-{code[-2:]}", name="Sam Rivera")
    now = billing._store.clock.now()
    order = WorkOrderRepository(store).create(
        code=code,
        customer_id=contract.customer_id,
        site_id=asset.site_id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=now,
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=now - timedelta(hours=2),
        ended_at=now,
        rate_cents=8_500,
        billable=True,
    )
    lifecycle.complete(order.id, resolution_note="Fixed")
    invoice = billing.invoice_work_order(order.id, number=number)
    advance_to(store, "2026-03-03")
    billing.issue(invoice.id, issued_on="2026-03-03")
    return invoice


def test_a_credit_takes_money_off_what_is_owed(store, contract, asset, billing) -> None:
    invoice = _issued_invoice(store, contract, asset, billing, code="WO-77", number="INV-77")
    before = billing.outstanding_cents(invoice.id)
    note = billing.credit(invoice.id, number="CN-1", amount_cents=1_000, reason="late arrival")
    assert note.amount_cents == 1_000
    assert billing.credited_cents(invoice.id) == 1_000
    assert billing.outstanding_cents(invoice.id) == before - 1_000
    assert [item.number for item in billing.credits(invoice.id)] == ["CN-1"]


def test_a_credit_cannot_exceed_what_is_owed(store, contract, asset, billing) -> None:
    invoice = _issued_invoice(store, contract, asset, billing, code="WO-78", number="INV-78")
    with pytest.raises(ConflictError):
        billing.credit(
            invoice.id,
            number="CN-2",
            amount_cents=invoice.total_cents + 1,
            reason="too much",
        )


def test_a_leap_february_is_prorated_by_its_own_days(store, account, asset, billing) -> None:
    """A month is as long as the calendar says, not thirty days."""
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-9",
        name="Leap cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=29_000,
        labour_rate_cents=8_500,
        tax_rate_bp=0,
        parts_markup_bp=0,
        starts_on="2028-01-01",
        ends_on="2028-12-31",
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    contract = ContractLifecycle(store).activate(drafted.id)

    invoice = billing.invoice_contract_period(
        contract.id, number="INV-LEAP", first="2028-02-15", last="2028-02-29"
    )
    assert invoice.subtotal_cents == 15_000


def test_an_invoice_with_nothing_on_it_cannot_be_issued(store: Store, account) -> None:
    """An empty invoice asks for nothing and still starts the clock."""
    from fieldmark.domain.billing import BillingService

    billing = BillingService(store)
    draft = billing._draft(number="IN-EMPTY", customer_id=account.id, lines=[])
    with pytest.raises(ConflictError):
        billing.issue(draft.id)
    assert billing.get(draft.id).status == "draft"


def test_an_invoice_with_a_line_still_goes_out(store: Store, account) -> None:
    """The refusal is about the empty draft, not about issuing at all."""
    from fieldmark.domain.billing import BillingService

    billing = BillingService(store)
    draft = billing._draft(
        number="IN-ONE",
        customer_id=account.id,
        lines=[("labour", "two hours", 2, 8_500, 17_000, 1_700)],
    )
    issued = billing.issue(draft.id, issued_on="2026-03-01")
    assert issued.status == "issued"


def test_two_credits_cannot_be_written_from_the_same_balance(
    store, contract, asset, billing
) -> None:
    """The writer reads the balance itself, so a second note sees the first."""
    invoice = _issued_invoice(store, contract, asset, billing, code="WO-79", number="INV-79")
    first = billing.outstanding_cents(invoice.id)
    billing.credit(invoice.id, number="CN-79", amount_cents=first, reason="billed in error")
    with pytest.raises(ConflictError) as refused:
        billing.credit(invoice.id, number="CN-80", amount_cents=first, reason="again")
    assert "more than is still owed" in str(refused.value)


def test_the_markup_reads_the_day_where_the_machine_stands(store, account, contract) -> None:
    """A call at half past ten at night in Cairo is stored as the day before."""
    from datetime import datetime, timezone

    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    site = SiteRepository(store).create(
        customer_id=account.id, code="CAI", name="Cairo plant", timezone="Africa/Cairo"
    )
    chiller = AssetRepository(store).create(
        site_id=site.id, code="CH-9", name="Chiller", category="hvac"
    )
    ContractCoverage(store).cover_asset(contract.id, chiller.id)
    # 22:30 UTC on 1 March is 00:30 on 2 March in Cairo, the contract's first day.
    reported = datetime(2026, 3, 1, 22, 30, tzinfo=timezone.utc)
    order = WorkOrderRepository(store).create(
        code="WO-MK-1",
        customer_id=account.id,
        site_id=site.id,
        asset_id=chiller.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=reported,
    )
    technician = TechnicianRepository(store).create(code="T-90", name="Sam Rivera")
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=reported,
        ended_at=reported + timedelta(hours=2),
        rate_cents=8_500,
    )
    lifecycle.complete(order.id, resolution_note="Fixed")
    billing = BillingService(store)
    billing.invoice_work_order(order.id, number="INV-MK-1")
    billed = WorkOrderRepository(store).get(order.id)
    assert billing._markup_for(billed) == contract.parts_markup_bp


def test_a_credit_lands_on_the_account_the_bill_was_sent_to(
    store, contract, asset, billing
) -> None:
    """The note takes its account off the bill, not from whoever writes it."""
    from fieldmark.domain.credits import CreditNotes

    invoice = _issued_invoice(store, contract, asset, billing, code="WO-81", number="INV-81")
    note = CreditNotes(store).add(
        invoice_id=invoice.id,
        number="CN-81",
        amount_cents=500,
        reason="short visit",
    )
    assert note.customer_id == contract.customer_id
