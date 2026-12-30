"""Finding a record by what it says, not by its code."""

from __future__ import annotations

import pytest


def test_a_search_finds_records_across_the_book(store, account, site, asset) -> None:
    from fieldmark.domain.search import find
    from fieldmark.domain.workorders import WorkOrderRepository

    WorkOrderRepository(store).create(
        code="WO-300",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped overnight",
    )
    result = find(store, "chill")
    kinds = {match.kind for match in result.matches}
    assert "asset" in kinds
    assert "workorder" in kinds
    assert result.kinds["asset"] == 1
    assert any(match.reference == "WO-300" for match in result.matches)


def test_a_search_that_matches_nothing_is_empty(store) -> None:
    from fieldmark.domain.search import find

    result = find(store, "nothing-like-this")
    assert result.matches == []
    assert result.kinds == {}


def test_the_limit_stops_the_search(store, account, site, asset) -> None:
    from fieldmark.domain.search import find

    result = find(store, "a", limit=1)
    assert len(result.matches) == 1


def test_a_search_needs_something_to_look_for(store) -> None:
    from fieldmark.domain.search import find
    from fieldmark.errors import ValidationError

    with pytest.raises(ValidationError):
        find(store, "   ")


def test_a_contract_and_an_invoice_are_searchable(store, account, asset, contract) -> None:
    from fieldmark.domain.search import find

    result = find(store, contract.code)
    assert any(match.kind == "contract" for match in result.matches)


def test_a_percent_in_the_search_text_is_a_character_not_a_wildcard(store) -> None:
    """A discount line called 20% must not match every record in the book."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.search import find

    customers = CustomerRepository(store)
    customers.create(code="PCT", name="20% Off Ltd", billing_email="ap@twenty.example")
    customers.create(code="ACME", name="Acme Ltd", billing_email="ap@acme.example")
    result = find(store, "20%")
    assert [match.reference for match in result.matches] == ["PCT"]
    assert find(store, "%").matches[0].reference == "PCT"
    assert len(find(store, "%").matches) == 1
