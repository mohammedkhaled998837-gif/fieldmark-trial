"""Schema creation, upgrades and the refusals that protect a database."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from fieldmark.clock import FrozenClock
from fieldmark.db import connection as db_connection
from fieldmark.db.migrations import applied_versions, check_contiguity, current_version, upgrade
from fieldmark.db.schema import MIGRATIONS, SCHEMA_VERSION
from fieldmark.db.store import Store
from fieldmark.errors import EnvironmentFailure
from tests.conftest import ACTOR, START


def test_a_new_database_records_every_migration(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    store = Store.open(tmp_path / "new.db", clock, actor=ACTOR, create=True)
    try:
        assert current_version(store.connection) == SCHEMA_VERSION
        assert applied_versions(store.connection) == [migration.version for migration in MIGRATIONS]
        tables = {
            row.text("name")
            for row in store.query_all("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"audit_log", "customers", "sites", "assets", "schema_migrations"} <= tables
    finally:
        store.close()


def test_upgrading_twice_changes_nothing(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    store = Store.open(tmp_path / "twice.db", clock, actor=ACTOR, create=True)
    try:
        before = applied_versions(store.connection)
        assert upgrade(store.connection, clock) == SCHEMA_VERSION
        assert applied_versions(store.connection) == before
    finally:
        store.close()


def test_a_gap_in_the_recorded_versions_is_refused(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    store = Store.open(tmp_path / "gap.db", clock, actor=ACTOR, create=True)
    try:
        store.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (SCHEMA_VERSION + 2, "skipped_a_step", "2026-01-01T00:00:00Z"),
        )
        with pytest.raises(EnvironmentFailure) as raised:
            check_contiguity(store.connection)
        recorded = raised.value.context["recorded"]
        assert isinstance(recorded, list)
        assert recorded[-1] == SCHEMA_VERSION + 2
        assert len(recorded) == SCHEMA_VERSION + 1
    finally:
        store.close()


def test_a_newer_database_is_not_opened(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    store = Store.open(tmp_path / "future.db", clock, actor=ACTOR, create=True)
    try:
        store.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
            (SCHEMA_VERSION + 1, "from_the_future", "2026-01-01T00:00:00Z"),
        )
        with pytest.raises(EnvironmentFailure) as raised:
            upgrade(store.connection, clock)
        assert raised.value.code == "FM-3000"
        assert raised.value.context["database_version"] == SCHEMA_VERSION + 1
    finally:
        store.close()


def test_opening_an_uninitialised_file_asks_for_init(tmp_path: Path) -> None:
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    with pytest.raises(EnvironmentFailure) as raised:
        Store.open(empty, FrozenClock(START), actor=ACTOR)
    assert "fieldmark init" in raised.value.message


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps access in lists, not in mode bits")
def test_the_database_file_is_private_to_its_owner(tmp_path: Path) -> None:
    target = tmp_path / "private.db"
    connection = db_connection.connect(target, create=True)
    try:
        mode = target.stat().st_mode & 0o777
        assert mode == 0o600
    finally:
        connection.close()


def test_a_database_whose_bookkeeping_was_wiped_is_refused(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    store = Store.open(tmp_path / "wiped.db", clock, actor=ACTOR, create=True)
    try:
        store.execute("DELETE FROM schema_migrations")
        with pytest.raises(EnvironmentFailure) as raised:
            upgrade(store.connection, clock)
        assert "customers" in raised.value.context["tables"]
    finally:
        store.close()
