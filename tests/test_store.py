"""The store: transactions, savepoints and the audit entry it insists on."""

from __future__ import annotations

import pytest

from fieldmark.db.store import AuditEntry, Store
from fieldmark.errors import EnvironmentFailure


def _insert_customer(store: Store, code: str) -> str:
    customer_id = store.ids.new("cus")
    store.execute(
        "INSERT INTO customers (id, code, name, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (customer_id, code, code.title(), "2026-03-02T08:00:00Z", "2026-03-02T08:00:00Z"),
    )
    return customer_id


def _insert_and_fail(store: Store) -> None:
    """A nested block that writes a row and then gives up."""
    with store.transaction():
        _insert_customer(store, "DROPPED")
        raise RuntimeError("boom")


def test_a_failed_nested_block_rolls_back_only_itself(store: Store) -> None:
    with store.transaction():
        _insert_customer(store, "KEPT")
        with pytest.raises(RuntimeError, match="boom"):
            _insert_and_fail(store)
    assert store.count("SELECT count(*) FROM customers") == 1


def test_an_audit_entry_needs_the_transaction_it_describes(store: Store) -> None:
    with pytest.raises(RuntimeError, match="share the transaction"):
        store.audit("customer.created", "customer", "cus_1")


def _audit_without_operator(store: Store) -> None:
    """Try to record a change on a store that was opened with no operator."""
    store.audit("customer.created", "customer", "cus_1")


def test_an_audit_entry_needs_a_named_operator(db_path, clock) -> None:
    store = Store.open(db_path, clock, actor=None, create=True)
    try:
        with store.transaction(), pytest.raises(EnvironmentFailure) as raised:
            _audit_without_operator(store)
        assert raised.value.code == "FM-3000"
    finally:
        store.close()


def test_the_trail_reads_back_in_order(store: Store) -> None:
    with store.transaction():
        customer_id = _insert_customer(store, "ACME")
        store.audit("customer.created", "customer", customer_id, {"code": "ACME"})
        store.audit("customer.renamed", "customer", customer_id, {"to": "Acme Ltd"})
    trail = store.audit_trail("customer", customer_id)
    assert all(isinstance(entry, AuditEntry) for entry in trail)
    assert [entry.action for entry in trail] == ["customer.created", "customer.renamed"]
    assert trail[0].actor == "dispatcher@example.com"
    assert trail[1].detail == '{"to": "Acme Ltd"}'


def test_lookups_that_find_nothing_say_so(store: Store) -> None:
    assert store.query_one("SELECT * FROM customers WHERE code = ?", ("NOPE",)) is None
    assert store.query_all("SELECT * FROM customers") == []
    assert store.count("SELECT count(*) FROM customers") == 0


def test_the_store_can_check_itself(store: Store) -> None:
    assert store.integrity_check() == "ok"
    assert store.probe_write() is True


def test_the_store_closes_its_connection(db_path, clock) -> None:
    with Store.open(db_path, clock, actor="ops@example.com", create=True) as store:
        assert store.in_transaction is False
    with pytest.raises(Exception, match="closed"):
        store.connection.execute("SELECT 1")
