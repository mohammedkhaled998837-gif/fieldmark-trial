"""What a technician's hours cost the trade against what they billed."""

from __future__ import annotations

from datetime import timedelta, timezone

from fieldmark.domain.reporting.technician_cost import technician_costs
from tests.support import _booked_job

UTC = timezone.utc


def test_hours_are_costed_at_the_technicians_own_rate(store, account, site, contract) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    technician = technicians.create(code="T-111", name="Salma Adel")
    technicians.set_cost_rate(technician.id, cost_rate_cents=3_000)
    _booked_job(store, account, site, contract, technician, code="WO-111")

    report = technician_costs(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == "T-111"
    assert only.minutes == 120
    # Two hours at £30 an hour, against two hours billed at £85.
    assert only.cost_cents == 6_000
    assert only.billed_cents == 17_000
    assert only.margin_cents == 11_000


def test_a_technician_with_no_booked_time_is_left_out(store, account, site, contract) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-112", name="Hisham Nour")
    report = technician_costs(store)
    assert report.rows == []
    assert technician.code == "T-112"


def test_the_window_leaves_out_hours_booked_before_it(store, account, site, contract) -> None:
    from fieldmark.domain.reporting.window import Window
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-113", name="Abeer Sami")
    _booked_job(store, account, site, contract, technician, code="WO-113")
    span = Window(start=store.clock.now().date(), end=store.clock.now().date())
    assert technician_costs(store, window=span).rows[0].minutes == 120
    empty = Window(
        start=store.clock.now().date() + timedelta(days=30),
        end=store.clock.now().date() + timedelta(days=60),
    )
    assert technician_costs(store, window=empty).rows == []
