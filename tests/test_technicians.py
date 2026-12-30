"""Technicians: identity, skills, and certificates that expire."""

from __future__ import annotations

import pytest

from fieldmark.db.store import Store
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def repository(store: Store) -> TechnicianRepository:
    return TechnicianRepository(store)


def test_a_new_technician_is_active_with_a_full_day(
    repository: TechnicianRepository,
) -> None:
    created = repository.create(code="t-01", name="Sam Rivera", home_region="North")
    assert created.code == "T-01"
    assert created.status == "active"
    assert created.daily_capacity_minutes == 480
    assert created.home_region == "North"


def test_codes_are_unique(repository: TechnicianRepository) -> None:
    repository.create(code="T-01", name="Sam Rivera")
    with pytest.raises(ConflictError):
        repository.create(code="t-01", name="Someone Else")


@pytest.mark.parametrize("capacity", [0, 1441])
def test_capacity_stays_within_a_day(repository: TechnicianRepository, capacity: int) -> None:
    with pytest.raises(ValidationError):
        repository.create(code="T-02", name="Alex", daily_capacity_minutes=capacity)


def test_skills_are_recorded_once_and_updated_in_place(
    repository: TechnicianRepository,
) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    repository.set_skill(technician.id, skill="Refrigeration", level=3)
    repository.set_skill(technician.id, skill="refrigeration", level=4)
    assert [(skill.skill, skill.level) for skill in repository.skills(technician.id)] == [
        ("refrigeration", 4)
    ]


@pytest.mark.parametrize("level", [0, 6])
def test_skill_levels_are_bounded(repository: TechnicianRepository, level: int) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    with pytest.raises(ValidationError):
        repository.set_skill(technician.id, skill="electrical", level=level)


def test_a_certificate_must_expire_after_it_is_issued(
    repository: TechnicianRepository,
) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    with pytest.raises(ValidationError) as raised:
        repository.add_certification(
            technician.id, name="F-gas", issued_on="2026-05-01", expires_on="2026-04-01"
        )
    assert raised.value.context["field"] == "expires_on"


def test_the_same_certificate_cannot_be_recorded_twice(
    repository: TechnicianRepository,
) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    repository.add_certification(
        technician.id, name="F-gas", issued_on="2025-05-01", expires_on="2028-05-01"
    )
    with pytest.raises(ConflictError):
        repository.add_certification(
            technician.id, name="F-gas", issued_on="2025-05-01", expires_on="2029-05-01"
        )


def test_a_certificate_is_only_valid_inside_its_dates(
    repository: TechnicianRepository,
) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    repository.add_certification(
        technician.id, name="F-gas", issued_on="2025-05-01", expires_on="2027-05-01"
    )
    assert repository.holds_valid(technician.id, "F-gas", on="2026-03-02") is True
    assert repository.holds_valid(technician.id, "F-gas", on="2027-05-01") is False
    assert repository.holds_valid(technician.id, "F-gas", on="2025-04-30") is False
    assert repository.holds_valid(technician.id, "Lifting", on="2026-03-02") is False


def test_certificates_are_listed_by_expiry(repository: TechnicianRepository) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    repository.add_certification(
        technician.id, name="Lifting", issued_on="2024-01-01", expires_on="2028-01-01"
    )
    repository.add_certification(
        technician.id, name="F-gas", issued_on="2024-01-01", expires_on="2026-01-01"
    )
    assert [item.name for item in repository.certifications(technician.id)] == ["F-gas", "Lifting"]


def test_a_technician_can_be_taken_off_the_rota(repository: TechnicianRepository) -> None:
    technician = repository.create(code="T-01", name="Sam Rivera")
    assert repository.change_status(technician.id, "inactive").status == "inactive"
    assert repository.list_active() == []
    assert repository.change_status(technician.id, "active").status == "active"
    assert [item.code for item in repository.list_active()] == ["T-01"]


def test_unknown_technicians_are_reported(repository: TechnicianRepository) -> None:
    with pytest.raises(NotFoundError):
        repository.get("tec_00000000000000000000000000")


def test_a_skill_can_be_taken_off_a_technician(store) -> None:
    import pytest

    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.errors import NotFoundError

    repository = TechnicianRepository(store)
    technician = repository.create(code="T-31", name="Dina Fahmy")
    repository.set_skill(technician.id, skill="Refrigeration", level=4)
    assert [item.skill for item in repository.skills(technician.id)] == ["refrigeration"]
    dropped = repository.remove_skill(technician.id, skill="refrigeration")
    assert dropped.level == 4
    assert repository.skills(technician.id) == []
    with pytest.raises(NotFoundError):
        repository.remove_skill(technician.id, skill="refrigeration")


def test_an_active_technicians_hour_cannot_cost_nothing(repository, store) -> None:
    """A rate of zero is for somebody who has left, not somebody on the rota."""
    technician = repository.create(code="T-201", name="Nabil Farid")
    with pytest.raises(ValidationError):
        repository.set_cost_rate(technician.id, cost_rate_cents=0)
    repository.change_status(technician.id, "inactive")
    left = repository.set_cost_rate(technician.id, cost_rate_cents=0)
    assert left.cost_rate_cents == 0


