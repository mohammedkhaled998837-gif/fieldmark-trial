"""What the parts on each technician's jobs cost."""

from __future__ import annotations

from fieldmark.domain.reporting.technician_parts import technician_parts
from tests.support import _booked_job, _issued


def test_a_jobs_parts_go_against_the_technician_who_led_it(store, account, site, contract) -> None:
    _issued(store, account, site, contract, code="WO-501", technician_code="T-501", part=True)
    report = technician_parts(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == "T-501"
    assert only.jobs == 1
    assert only.minutes == 120
    assert only.parts_cost_cents == 1_500
    assert only.parts_per_job_cents == 1_500


def test_a_job_with_no_parts_still_counts_as_a_job(store, account, site, contract) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-502", name="Nour Hany")
    _booked_job(store, account, site, contract, technician, code="WO-502")
    report = technician_parts(store)
    assert report.rows[0].jobs == 1
    assert report.rows[0].parts_cost_cents == 0
    assert report.parts_cost_cents == 0
