"""The one way a contract is found: the account first, then the contract."""

from __future__ import annotations

from fieldmark.cli.resolve import contract as resolve_contract
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.db.store import Store
from fieldmark.domain.contracts import Contract


def located(store: Store, customer_reference: str, reference: str) -> Contract:
    """Resolve the account, then the contract inside it."""
    account = resolve_customer(store, customer_reference)
    return resolve_contract(store, account.id, reference)
