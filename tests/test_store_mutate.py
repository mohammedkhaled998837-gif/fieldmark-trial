"""The write template: one transaction, one audit entry, one metric."""

from __future__ import annotations

import pytest

from fieldmark.errors import EnvironmentFailure, ValidationError


def test_a_change_and_its_audit_entry_land_together(store) -> None:
    with store.mutate("thing.created", "thing", "th_1", {"code": "T-1"}):
        store.execute(
            "INSERT INTO customers (id, code, name, billing_email, payment_terms_days,"
            " tax_exempt, notes, created_at, updated_at)"
            " VALUES ('th_1', 'T-1', 'Thing Ltd', NULL, 30, 0, NULL, 'now', 'now')"
        )
    trail = store.audit_trail("thing", "th_1")
    assert [entry.action for entry in trail] == ["thing.created"]


def test_a_failed_change_leaves_neither_the_row_nor_the_entry(store) -> None:
    def failing_change() -> None:
        with store.mutate("thing.created", "thing", "th_2", {}):
            store.execute(
                "INSERT INTO customers (id, code, name, billing_email, payment_terms_days,"
                " tax_exempt, notes, created_at, updated_at)"
                " VALUES ('th_2', 'T-2', 'Thing Ltd', NULL, 30, 0, NULL, 'now', 'now')"
            )
            raise ValidationError("refused")

    with pytest.raises(ValidationError):
        failing_change()
    assert store.audit_trail("thing", "th_2") == []
    assert store.query_one("SELECT id FROM customers WHERE id = 'th_2'") is None


def test_a_change_without_a_named_operator_is_refused(store) -> None:
    quiet = store.__class__(store.connection, store.clock, "")
    try:

        def nameless_change() -> None:
            with quiet.mutate("thing.created", "thing", "th_3", {}):
                pass

        with pytest.raises(EnvironmentFailure):
            nameless_change()
    finally:
        quiet.close()
