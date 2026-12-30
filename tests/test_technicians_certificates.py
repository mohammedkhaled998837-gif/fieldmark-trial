"""Certificates: what a technician may work on, and until which day."""

from __future__ import annotations

import pytest


def _technician(store):
    from fieldmark.domain.technicians import TechnicianRepository

    return TechnicianRepository(store).create(code="T-07", name="Sam Rivera")


def test_a_certificate_is_recorded_and_reads_back(store) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    repository = TechnicianRepository(store)
    technician = _technician(store)
    recorded = repository.add_certification(
        technician.id,
        name="F-gas",
        issued_on="2026-01-01",
        expires_on="2028-01-01",
        issuer="City & Guilds",
    )
    assert recorded.name == "F-gas"
    assert [certificate.name for certificate in repository.certifications(technician.id)] == [
        "F-gas"
    ]
    assert repository.holds_valid(technician.id, "F-gas", on="2026-06-01") is True
    assert repository.holds_valid(technician.id, "F-gas", on="2028-01-01") is False


def test_a_certificate_cannot_expire_before_it_is_issued(store) -> None:
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.errors import ValidationError

    repository = TechnicianRepository(store)
    technician = _technician(store)
    with pytest.raises(ValidationError) as refused:
        repository.add_certification(
            technician.id, name="F-gas", issued_on="2026-05-01", expires_on="2026-05-01"
        )
    assert "expire after it is issued" in str(refused.value)


def test_a_renewal_cannot_run_out_before_the_one_on_file(store) -> None:
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.errors import ValidationError

    repository = TechnicianRepository(store)
    technician = _technician(store)
    repository.add_certification(
        technician.id, name="F-gas", issued_on="2026-01-01", expires_on="2029-01-01"
    )
    with pytest.raises(ValidationError) as refused:
        repository.add_certification(
            technician.id, name="F-gas", issued_on="2027-01-01", expires_on="2028-01-01"
        )
    assert "already runs longer" in str(refused.value)
