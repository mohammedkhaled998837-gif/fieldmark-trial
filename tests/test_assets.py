"""Assets: identity, meter readings and the service-state machine."""

from __future__ import annotations

import pytest

from fieldmark.db.store import Store
from fieldmark.domain.assets import AssetRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.sites import Site, SiteRepository
from fieldmark.errors import ConflictError, ValidationError


@pytest.fixture
def site(store: Store) -> Site:
    account = CustomerRepository(store).create(code="ACME", name="Acme")
    return SiteRepository(store).create(
        customer_id=account.id, code="HQ", name="Head office", timezone="UTC"
    )


@pytest.fixture
def repository(store: Store) -> AssetRepository:
    return AssetRepository(store)


def test_registering_equipment_starts_in_service(repository: AssetRepository, site: Site) -> None:
    asset = repository.create(
        site_id=site.id,
        code="ch-01",
        name="Rooftop chiller",
        category="Chiller",
        manufacturer="Kelvion",
        model="RX-40",
        serial_number="SN-0001",
        installed_on="2024-05-01",
        warranty_until="2027-05-01",
    )
    assert asset.code == "CH-01"
    assert asset.category == "chiller"
    assert asset.status == "in_service"
    assert asset.meter_reading == 0


def test_warranty_cannot_end_before_installation(repository: AssetRepository, site: Site) -> None:
    with pytest.raises(ValidationError):
        repository.create(
            site_id=site.id,
            code="CH-01",
            name="Chiller",
            category="chiller",
            installed_on="2024-05-01",
            warranty_until="2023-05-01",
        )


def test_the_same_serial_cannot_be_registered_twice(
    repository: AssetRepository, site: Site, store: Store
) -> None:
    repository.create(
        site_id=site.id,
        code="CH-01",
        name="Chiller one",
        category="chiller",
        manufacturer="Kelvion",
        model="RX-40",
        serial_number="SN-0001",
    )
    other = SiteRepository(store).create(
        customer_id=site.customer_id, code="DEPOT", name="Depot", timezone="UTC"
    )
    with pytest.raises(ConflictError) as raised:
        repository.create(
            site_id=other.id,
            code="CH-02",
            name="Chiller two",
            category="chiller",
            manufacturer="Kelvion",
            model="RX-40",
            serial_number="SN-0001",
        )
    assert raised.value.context["field"] == "serial_number"


def test_a_meter_only_moves_forward(repository: AssetRepository, site: Site) -> None:
    asset = repository.create(site_id=site.id, code="CH-01", name="Chiller", category="chiller")
    assert repository.record_meter_reading(asset.id, 500).meter_reading == 500
    with pytest.raises(ValidationError):
        repository.record_meter_reading(asset.id, 499)


def test_the_same_meter_reading_writes_nothing(
    repository: AssetRepository, site: Site, store: Store
) -> None:
    asset = repository.create(site_id=site.id, code="CH-01", name="Chiller", category="chiller")
    repository.record_meter_reading(asset.id, 500)
    before = len(store.audit_trail("asset", asset.id))
    repository.record_meter_reading(asset.id, 500)
    assert len(store.audit_trail("asset", asset.id)) == before


def test_retirement_is_final(repository: AssetRepository, site: Site) -> None:
    asset = repository.create(site_id=site.id, code="CH-01", name="Chiller", category="chiller")
    repository.change_status(asset.id, "out_of_service")
    repository.change_status(asset.id, "retired")
    with pytest.raises(ConflictError):
        repository.change_status(asset.id, "in_service")


@pytest.mark.parametrize("status", ["broken", "IN_SERVICE ", "lost"])
def test_unknown_states_are_refused(repository: AssetRepository, site: Site, status: str) -> None:
    asset = repository.create(site_id=site.id, code="CH-01", name="Chiller", category="chiller")
    if status.strip().lower() == "in_service":
        assert repository.change_status(asset.id, status).status == "in_service"
        return
    with pytest.raises(ValidationError):
        repository.change_status(asset.id, status)


def test_listing_a_site_returns_its_equipment(repository: AssetRepository, site: Site) -> None:
    repository.create(site_id=site.id, code="B", name="B", category="pump")
    repository.create(site_id=site.id, code="A", name="A", category="pump")
    assert [asset.code for asset in repository.list_for_site(site.id)] == ["A", "B"]


def test_a_job_cannot_be_opened_against_a_retired_asset(store, site) -> None:
    """Retirement is final, so work booked against the equipment is work on nothing."""
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.workorders import WorkOrderRepository
    from fieldmark.errors import ConflictError

    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-9", name="Chiller", category="chiller"
    )
    AssetRepository(store).change_status(asset.id, "retired")
    with pytest.raises(ConflictError) as refused:
        WorkOrderRepository(store).create(
            code="WO-9",
            customer_id=site.customer_id,
            site_id=site.id,
            asset_id=asset.id,
            kind="corrective",
            priority="high",
            summary="Chiller tripped",
        )
    assert "retired asset cannot take new work" in str(refused.value)


def test_a_job_still_opens_against_equipment_out_of_service(store, site) -> None:
    """Out of service is why a job is opened; only retirement refuses."""
    from fieldmark.domain.assets import AssetRepository
    from fieldmark.domain.workorders import WorkOrderRepository

    asset = AssetRepository(store).create(
        site_id=site.id, code="CH-10", name="Chiller", category="chiller"
    )
    AssetRepository(store).change_status(asset.id, "out_of_service")
    order = WorkOrderRepository(store).create(
        code="WO-10",
        customer_id=site.customer_id,
        site_id=site.id,
        asset_id=asset.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    assert order.asset_id == asset.id
