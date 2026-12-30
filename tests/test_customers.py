"""Customer accounts: creation rules, uniqueness and the audit trail."""

from __future__ import annotations

import pytest

from fieldmark.db.store import Store
from fieldmark.domain.customers import CustomerRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def repository(store: Store) -> CustomerRepository:
    return CustomerRepository(store)


def test_creating_an_account_returns_it_and_audits_the_change(
    repository: CustomerRepository, store: Store
) -> None:
    created = repository.create(
        code="acme-north", name="Acme North", billing_email="AP@Acme.example"
    )
    assert created.code == "ACME-NORTH"
    assert created.billing_email == "ap@acme.example"
    assert created.payment_terms_days == 30
    assert created.tax_exempt is False
    assert created.created_at == created.updated_at
    trail = store.audit_trail("customer", created.id)
    assert len(trail) == 1
    assert trail[0].actor == "dispatcher@example.com"
    assert trail[0].action == "customer.created"


def test_a_code_can_only_be_used_once(repository: CustomerRepository) -> None:
    repository.create(code="ACME", name="Acme")
    with pytest.raises(ConflictError) as raised:
        repository.create(code="acme", name="Another Acme")
    assert raised.value.code == "FM-1300"
    assert raised.value.context["value"] == "ACME"


@pytest.mark.parametrize("code", ["", "  ", "a b", "A/B", "X" * 25])
def test_codes_must_be_readable(repository: CustomerRepository, code: str) -> None:
    with pytest.raises(ValidationError):
        repository.create(code=code, name="Name")


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "@b.example"])
def test_a_billing_address_must_look_like_one(repository: CustomerRepository, email: str) -> None:
    with pytest.raises(ValidationError):
        repository.create(code="ACME", name="Acme", billing_email=email)


@pytest.mark.parametrize("days", [-1, 181])
def test_payment_terms_stay_inside_the_documented_range(
    repository: CustomerRepository, days: int
) -> None:
    with pytest.raises(ValidationError):
        repository.create(code="ACME", name="Acme", payment_terms_days=days)


def test_terms_changes_are_recorded(repository: CustomerRepository, store: Store) -> None:
    created = repository.create(code="ACME", name="Acme")
    updated = repository.set_payment_terms(created.id, 45)
    assert updated.payment_terms_days == 45
    trail = store.audit_trail("customer", created.id)
    assert [entry.action for entry in trail] == [
        "customer.created",
        "customer.terms_changed",
    ]


def test_setting_the_same_terms_writes_nothing(
    repository: CustomerRepository, store: Store
) -> None:
    created = repository.create(code="ACME", name="Acme", payment_terms_days=15)
    repository.set_payment_terms(created.id, 15)
    assert len(store.audit_trail("customer", created.id)) == 1


def test_renaming_keeps_the_old_name_in_the_trail(
    repository: CustomerRepository, store: Store
) -> None:
    created = repository.create(code="ACME", name="Acme Limited")
    repository.rename(created.id, "Acme Trading")
    trail = store.audit_trail("customer", created.id)
    assert trail[-1].action == "customer.renamed"
    assert "Acme Limited" in trail[-1].detail


def test_unknown_accounts_are_reported_by_id(repository: CustomerRepository) -> None:
    with pytest.raises(NotFoundError) as raised:
        repository.get("cus_00000000000000000000000000")
    assert raised.value.code == "FM-1200"


def test_listing_is_ordered_by_code(repository: CustomerRepository) -> None:
    repository.create(code="ZETA", name="Zeta")
    repository.create(code="ALPHA", name="Alpha")
    assert [customer.code for customer in repository.list_all()] == ["ALPHA", "ZETA"]
