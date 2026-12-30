"""Reading a database's state without changing it."""

from __future__ import annotations

from pathlib import Path

from fieldmark.clock import FrozenClock
from fieldmark.db.inspect import inspect_database
from fieldmark.db.schema import SCHEMA_VERSION
from fieldmark.db.store import Store
from tests.conftest import ACTOR, START


def test_a_missing_database_is_reported_as_such(tmp_path: Path) -> None:
    report = inspect_database(tmp_path / "absent.db")
    assert report.exists is False
    assert report.healthy is False
    assert "run 'fieldmark init'" in report.problems[0]


def test_a_fresh_database_is_healthy(tmp_path: Path) -> None:
    path = tmp_path / "fresh.db"
    store = Store.open(path, FrozenClock(START), actor=ACTOR, create=True)
    store.close()
    report = inspect_database(path)
    assert report.healthy is True
    assert report.integrity == "ok"
    assert report.schema_version == SCHEMA_VERSION
    assert report.writable is True
    assert report.audited_events == 0


def test_a_database_with_no_migration_history_is_degraded(tmp_path: Path) -> None:
    path = tmp_path / "wiped.db"
    store = Store.open(path, FrozenClock(START), actor=ACTOR, create=True)
    store.execute("DELETE FROM schema_migrations")
    store.close()
    report = inspect_database(path)
    assert report.healthy is False
    assert report.schema_version == 0
    assert any("version" in problem for problem in report.problems)


def test_inspection_does_not_change_the_file(tmp_path: Path) -> None:
    path = tmp_path / "stable.db"
    store = Store.open(path, FrozenClock(START), actor=ACTOR, create=True)
    store.close()
    before = path.read_bytes()
    inspect_database(path)
    assert path.read_bytes() == before
