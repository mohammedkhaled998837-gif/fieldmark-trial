"""The rota: one place at a time, and never more minutes than the day holds."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from fieldmark.domain.rota import Rota
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError

UTC = timezone.utc


def _order(store, account, site, code: str):
    return WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 8, tzinfo=UTC),
    )


@pytest.fixture
def technician(store):
    return TechnicianRepository(store).create(code="T-01", name="Sam Rivera")


def test_a_visit_lands_in_the_day_and_on_the_job(store, account, site, technician) -> None:
    order = _order(store, account, site, "WO-1")
    rota = Rota(store)
    booking = rota.assign(
        order.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=90,
    )
    assert booking.minutes == 90
    day = datetime(2026, 3, 3, tzinfo=UTC).date()
    assert [item.work_order_id for item in rota.day(technician.id, day)] == [order.id]
    assert WorkOrderRepository(store).get(order.id).status == "scheduled"


def test_a_technician_cannot_be_in_two_places_at_once(store, account, site, technician) -> None:
    rota = Rota(store)
    first = _order(store, account, site, "WO-1")
    second = _order(store, account, site, "WO-2")
    rota.assign(
        first.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=60,
    )
    with pytest.raises(ConflictError) as refused:
        rota.assign(
            second.id,
            technician_id=technician.id,
            starts_at=datetime(2026, 3, 3, 9, 30, tzinfo=UTC),
            minutes=60,
        )
    assert "already booked" in str(refused.value)


def test_the_day_cannot_hold_more_minutes_than_the_technician_works(store, account, site) -> None:
    part_timer = TechnicianRepository(store).create(
        code="T-02", name="Alex Chen", daily_capacity_minutes=120
    )
    rota = Rota(store)
    first = _order(store, account, site, "WO-3")
    second = _order(store, account, site, "WO-4")
    rota.assign(
        first.id,
        technician_id=part_timer.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=90,
    )
    assert rota.free_minutes(part_timer.id, datetime(2026, 3, 3, tzinfo=UTC).date()) == 30
    with pytest.raises(ConflictError) as refused:
        rota.assign(
            second.id,
            technician_id=part_timer.id,
            starts_at=datetime(2026, 3, 3, 14, tzinfo=UTC),
            minutes=60,
        )
    assert "no room" in str(refused.value)


def test_a_closed_job_cannot_go_on_the_rota(store, account, site, technician) -> None:
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    order = _order(store, account, site, "WO-5")
    WorkOrderLifecycle(store).cancel(order.id, reason="customer called it off")
    with pytest.raises(ConflictError):
        Rota(store).assign(
            order.id,
            technician_id=technician.id,
            starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
            minutes=30,
        )


def test_a_visit_takes_some_minutes(store, account, site, technician) -> None:
    order = _order(store, account, site, "WO-6")
    with pytest.raises(ValidationError):
        Rota(store).assign(
            order.id,
            technician_id=technician.id,
            starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
            minutes=0,
        )


def test_an_unbooked_job_shows_in_the_queue(store, account, site, technician) -> None:
    rota = Rota(store)
    booked = _order(store, account, site, "WO-7")
    loose = _order(store, account, site, "WO-8")
    rota.assign(
        booked.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=30,
    )
    assert [order.code for order in rota.unassigned()] == [loose.code]


def test_the_week_lists_every_visit_in_order(store, account, site, technician) -> None:
    rota = Rota(store)
    monday = _order(store, account, site, "WO-9")
    wednesday = _order(store, account, site, "WO-10")
    rota.assign(
        wednesday.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 4, 9, tzinfo=UTC),
        minutes=30,
    )
    rota.assign(
        monday.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 2, 9, tzinfo=UTC),
        minutes=30,
    )
    week = rota.week(technician.id, starting=datetime(2026, 3, 2, tzinfo=UTC).date())
    assert [item.work_order_id for item in week] == [monday.id, wednesday.id]


def test_finding_room_lists_only_technicians_with_enough_left(
    store, account, site, technician
) -> None:
    rota = Rota(store)
    order = _order(store, account, site, "WO-40")
    rota.assign(
        order.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 5, 9, tzinfo=UTC),
        minutes=120,
    )
    free = rota.available(datetime(2026, 3, 5, tzinfo=UTC).date(), minutes=60)
    assert [(item[0].code, item[1]) for item in free] == [("T-01", 360)]
    assert rota.available(datetime(2026, 3, 5, tzinfo=UTC).date(), minutes=400) == []


def test_finding_room_ignores_an_inactive_technician(store, account, site) -> None:
    gone = TechnicianRepository(store).create(code="T-03", name="Gone Away")
    TechnicianRepository(store).change_status(gone.id, "inactive")
    assert Rota(store).available(datetime(2026, 3, 5, tzinfo=UTC).date(), minutes=30) == []


def test_finding_room_needs_a_visit_length(store) -> None:
    with pytest.raises(ValidationError):
        Rota(store).available(datetime(2026, 3, 5, tzinfo=UTC).date(), minutes=0)


def test_available_can_be_narrowed_to_a_skill(store) -> None:
    from datetime import date

    day = date(2026, 3, 2)
    from fieldmark.domain.rota import Rota
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    able = technicians.create(code="T-28", name="Nadia Kamel")
    technicians.set_skill(able.id, skill="refrigeration", level=3)
    technicians.create(code="T-29", name="Omar Zaki")

    rota = Rota(store)
    everyone = rota.available(day, minutes=60)
    assert len(everyone) == 2
    narrowed = rota.available(day, minutes=60, skill="refrigeration")
    assert [technician.code for technician, _ in narrowed] == ["T-28"]
    assert rota.available(day, minutes=60, skill="refrigeration", level=4) == []
    assert rota.holders("refrigeration") == {able.id}
    assert rota.holders("nothing") == set()


def test_a_job_the_lifecycle_will_not_schedule_leaves_no_booking(
    store, account, site, technician
) -> None:
    """A refused assignment must not eat the technician's day."""
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    order = _order(store, account, site, "WO-9")
    WorkOrderLifecycle(store).start(order.id)
    rota = Rota(store)
    with pytest.raises(ConflictError):
        rota.assign(
            order.id,
            technician_id=technician.id,
            starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
            minutes=90,
        )
    day = datetime(2026, 3, 3, tzinfo=UTC).date()
    assert rota.day(technician.id, day) == []
    assert rota.booked_minutes(technician.id, day) == 0


