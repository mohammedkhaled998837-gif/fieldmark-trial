"""Sites: they belong to an account, carry a zone and have open hours."""

from __future__ import annotations

import pytest

from fieldmark.db.store import Store
from fieldmark.domain.customers import Customer, CustomerRepository
from fieldmark.domain.sites import SiteRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def account(store: Store) -> Customer:
    return CustomerRepository(store).create(code="ACME", name="Acme")


@pytest.fixture
def repository(store: Store) -> SiteRepository:
    return SiteRepository(store)


def test_a_site_needs_an_existing_account(repository: SiteRepository) -> None:
    with pytest.raises(NotFoundError):
        repository.create(
            customer_id="cus_00000000000000000000000000",
            code="HQ",
            name="Head office",
            timezone="Europe/Berlin",
        )


def test_a_site_keeps_its_zone_and_hours(repository: SiteRepository, account: Customer) -> None:
    site = repository.create(
        customer_id=account.id,
        code="hq",
        name="Head office",
        timezone="Europe/Berlin",
        city="Berlin",
        country="de",
        service_window_start="07:30",
        service_window_end="16:00",
    )
    assert site.code == "HQ"
    assert site.timezone == "Europe/Berlin"
    assert site.country == "DE"
    assert (site.service_window_start, site.service_window_end) == ("07:30", "16:00")


def test_codes_are_unique_within_one_account(
    repository: SiteRepository, account: Customer, store: Store
) -> None:
    repository.create(customer_id=account.id, code="HQ", name="Head office", timezone="UTC")
    other = CustomerRepository(store).create(code="OTHER", name="Other")
    repository.create(customer_id=other.id, code="HQ", name="Their head office", timezone="UTC")
    with pytest.raises(ConflictError):
        repository.create(customer_id=account.id, code="hq", name="Duplicate", timezone="UTC")


@pytest.mark.parametrize("zone", ["", "Mars/Olympus", "Europe/Berl1n"])
def test_unknown_zones_are_refused(
    repository: SiteRepository, account: Customer, zone: str
) -> None:
    with pytest.raises(ValidationError):
        repository.create(customer_id=account.id, code="HQ", name="Head office", timezone=zone)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("18:00", "08:00"),
        ("8:00", None),
        ("24:00", None),
        ("08:60", None),
        ("0800", None),
    ],
)
def test_a_service_window_must_be_a_real_run_of_hours(
    repository: SiteRepository, account: Customer, start: str, end: str | None
) -> None:
    with pytest.raises(ValidationError):
        repository.create(
            customer_id=account.id,
            code="HQ",
            name="Head office",
            timezone="UTC",
            service_window_start=start,
            service_window_end=end or "17:00",
        )


def test_a_window_change_is_audited(
    repository: SiteRepository, account: Customer, store: Store
) -> None:
    site = repository.create(customer_id=account.id, code="HQ", name="Head office", timezone="UTC")
    updated = repository.set_service_window(site.id, start="06:00", end="14:00")
    assert (updated.service_window_start, updated.service_window_end) == ("06:00", "14:00")
    trail = store.audit_trail("site", site.id)
    assert trail[-1].action == "site.window_changed"


def test_listing_a_customer_returns_only_its_sites(
    repository: SiteRepository, account: Customer, store: Store
) -> None:
    repository.create(customer_id=account.id, code="A", name="A", timezone="UTC")
    repository.create(customer_id=account.id, code="B", name="B", timezone="UTC")
    other = CustomerRepository(store).create(code="OTHER", name="Other")
    repository.create(customer_id=other.id, code="C", name="C", timezone="UTC")
    assert [site.code for site in repository.list_for_customer(account.id)] == ["A", "B"]
    assert repository.count_for_customer(account.id) == 2


def test_both_paths_that_name_a_site_for_an_account_refuse_a_foreign_one(store) -> None:
    """A quote and a job each name a place; the check lives once and both inherit it."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.workorders import WorkOrderRepository
    from fieldmark.errors import ValidationError

    first = CustomerRepository(store).create(code="C-1", name="Acme")
    second = CustomerRepository(store).create(code="C-2", name="Other")
    site = SiteRepository(store).create(
        customer_id=first.id, code="HQ-1", name="Head office", timezone="UTC"
    )

    with pytest.raises(ValidationError) as quoted:
        Quotes(store).raise_quote(
            number="Q-1",
            customer_id=second.id,
            site_id=site.id,
            lines=[("labour", "two hours", 2, 8_500)],
        )
    assert "belongs to a different customer" in str(quoted.value)

    with pytest.raises(ValidationError) as ordered:
        WorkOrderRepository(store).create(
            code="WO-1",
            customer_id=second.id,
            site_id=site.id,
            kind="corrective",
            priority="high",
            summary="Chiller tripped",
        )
    assert "belongs to a different customer" in str(ordered.value)

    # The site's own account still gets both.
    assert SiteRepository(store).for_customer(first.id, site.id).id == site.id


def test_a_window_cannot_be_narrowed_past_a_visit_already_booked(store, account, site) -> None:
    """The rota asked the window when it booked; the window cannot move under it."""
    from datetime import datetime, timezone

    from fieldmark.domain.rota import Rota
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorders import WorkOrderRepository
    from fieldmark.errors import ConflictError

    order = WorkOrderRepository(store).create(
        code="WO-WIN-1",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 8, tzinfo=timezone.utc),
    )
    technician = TechnicianRepository(store).create(code="T-11", name="Sam Rivera")
    Rota(store).assign(
        order.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 17, tzinfo=timezone.utc),
        minutes=60,
    )
    with pytest.raises(ConflictError) as refused:
        SiteRepository(store).set_service_window(site.id, start="08:00", end="16:00")
    assert "already booked outside those hours" in str(refused.value)
    assert SiteRepository(store).get(site.id).service_window_end == "18:00"
