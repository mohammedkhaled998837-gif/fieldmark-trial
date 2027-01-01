"""Contracts: drafting, promises, coverage and the life they move through."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fieldmark.clock import FrozenClock
from fieldmark.db.store import Store
from fieldmark.domain.assets import Asset, AssetRepository
from fieldmark.domain.billing import BillingService
from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contract_lifecycle import ContractLifecycle
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.customers import Customer, CustomerRepository
from fieldmark.domain.sites import SiteRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from tests.desk_day import advance_to


@pytest.fixture
def contracts(store: Store) -> ContractRepository:
    return ContractRepository(store)


@pytest.fixture
def coverage(store: Store) -> ContractCoverage:
    return ContractCoverage(store)


@pytest.fixture
def lifecycle(store: Store) -> ContractLifecycle:
    return ContractLifecycle(store)


def draft(contracts: ContractRepository, account: Customer, **overrides: object) -> Contract:
    """A valid draft contract, with only the fields a test cares about changed."""
    values: dict[str, object] = {
        "customer_id": account.id,
        "code": "PM-2026",
        "name": "Preventive cover",
        "coverage": "parts_and_labour",
        "billing_cadence": "monthly",
        "price_cents": 45_000,
        "labour_rate_cents": 8_500,
        "starts_on": "2026-03-01",
        "ends_on": "2027-02-28",
        "tax_rate_bp": 1_900,
        "parts_markup_bp": 1_500,
    }
    values.update(overrides)
    return contracts.create(**values)  # type: ignore[arg-type]


def test_a_new_contract_is_a_draft_with_a_promise_for_every_priority(
    contracts: ContractRepository, account: Customer, store: Store
) -> None:
    contract = draft(contracts, account)
    assert contract.status == "draft"
    assert contract.price_cents == 45_000
    assert contract.tax_rate_bp == 1_900
    terms = contracts.sla_terms(contract.id)
    assert [term.priority for term in terms] == ["low", "normal", "high", "critical"]
    assert contracts.term_for(contract.id, "critical").response_minutes == 30
    assert [entry.action for entry in store.audit_trail("contract", contract.id)] == [
        "contract.created"
    ]


def test_a_code_can_only_be_used_once_per_customer(
    contracts: ContractRepository, account: Customer
) -> None:
    draft(contracts, account)
    with pytest.raises(ConflictError):
        draft(contracts, account, code="pm-2026")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("price_cents", -1),
        ("labour_rate_cents", -5),
        ("tax_rate_bp", 10_001),
        ("parts_markup_bp", 10_001),
        ("notice_days", 400),
        ("coverage", "everything"),
        ("billing_cadence", "weekly"),
        ("starts_on", "2026-13-01"),
    ],
)
def test_values_outside_their_rules_are_refused(
    contracts: ContractRepository, account: Customer, field: str, value: object
) -> None:
    with pytest.raises(ValidationError):
        draft(contracts, account, **{field: value})


def test_a_contract_must_run_for_at_least_a_month(
    contracts: ContractRepository, account: Customer
) -> None:
    with pytest.raises(ValidationError) as raised:
        draft(contracts, account, starts_on="2026-03-01", ends_on="2026-03-20")
    assert raised.value.context["field"] == "ends_on"


def test_a_promise_cannot_resolve_sooner_than_it_responds(
    contracts: ContractRepository, account: Customer
) -> None:
    contract = draft(contracts, account)
    with pytest.raises(ValidationError):
        contracts.set_sla_term(
            contract.id, priority="high", response_minutes=120, resolution_minutes=60
        )
    updated = contracts.set_sla_term(
        contract.id, priority="high", response_minutes=45, resolution_minutes=240
    )
    assert updated.response_minutes == 45
    assert contracts.term_for(contract.id, "high").resolution_minutes == 240


def test_a_contract_cannot_come_into_force_without_equipment(
    contracts: ContractRepository, account: Customer, lifecycle: ContractLifecycle
) -> None:
    contract = draft(contracts, account)
    with pytest.raises(ConflictError) as raised:
        lifecycle.activate(contract.id)
    assert "covers any equipment" in raised.value.message


def test_equipment_from_another_customer_cannot_be_covered(
    contracts: ContractRepository, account: Customer, coverage: ContractCoverage, store: Store
) -> None:
    other = CustomerRepository(store).create(code="OTHER", name="Other Ltd")
    other_site = SiteRepository(store).create(
        customer_id=other.id, code="HQ", name="Other HQ", timezone="UTC"
    )
    their_asset = AssetRepository(store).create(
        site_id=other_site.id, code="P-01", name="Pump", category="pump"
    )
    contract = draft(contracts, account)
    with pytest.raises(ValidationError) as raised:
        coverage.cover_asset(contract.id, their_asset.id)
    assert raised.value.context["field"] == "asset_id"


def test_coverage_is_recorded_once_and_can_be_withdrawn(
    contracts: ContractRepository,
    account: Customer,
    coverage: ContractCoverage,
    asset: Asset,
    store: Store,
) -> None:
    contract = draft(contracts, account)
    coverage.cover_asset(contract.id, asset.id)
    assert [item.code for item in coverage.covered_assets(contract.id)] == ["CH-01"]
    with pytest.raises(ConflictError):
        coverage.cover_asset(contract.id, asset.id)
    coverage.uncover_asset(contract.id, asset.id)
    assert coverage.covered_assets(contract.id) == []
    actions = [entry.action for entry in store.audit_trail("contract", contract.id)]
    assert actions == ["contract.created", "contract.asset_covered", "contract.asset_uncovered"]


def test_coverage_cannot_begin_before_the_contract(
    contracts: ContractRepository, account: Customer, coverage: ContractCoverage, asset: Asset
) -> None:
    contract = draft(contracts, account)
    with pytest.raises(ValidationError) as raised:
        coverage.cover_asset(contract.id, asset.id, covered_from="2026-02-01")
    assert raised.value.context["field"] == "covered_from"


def test_the_life_of_a_contract(
    contracts: ContractRepository,
    account: Customer,
    coverage: ContractCoverage,
    lifecycle: ContractLifecycle,
    asset: Asset,
    store: Store,
) -> None:
    contract = draft(contracts, account)
    coverage.cover_asset(contract.id, asset.id)
    assert lifecycle.activate(contract.id).status == "active"
    assert lifecycle.suspend(contract.id, "customer dispute").status == "suspended"
    assert lifecycle.resume(contract.id).status == "active"
    assert lifecycle.cancel(contract.id, "site closed").status == "cancelled"
    with pytest.raises(ConflictError) as raised:
        lifecycle.activate(contract.id)
    assert raised.value.context["status"] == "cancelled"
    actions = [entry.action for entry in store.audit_trail("contract", contract.id)]
    assert actions[-3:] == ["contract.suspended", "contract.active", "contract.cancelled"]


def test_a_contract_only_expires_once_its_end_date_has_passed(
    contracts: ContractRepository,
    account: Customer,
    coverage: ContractCoverage,
    lifecycle: ContractLifecycle,
    asset: Asset,
    store: Store,
    clock: FrozenClock,
) -> None:
    contract = draft(contracts, account, starts_on="2026-03-01", ends_on="2026-05-31")
    coverage.cover_asset(contract.id, asset.id)
    lifecycle.activate(contract.id)
    with pytest.raises(ConflictError) as raised:
        lifecycle.expire(contract.id)
    assert raised.value.context["ends_on"] == "2026-05-31"
    clock.advance(timedelta(days=120))
    with pytest.raises(ConflictError):
        lifecycle.expire(contract.id)
    billing = BillingService(store)
    billed = billing.invoice_contract_period(
        contract.id, number="INV-EXP", first="2026-03-01", last="2026-05-31"
    )
    billing.issue(billed.id, issued_on="2026-05-31")
    assert lifecycle.expire(contract.id).status == "expired"


def test_a_closed_contract_takes_no_more_equipment(
    contracts: ContractRepository,
    account: Customer,
    coverage: ContractCoverage,
    lifecycle: ContractLifecycle,
    asset: Asset,
) -> None:
    contract = draft(contracts, account)
    lifecycle.cancel(contract.id, "never signed")
    with pytest.raises(ConflictError):
        coverage.cover_asset(contract.id, asset.id)


def test_billing_periods_follow_the_cadence(
    contracts: ContractRepository, account: Customer
) -> None:
    contract = draft(contracts, account, billing_cadence="quarterly", starts_on="2026-01-01")
    periods = contracts.billing_periods(contract.id, first="2026-01-01", last="2026-12-31")
    assert len(periods) == 4
    assert periods[0][0].isoformat() == "2026-01-01"


def test_unknown_contracts_are_reported(contracts: ContractRepository) -> None:
    with pytest.raises(NotFoundError):
        contracts.get("con_00000000000000000000000000")
    with pytest.raises(NotFoundError):
        contracts.term_for("con_00000000000000000000000000", "high")


def test_renewal_continues_the_term_and_keeps_the_terms(
    contracts: ContractRepository, account: Customer, coverage: ContractCoverage, asset: Asset
) -> None:
    original = draft(contracts, account)
    coverage.cover_asset(original.id, asset.id)
    lifecycle = ContractLifecycle(store_of(contracts))
    lifecycle.activate(original.id)
    contracts.set_maintenance_cadence(original.id, days=90)
    renewed = contracts.renew(original.id, code="PM-2027")
    assert renewed.code == "PM-2027"
    assert renewed.status == "draft"
    assert renewed.starts_on == "2027-03-01"
    assert renewed.ends_on == "2028-02-28"
    assert renewed.price_cents == original.price_cents
    assert renewed.pm_interval_days == 90
    assert sorted(term.priority for term in contracts.sla_terms(renewed.id)) == [
        "critical",
        "high",
        "low",
        "normal",
    ]


def test_a_draft_cannot_be_renewed(contracts: ContractRepository, account: Customer) -> None:
    original = draft(contracts, account)
    with pytest.raises(ConflictError):
        contracts.renew(original.id, code="PM-2028")


def test_a_renewal_cannot_take_a_code_already_used(
    contracts: ContractRepository, account: Customer, coverage: ContractCoverage, asset: Asset
) -> None:
    original = draft(contracts, account)
    coverage.cover_asset(original.id, asset.id)
    ContractLifecycle(store_of(contracts)).activate(original.id)
    with pytest.raises(ConflictError):
        contracts.renew(original.id, code="PM-2026")


def store_of(contracts: ContractRepository):
    """The store a repository was built on, so a test can drive the lifecycle."""
    return contracts._store


def test_a_fee_changes_only_from_the_day_the_book_is_billed_up_to(
    store, account, site, contract
) -> None:
    """The fee is read at billing time, so a change behind the bills would reprice them."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.errors import ConflictError

    contracts = ContractRepository(store)
    billing = BillingService(store)
    first = billing.invoice_contract_period(
        contract.id, number="INV-C1", first="2026-03-01", last="2026-03-31"
    )
    advance_to(store, "2026-04-01")
    billing.issue(first.id, issued_on="2026-03-31")

    # A period before the change is on a bill; the change may start the day after.
    repriced = contracts.reprice(contract.id, price_cents=52_000, from_day="2026-04-01")
    assert repriced.price_cents == 52_000
    with pytest.raises(ConflictError):
        contracts.reprice(contract.id, price_cents=60_000, from_day="2026-03-01")
    with pytest.raises(ValidationError):
        # A change in the middle of a period would reprice the days before it.
        contracts.reprice(contract.id, price_cents=60_000, from_day="2026-04-15")
    with pytest.raises(ValidationError):
        contracts.reprice(contract.id, price_cents=60_000, from_day="2026-02-01")


