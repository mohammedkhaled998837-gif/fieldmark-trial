"""How much of the team's working time the book filled."""

from __future__ import annotations

from datetime import date

from fieldmark.domain.reporting.capacity import capacity_report, working_days_between
from tests.support import _booked_job


def test_the_room_is_the_working_days_at_the_technicians_capacity(
    store, account, site, contract
) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-301", name="Amira Shawky")
    _booked_job(store, account, site, contract, technician, code="WO-301")

    report = capacity_report(store, days=1)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == "T-301"
    assert only.days == 1
    assert only.room_minutes == technician.daily_capacity_minutes
    assert only.booked_minutes == 120
    assert only.used_bp == round(10_000 * 120 / technician.daily_capacity_minutes)


def test_only_the_working_days_add_room() -> None:
    # The trade works Monday to Saturday; Sunday is the day nobody is paid for.
    assert working_days_between(date(2026, 3, 8), date(2026, 3, 8)) == 0
    assert working_days_between(date(2026, 3, 2), date(2026, 3, 7)) == 6


def test_a_technician_who_left_is_left_out(store) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    technician = technicians.create(code="T-302", name="Kamal Aziz")
    technicians.change_status(technician.id, "inactive")
    assert capacity_report(store).rows == []