def test_capacity_cannot_be_cut_below_what_the_rota_already_promises(
    repository, store, account, site
) -> None:
    """A day already promised more hours than the new room would hold."""
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = repository.create(code="T-311", name="Fady Rizk")
    order = WorkOrderRepository(store).create(
        code="WO-311",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    store.execute(
        "INSERT INTO rota_assignments (id, technician_id, work_order_id, starts_at, ends_at,"
        " minutes, created_at) VALUES ('rot_test', ?, ?, '2026-03-02T09:00:00Z',"
        " '2026-03-02T17:00:00Z', 480, '2026-03-02T08:00:00Z')",
        (technician.id, order.id),
    )
    with pytest.raises(ConflictError):
        repository.set_daily_capacity(technician.id, minutes=240)
    assert repository.set_daily_capacity(technician.id, minutes=480).daily_capacity_minutes == 480


def test_a_van_still_holding_stock_keeps_its_technician_on_the_rota(
    repository: TechnicianRepository, store: Store
) -> None:
    """Off the rota stops the van being planned, and the parts on it stop moving."""
    from fieldmark.domain.inventory import InventoryRepository

    technician = repository.create(code="T-301", name="Hala Naguib")
    inventory = InventoryRepository(store)
    van = inventory.add_location(
        code="VAN-3", name="Van three", kind="van", technician_id=technician.id
    )
    shelf = inventory.add_location(code="WH-3", name="Store", kind="warehouse")
    part = inventory.add_part(
        sku="FLT-3",
        name="Filter",
        unit="each",
        category="filters",
        unit_cost_cents=900,
        sell_price_cents=1_800,
    )
    inventory.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    inventory.transfer(
        part_id=part.id, from_location_id=shelf.id, to_location_id=van.id, quantity=3
    )
    with pytest.raises(ConflictError):
        repository.change_status(technician.id, "inactive")
    assert repository.get(technician.id).status == "active"
    # Emptying the van lets the technician go.
    inventory.transfer(
        part_id=part.id, from_location_id=van.id, to_location_id=shelf.id, quantity=3
    )
    assert repository.change_status(technician.id, "inactive").status == "inactive"


def test_a_renewed_certificate_cannot_shorten_the_one_on_file(
    repository: TechnicianRepository,
) -> None:
    """A renewal that expires earlier would show the technician lapsed while cover runs."""
    technician = repository.create(code="T-401", name="Sami Adel")
    repository.add_certification(
        technician.id, name="F-gas", issued_on="2024-01-01", expires_on="2027-01-01"
    )
    with pytest.raises(ValidationError):
        repository.add_certification(
            technician.id, name="f-gas", issued_on="2026-01-01", expires_on="2026-06-01"
        )
    longer = repository.add_certification(
        technician.id, name="F-gas", issued_on="2026-01-01", expires_on="2028-01-01"
    )
    assert longer.expires_on == "2028-01-01"


def test_every_path_that_books_a_technician_refuses_a_leaver(
    repository: TechnicianRepository, store: Store
) -> None:
    """One rule, three entry points: a visit, hours and a rota slot all refuse alike."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.rota import Rota
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = repository.create(code="T-501", name="Hala Naguib")
    account = CustomerRepository(store).create(code="C-501", name="Acme")
    site = SiteRepository(store).create(
        customer_id=account.id, code="S-501", name="Site", timezone="UTC"
    )
    orders = WorkOrderRepository(store)
    job = orders.create(
        code="WO-501",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    repository.change_status(technician.id, "inactive")
    when = store.clock.now()

    for booking in (
        lambda: WorkOrderLifecycle(store).schedule(
            job.id, technician_id=technician.id, scheduled_for=when
        ),
        lambda: Rota(store).assign(job.id, technician_id=technician.id, starts_at=when, minutes=60),
        lambda: WorkOrderLabour(store).add(
            work_order_id=job.id,
            technician_id=technician.id,
            started_at=when,
            ended_at=when,
            rate_cents=8_500,
            billable=True,
        ),
    ):
        with pytest.raises(ConflictError) as refused:
            booking()
        assert "inactive technician cannot be booked" in str(refused.value)


def test_a_technician_with_visits_booked_stays_on_the_rota(
    repository: TechnicianRepository, store: Store
) -> None:
    """Off the rota hides the visit from the day's board, so nobody is sent."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.rota import Rota
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = repository.create(code="T-601", name="Sami Adel")
    account = CustomerRepository(store).create(code="C-601", name="Acme")
    site = SiteRepository(store).create(
        customer_id=account.id, code="S-601", name="Site", timezone="UTC"
    )
    job = WorkOrderRepository(store).create(
        code="WO-601",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    Rota(store).assign(job.id, technician_id=technician.id, starts_at=store.clock.now(), minutes=60)
    with pytest.raises(ConflictError) as refused:
        repository.change_status(technician.id, "inactive")
    assert "visits booked" in str(refused.value)
    assert repository.get(technician.id).status == "active"


def test_the_fullest_day_is_counted_where_the_work_happens(
    repository, store, account, site
) -> None:
    """Two visits on one Cairo day are one day's load, though UTC splits them."""
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = repository.create(code="T-312", name="Nour Adel")
    orders = WorkOrderRepository(store)
    for index, code in enumerate(("WO-312", "WO-313")):
        order = orders.create(
            code=code,
            customer_id=account.id,
            site_id=site.id,
            kind="corrective",
            priority="high",
            summary="Chiller tripped",
        )
        store.execute(
            "INSERT INTO rota_assignments (id, technician_id, work_order_id, starts_at,"
            " ends_at, minutes, created_at) VALUES (?, ?, ?, ?, ?, ?, '2026-03-02T08:00:00Z')",
            (
                f"rot_zone_{index}",
                technician.id,
                order.id,
                "2026-03-02T22:00:00Z" if index == 0 else "2026-03-02T23:30:00Z",
                "2026-03-03T00:00:00Z",
                120,
            ),
        )
    store.zone = "Africa/Cairo"
    with pytest.raises(ConflictError):
        repository.set_daily_capacity(technician.id, minutes=200)
    assert repository.set_daily_capacity(technician.id, minutes=240).daily_capacity_minutes == 240