def test_a_contract_cannot_be_cancelled_with_a_served_period_unbilled(
    store, account, site, contract
) -> None:
    """A cancelled term cannot be billed afterwards, so its earned fee would be lost."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.errors import ConflictError

    store.clock.advance(timedelta(days=45))
    lifecycle = ContractLifecycle(store)
    with pytest.raises(ConflictError):
        lifecycle.cancel(contract.id, "customer left")
    billing = BillingService(store)
    billed = billing.invoice_contract_period(
        contract.id, number="INV-C2", first="2026-03-01", last="2026-04-15"
    )
    billing.issue(billed.id, issued_on="2026-04-15")
    cancelled = lifecycle.cancel(contract.id, "customer left")
    assert cancelled.status == "cancelled"


def test_a_retired_asset_cannot_be_taken_under_cover(store, account, site) -> None:
    """The contract promises visits; a retired machine is one nobody will visit."""
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.errors import ConflictError

    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-77", name="Chiller", category="chiller"
    )
    AssetRepository(store).change_status(asset.id, "retired")
    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-77",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    with pytest.raises(ConflictError) as refused:
        ContractCoverage(store).cover_asset(drafted.id, asset.id)
    assert "retired asset" in str(refused.value)


def test_live_equipment_is_still_taken_under_cover(store, account, site) -> None:
    """The refusal is about retirement, not about covering equipment at all."""
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contracts import ContractRepository

    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-78", name="Chiller", category="chiller"
    )
    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-78",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    assert [item.id for item in ContractCoverage(store).covered_assets(drafted.id)] == [asset.id]


def test_equipment_with_open_work_cannot_be_taken_off_cover(store, account, site) -> None:
    """The job is billed under the contract; uncovering the machine leaves it outside."""
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.workorders import WorkOrderRepository
    from fieldmark.errors import ConflictError

    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-81", name="Chiller", category="chiller"
    )
    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-81",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    coverage = ContractCoverage(store)
    coverage.cover_asset(drafted.id, asset.id)
    ContractLifecycle(store).activate(drafted.id)
    WorkOrderRepository(store).create(
        code="WO-81",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=drafted.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    with pytest.raises(ConflictError) as refused:
        coverage.uncover_asset(drafted.id, asset.id)
    assert "open work" in str(refused.value)
    assert [item.id for item in coverage.covered_assets(drafted.id)] == [asset.id]


def test_equipment_with_no_open_work_comes_off_cover(store, account, site) -> None:
    """The refusal is about the open job, not about uncovering at all."""
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contracts import ContractRepository

    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-82", name="Chiller", category="chiller"
    )
    drafted = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-82",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    coverage = ContractCoverage(store)
    coverage.cover_asset(drafted.id, asset.id)
    coverage.uncover_asset(drafted.id, asset.id)
    assert coverage.covered_assets(drafted.id) == []


def test_a_closed_contract_cannot_take_a_new_promise(store, account, asset) -> None:
    """A promise is what the customer holds while the contract runs, and it has ended."""
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.errors import ConflictError

    repository = ContractRepository(store)
    drafted = repository.create(
        customer_id=account.id,
        code="PM-91",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    from fieldmark.domain.contract_coverage import ContractCoverage

    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    lifecycle = ContractLifecycle(store)
    lifecycle.activate(drafted.id)
    lifecycle.cancel(drafted.id, reason="customer moved")
    with pytest.raises(ConflictError) as refused:
        repository.set_sla_term(
            drafted.id, priority="high", response_minutes=60, resolution_minutes=480
        )
    assert "closed contract" in str(refused.value)


def test_every_change_to_a_closed_contract_is_refused(store, account, asset) -> None:
    """One rule, one place: the promise, the price, the cadence and the equipment."""
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.errors import ConflictError

    repository = ContractRepository(store)
    drafted = repository.create(
        customer_id=account.id,
        code="PM-92",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-03-01",
        ends_on="2027-02-28",
    )
    coverage = ContractCoverage(store)
    coverage.cover_asset(drafted.id, asset.id)
    lifecycle = ContractLifecycle(store)
    lifecycle.activate(drafted.id)
    lifecycle.cancel(drafted.id, reason="customer moved")

    changes = {
        "promise": lambda: repository.set_sla_term(
            drafted.id, priority="high", response_minutes=60, resolution_minutes=480
        ),
        "price": lambda: repository.reprice(drafted.id, price_cents=48_000, from_day="2026-04-01"),
        "cadence": lambda: repository.set_maintenance_cadence(drafted.id, days=90),
        "equipment": lambda: coverage.cover_asset(drafted.id, asset.id),
        "coverage": lambda: coverage.uncover_asset(drafted.id, asset.id),
    }
    for name, change in changes.items():
        with pytest.raises(ConflictError) as refused:
            change()
        assert "closed contract" in str(refused.value), name
    assert repository.get(drafted.id).status == "cancelled"


def test_a_contract_reaches_its_end_date_where_the_equipment_stands(store, account) -> None:
    """The clock reads UTC; the last day of a term ends where the site is."""
    from datetime import datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.errors import ConflictError

    clock = FrozenClock(instant=datetime(2026, 3, 2, 10, 0, tzinfo=timezone.utc))
    store.clock = clock
    site = SiteRepository(store).create(
        customer_id=account.id, code="CAI", name="Cairo plant", timezone="Africa/Cairo"
    )
    chiller = AssetRepository(store).create(
        site_id=site.id, code="CH-31", name="Chiller", category="hvac"
    )
    repository = ContractRepository(store)
    drafted = repository.create(
        customer_id=account.id,
        code="PM-93",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        starts_on="2026-02-01",
        ends_on="2026-03-03",
    )
    ContractCoverage(store).cover_asset(drafted.id, chiller.id)
    lifecycle = ContractLifecycle(store)
    lifecycle.activate(drafted.id)
    from fieldmark.domain.billing import BillingService

    BillingService(store).invoice_contract_period(
        drafted.id, number="INV-93", first="2026-02-01", last="2026-02-28"
    )
    with pytest.raises(ConflictError) as refused:
        lifecycle.expire(drafted.id)
    assert "not reached its end date" in str(refused.value)
    # Half past midnight on 3 March in Cairo is still 2 March in UTC.
    clock.advance(timedelta(hours=12, minutes=30))
    assert lifecycle.expire(drafted.id).status == "expired"


def test_a_renewal_start_that_is_not_a_day_is_refused(store, account) -> None:
    """A day typed by hand on a renewal is checked, not parsed as a crash."""
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.errors import ValidationError

    contracts = ContractRepository(store)
    made = contracts.create(
        customer_id=account.id,
        code="CT-RN",
        name="Cover",
        coverage="comprehensive",
        billing_cadence="monthly",
        price_cents=10_000,
        labour_rate_cents=5_000,
        starts_on="2026-01-01",
        ends_on="2026-06-30",
    )
    store.execute("UPDATE service_contracts SET status = 'active' WHERE id = ?", (made.id,))
    with pytest.raises(ValidationError):
        contracts.renew(made.id, code="CT-RN-2", starts_on="1 July")
