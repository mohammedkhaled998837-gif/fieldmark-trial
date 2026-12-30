"""Reading a stored row: conversion in one place, refusals in one place."""

from __future__ import annotations

import sqlite3

import pytest

from fieldmark.db.rows import SqliteRow


@pytest.fixture
def row() -> SqliteRow:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    cursor = connection.execute(
        "SELECT 'ACME' AS code, NULL AS note, 42 AS count, 1 AS active, 0 AS inactive"
    )
    stored = cursor.fetchone()
    connection.close()
    return SqliteRow(stored)


def test_values_come_back_converted(row: SqliteRow) -> None:
    assert row.text("code") == "ACME"
    assert row.optional_text("note") is None
    assert row.integer("count") == 42
    assert row.flag("active") is True
    assert row.flag("inactive") is False


def test_a_missing_required_value_is_a_programming_error(row: SqliteRow) -> None:
    with pytest.raises(ValueError, match="unexpectedly empty"):
        row.text("note")


def test_a_column_that_is_not_a_number_is_refused(row: SqliteRow) -> None:
    with pytest.raises(ValueError, match="does not hold a whole number"):
        row.integer("code")