def test_a_visit_has_to_fall_inside_the_sites_attended_hours(
    store, account, site, technician
) -> None:
    """The promise clock only counts the hours the site is attended."""
    order = _order(store, account, site, "WO-EVE")
    rota = Rota(store)
    with pytest.raises(ConflictError):
        rota.assign(
            order.id,
            technician_id=technician.id,
            starts_at=datetime(2026, 3, 3, 21, tzinfo=UTC),
            minutes=60,
        )
    booked = rota.assign(
        order.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=60,
    )
    assert booked.minutes == 60


def test_a_visit_cannot_be_promised_under_a_cancelled_contract(
    store, account, site, contract, technician
) -> None:
    """A cancelled contract is cover the customer no longer holds."""
    from fieldmark.domain.contract_lifecycle import ContractLifecycle

    order = WorkOrderRepository(store).create(
        code="WO-CAN",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 8, tzinfo=UTC),
    )
    ContractLifecycle(store).cancel(contract.id, "customer left")
    with pytest.raises(ConflictError):
        Rota(store).assign(
            order.id,
            technician_id=technician.id,
            starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
            minutes=60,
        )


def test_cancelling_a_job_gives_its_slot_back(store, account, site, technician) -> None:
    """A visit to work nobody will attend does not hold the technician's day."""
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    rota = Rota(store)
    day = datetime(2026, 3, 3, tzinfo=UTC).date()
    dropped = _order(store, account, site, "WO-70")
    rota.assign(
        dropped.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=480,
    )
    assert rota.booked_minutes(technician.id, day) == 480

    WorkOrderLifecycle(store).cancel(dropped.id, "the customer called it off")

    assert rota.day(technician.id, day) == []
    assert rota.booked_minutes(technician.id, day) == 0
    replacement = _order(store, account, site, "WO-71")
    rota.assign(
        replacement.id,
        technician_id=technician.id,
        starts_at=datetime(2026, 3, 3, 9, tzinfo=UTC),
        minutes=480,
    )
    assert rota.free_minutes(technician.id, day) == 0


def test_a_visit_after_midnight_where_the_work_is_lands_on_that_day(
    store, account, site, technician
) -> None:
    """Half past midnight in Cairo is the evening before in UTC, and still the 3rd."""
    from datetime import date

    from fieldmark.clock import format_instant

    order = _order(store, account, site, "WO-LATE")
    store.zone = "Africa/Cairo"
    store.execute(
        "INSERT INTO rota_assignments"
        " (id, technician_id, work_order_id, starts_at, ends_at, minutes, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "ra-late",
            technician.id,
            order.id,
            format_instant(datetime(2026, 3, 2, 23, 30, tzinfo=UTC)),
            format_instant(datetime(2026, 3, 3, 0, 30, tzinfo=UTC)),
            60,
            format_instant(datetime(2026, 3, 2, 9, tzinfo=UTC)),
        ),
    )
    rota = Rota(store)
    assert [item.work_order_id for item in rota.day(technician.id, date(2026, 3, 3))] == [order.id]
    assert rota.day(technician.id, date(2026, 3, 2)) == []
    assert rota.booked_minutes(technician.id, date(2026, 3, 3)) == 60


def test_the_week_runs_between_local_midnights(store, account, site, technician) -> None:
    """A visit at half past midnight on the Monday belongs to that week."""
    from datetime import date

    from fieldmark.clock import format_instant

    order = _order(store, account, site, "WO-WEEK")
    store.zone = "Africa/Cairo"
    store.execute(
        "INSERT INTO rota_assignments"
        " (id, technician_id, work_order_id, starts_at, ends_at, minutes, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "ra-week",
            technician.id,
            order.id,
            format_instant(datetime(2026, 3, 1, 22, 30, tzinfo=UTC)),
            format_instant(datetime(2026, 3, 1, 23, 30, tzinfo=UTC)),
            60,
            format_instant(datetime(2026, 3, 1, 9, tzinfo=UTC)),
        ),
    )
    rota = Rota(store)
    monday = date(2026, 3, 2)
    assert [item.work_order_id for item in rota.week(technician.id, starting=monday)] == [order.id]
    assert rota.week(technician.id, starting=date(2026, 3, 9)) == []
