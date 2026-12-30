"""Work orders: opening a job, its promises, its hours and its life."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fieldmark.clock import FrozenClock
from fieldmark.db.store import Store
from fieldmark.domain.assets import Asset, AssetRepository
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.customers import Customer, CustomerRepository
from fieldmark.domain.sites import Site, SiteRepository
from fieldmark.domain.technicians import Technician, TechnicianRepository
from fieldmark.domain.workorder_labour import WorkOrderLabour
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError

UTC = timezone.utc


@pytest.fixture
def site(store: Store, account: Customer) -> Site:
    return SiteRepository(store).create(
        customer_id=account.id,
        code="HQ",
        name="Head office",
        timezone="UTC",
        service_window_start="08:00",
        service_window_end="18:00",
    )


@pytest.fixture
def orders(store: Store) -> WorkOrderRepository:
    return WorkOrderRepository(store)


@pytest.fixture
def technician(store: Store) -> Technician:
    return TechnicianRepository(store).create(code="T-01", name="Sam Rivera")


def open_job(
    orders: WorkOrderRepository, account: Customer, site: Site, **overrides: object
) -> WorkOrder:
    values: dict[str, object] = {
        "code": "WO-1001",
        "customer_id": account.id,
        "site_id": site.id,
        "kind": "corrective",
        "priority": "high",
        "summary": "Chiller not cooling",
    }
    values.update(overrides)
    return orders.create(**values)  # type: ignore[arg-type]


def test_a_job_opens_as_a_draft_without_promises(
    orders: WorkOrderRepository, account: Customer, site: Site
) -> None:
    job = open_job(orders, account, site)
    assert job.status == "draft"
    assert job.response_due_at is None
    assert job.resolution_due_at is None


def test_a_job_under_a_contract_carries_its_promises(
    orders: WorkOrderRepository, account: Customer, site: Site, contract: Contract, asset: Asset
) -> None:
    reported = datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    job = open_job(
        orders,
        account,
        site,
        contract_id=contract.id,
        asset_id=asset.id,
        reported_at=reported,
    )
    assert job.response_due_at == "2026-03-02T10:00:00Z"
    assert job.resolution_due_at == "2026-03-02T17:00:00Z"


def test_a_site_from_another_customer_is_refused(
    orders: WorkOrderRepository, account: Customer, store: Store
) -> None:
    other = CustomerRepository(store).create(code="OTHER", name="Other")
    other_site = SiteRepository(store).create(
        customer_id=other.id, code="HQ", name="HQ", timezone="UTC"
    )
    with pytest.raises(ValidationError) as raised:
        open_job(orders, account, other_site)
    assert raised.value.context["field"] == "site_id"


def test_equipment_must_stand_at_the_site(
    orders: WorkOrderRepository, account: Customer, site: Site, store: Store
) -> None:
    depot = SiteRepository(store).create(
        customer_id=account.id, code="DEPOT", name="Depot", timezone="UTC"
    )
    elsewhere = AssetRepository(store).create(
        site_id=depot.id, code="P-01", name="Pump", category="pump"
    )
    with pytest.raises(ValidationError):
        open_job(orders, account, site, asset_id=elsewhere.id)


def test_a_contract_must_cover_the_equipment(
    orders: WorkOrderRepository, account: Customer, site: Site, contract: Contract, store: Store
) -> None:
    spare = AssetRepository(store).create(
        site_id=site.id, code="P-02", name="Spare pump", category="pump"
    )
    with pytest.raises(ValidationError) as raised:
        open_job(orders, account, site, contract_id=contract.id, asset_id=spare.id)
    assert raised.value.context["field"] == "contract_id"


def test_a_draft_contract_carries_no_promise(
    orders: WorkOrderRepository, account: Customer, site: Site, store: Store
) -> None:
    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="DRAFT-1",
        name="Draft",
        coverage="labour_only",
        billing_cadence="monthly",
        price_cents=1000,
        labour_rate_cents=1000,
        starts_on="2026-03-01",
        ends_on="2026-09-01",
    )
    with pytest.raises(ValidationError) as raised:
        open_job(orders, account, site, contract_id=drafted.id)
    assert raised.value.context["status"] == "draft"


def test_codes_are_unique(orders: WorkOrderRepository, account: Customer, site: Site) -> None:
    open_job(orders, account, site)
    with pytest.raises(ConflictError):
        open_job(orders, account, site, code="wo-1001")


def test_the_life_of_a_job(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    lifecycle = WorkOrderLifecycle(store)
    job = open_job(orders, account, site)
    scheduled = lifecycle.schedule(
        job.id, technician_id=technician.id, scheduled_for=clock.now() + timedelta(hours=2)
    )
    assert scheduled.status == "scheduled"
    assert scheduled.assigned_technician_id == technician.id
    started = lifecycle.start(job.id)
    assert started.status == "in_progress"
    assert started.responded_at is not None
    assert lifecycle.hold(job.id, "waiting for a part").status == "on_hold"
    assert lifecycle.resume(job.id).status == "in_progress"
    done = lifecycle.complete(job.id, "replaced the fan motor")
    assert done.status == "completed"
    assert done.completed_at is not None
    assert lifecycle.mark_invoiced(job.id).status == "invoiced"
    with pytest.raises(ConflictError):
        lifecycle.start(job.id)


def _started_job(orders, account, site, technician, store, code: str = "WO-1"):
    """A job already booked and attended once, ready for a lifecycle move."""
    lifecycle = WorkOrderLifecycle(store)
    job = open_job(orders, account, site, code=code)
    lifecycle.schedule(job.id, technician_id=technician.id, scheduled_for=store.clock.now())
    lifecycle.start(job.id)
    return job, lifecycle


def test_a_completed_job_needs_a_note(
    orders: WorkOrderRepository, account: Customer, site: Site, technician: Technician, store: Store
) -> None:
    job, lifecycle = _started_job(orders, account, site, technician, store)
    with pytest.raises(ValidationError):
        lifecycle.complete(job.id, "   ")


def test_an_inactive_technician_cannot_be_booked(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
) -> None:
    TechnicianRepository(store).change_status(technician.id, "inactive")
    job = open_job(orders, account, site)
    with pytest.raises(ConflictError):
        WorkOrderLifecycle(store).schedule(
            job.id, technician_id=technician.id, scheduled_for=store.clock.now()
        )


def test_hours_are_priced_and_cannot_overlap(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    labour = WorkOrderLabour(store)
    job, _lifecycle = _started_job(orders, account, site, technician, store)
    start = clock.now()
    entry = labour.add(
        job.id,
        technician_id=technician.id,
        started_at=start,
        ended_at=start + timedelta(minutes=90),
        rate_cents=8_500,
    )
    assert entry.minutes == 90
    assert labour.value_cents(job.id) == 12_750
    with pytest.raises(ConflictError):
        labour.add(
            job.id,
            technician_id=technician.id,
            started_at=start + timedelta(minutes=30),
            ended_at=start + timedelta(minutes=60),
            rate_cents=8_500,
        )


def test_a_visit_cannot_be_booked_before_the_job_was_reported(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    job = open_job(orders, account, site)
    with pytest.raises(ValidationError):
        WorkOrderLifecycle(store).schedule(
            job.id,
            technician_id=technician.id,
            scheduled_for=clock.now() - timedelta(hours=2),
        )
    booked = WorkOrderLifecycle(store).schedule(
        job.id,
        technician_id=technician.id,
        scheduled_for=clock.now() + timedelta(hours=2),
    )
    assert booked.status == "scheduled"


def test_hours_cannot_be_booked_for_a_day_that_has_not_happened(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    labour = WorkOrderLabour(store)
    job, _lifecycle = _started_job(orders, account, site, technician, store)
    tomorrow = clock.now() + timedelta(days=1)
    with pytest.raises(ValidationError):
        labour.add(
            job.id,
            technician_id=technician.id,
            started_at=tomorrow,
            ended_at=tomorrow + timedelta(hours=2),
            rate_cents=8_500,
        )
    # The same day still lands, so the work written up after the visit is kept.
    today = clock.now()
    entry = labour.add(
        job.id,
        technician_id=technician.id,
        started_at=today,
        ended_at=today + timedelta(hours=2),
        rate_cents=8_500,
    )
    assert entry.minutes == 120


def test_a_billable_hour_cannot_be_booked_at_nothing(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    """A billable hour at nothing is a typo; work given away is booked unbillable."""
    labour = WorkOrderLabour(store)
    job, _lifecycle = _started_job(orders, account, site, technician, store)
    start = clock.now()
    with pytest.raises(ValidationError):
        labour.add(
            job.id,
            technician_id=technician.id,
            started_at=start,
            ended_at=start + timedelta(hours=1),
            rate_cents=0,
        )
    entry = labour.add(
        job.id,
        technician_id=technician.id,
        started_at=start,
        ended_at=start + timedelta(hours=1),
        rate_cents=0,
        billable=False,
    )
    assert entry.minutes == 60


def test_unbillable_hours_do_not_reach_the_invoice(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    labour = WorkOrderLabour(store)
    job, _lifecycle = _started_job(orders, account, site, technician, store)
    start = clock.now()
    labour.add(
        job.id,
        technician_id=technician.id,
        started_at=start,
        ended_at=start + timedelta(minutes=60),
        rate_cents=6_000,
        billable=False,
    )
    assert labour.value_cents(job.id) == 0


def test_promises_are_reported_as_met_or_missed(
    orders: WorkOrderRepository,
    account: Customer,
    site: Site,
    contract: Contract,
    asset: Asset,
    technician: Technician,
    store: Store,
    clock: FrozenClock,
) -> None:
    lifecycle = WorkOrderLifecycle(store)
    job = open_job(orders, account, site, contract_id=contract.id, asset_id=asset.id)
    assert lifecycle.sla_state(job.id).response.state == "pending"
    lifecycle.schedule(job.id, technician_id=technician.id, scheduled_for=clock.now())
    lifecycle.start(job.id)
    assert lifecycle.sla_state(job.id).response.state == "met"
    clock.advance(timedelta(hours=10))
    state = lifecycle.sla_state(job.id)
    assert state.resolution.state == "missed"
    assert state.resolution.late_minutes > 0


def test_a_job_without_a_contract_makes_no_promise(
    orders: WorkOrderRepository, account: Customer, site: Site, store: Store
) -> None:
    job = open_job(orders, account, site)
    state = WorkOrderLifecycle(store).sla_state(job.id)
    assert state.response.state == "none"
    assert state.resolution.state == "none"


def test_open_jobs_and_counts(orders: WorkOrderRepository, account: Customer, site: Site) -> None:
    open_job(orders, account, site, code="WO-1")
    open_job(orders, account, site, code="WO-2")
    assert len(orders.list_open()) == 2
    assert orders.count_by_status() == {"draft": 2}


def test_reopening_a_completed_job_clears_the_completion(
    orders, account, site, technician, store
) -> None:
    job, lifecycle = _started_job(orders, account, site, technician, store)
    lifecycle.complete(job.id, resolution_note="Replaced the board")
    reopened = lifecycle.reopen(job.id, reason="The same fault came back")
    assert reopened.status == "in_progress"
    assert reopened.completed_at is None
    assert reopened.resolution_note is None


def test_an_invoiced_job_cannot_be_reopened(orders, account, site, technician, store) -> None:
    job, lifecycle = _started_job(orders, account, site, technician, store)
    lifecycle.complete(job.id, resolution_note="Done")
    lifecycle.mark_invoiced(job.id)
    with pytest.raises(ConflictError):
        lifecycle.reopen(job.id, reason="Late complaint")


def test_a_reopen_needs_a_reason(orders, account, site, technician, store) -> None:
    job, lifecycle = _started_job(orders, account, site, technician, store)
    lifecycle.complete(job.id, resolution_note="Done")
    with pytest.raises(ValidationError):
        lifecycle.reopen(job.id, reason="   ")


def test_a_follow_up_job_remembers_what_it_follows(store, account, site, contract) -> None:
    orders = WorkOrderRepository(store)
    first = open_job(orders, account, site, code="WO-500")
    second = orders.create(
        code="WO-500-2",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Return visit",
        follows_up_id=first.id,
    )
    assert second.follows_up_id == first.id
    assert [job.code for job in orders.follow_ups(first.id)] == ["WO-500-2"]
    assert orders.follow_ups(second.id) == []


def test_a_follow_up_must_stay_at_the_same_place(store, account, site, contract, asset) -> None:
    from fieldmark.domain.sites import SiteRepository

    orders = WorkOrderRepository(store)
    first = open_job(orders, account, site, code="WO-501")
    elsewhere = SiteRepository(store).create(
        customer_id=account.id, code="ST-9", name="Depot", timezone="UTC"
    )
    with pytest.raises(ValidationError):
        orders.create(
            code="WO-501-2",
            customer_id=account.id,
            site_id=elsewhere.id,
            kind="corrective",
            priority="high",
            summary="Return visit",
            follows_up_id=first.id,
        )


def test_a_follow_up_cannot_follow_a_cancelled_job(
    orders: WorkOrderRepository, account: Customer, site: Site, store: Store
) -> None:
    """A cancelled job was work nobody did, so nothing came back from it."""
    first = open_job(orders, account, site)
    WorkOrderLifecycle(store).cancel(first.id, "customer withdrew the call")
    with pytest.raises(ValidationError):
        orders.create(
            code="WO-501",
            customer_id=account.id,
            site_id=site.id,
            kind="corrective",
            priority="high",
            summary="Same fault again",
            follows_up_id=first.id,
        )


def test_hours_booked_after_midnight_in_cairo_are_todays_work(store, account) -> None:
    """The clock reads UTC; the operator books the evening they just worked."""
    from datetime import datetime, timedelta, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorders import WorkOrderRepository

    # Half past midnight on 3 March in Cairo is 22:30 on 2 March in UTC.
    store.clock = FrozenClock(instant=datetime(2026, 3, 2, 22, 30, tzinfo=timezone.utc))
    site = SiteRepository(store).create(
        customer_id=account.id, code="CAI", name="Cairo plant", timezone="Africa/Cairo"
    )
    AssetRepository(store).create(site_id=site.id, code="CH-7", name="Chiller", category="hvac")
    order = WorkOrderRepository(store).create(
        code="WO-LB-1",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 21, 0, tzinfo=timezone.utc),
    )
    technician = TechnicianRepository(store).create(code="T-77", name="Sam Rivera")
    # 01:00 UTC on 3 March is 03:00 the same morning in Cairo: today's work.
    start = datetime(2026, 3, 3, 1, 0, tzinfo=timezone.utc)
    entry = WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=start,
        ended_at=start + timedelta(hours=1),
        rate_cents=8_500,
    )
    assert entry.minutes == 60
