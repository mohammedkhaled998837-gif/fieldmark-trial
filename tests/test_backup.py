"""Backups are complete, private and never overwrite."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from fieldmark.db.backup import write_backup
from fieldmark.db.inspect import inspect_database
from fieldmark.db.store import Store
from fieldmark.domain.customers import CustomerRepository
from fieldmark.errors import ConflictError


def test_a_backup_is_a_working_database(store: Store, tmp_path: Path) -> None:
    CustomerRepository(store).create(code="ACME", name="Acme Ltd")
    target = write_backup(store, tmp_path / "copies" / "first.db")
    assert target.exists()
    assert inspect_database(target).healthy is True
    copy = Store.open(target, store.clock, actor="ops@example.com")
    try:
        assert CustomerRepository(copy).find_by_code("ACME") is not None
    finally:
        copy.close()


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps access in lists, not in mode bits")
def test_a_backup_is_readable_by_its_owner_only(store: Store, tmp_path: Path) -> None:
    target = write_backup(store, tmp_path / "private.db")
    assert target.stat().st_mode & 0o777 == 0o600


def test_an_existing_backup_is_never_replaced(store: Store, tmp_path: Path) -> None:
    target = tmp_path / "twice.db"
    write_backup(store, target)
    with pytest.raises(ConflictError) as raised:
        write_backup(store, target)
    assert raised.value.code == "FM-1300"


def test_a_backup_replaces_last_nights_copy_when_the_operator_says_force(
    store: Store, tmp_path: Path
) -> None:
    """The nightly copy is written under one name, and the operator means to replace it."""
    target = tmp_path / "nightly.db"
    write_backup(store, target)
    before = target.stat().st_size
    again = write_backup(store, target, replace=True)
    assert again == target
    assert target.stat().st_size == before


def test_a_backup_can_be_verified_and_restored(store, tmp_path, db_path) -> None:
    from fieldmark.db.backup import write_backup
    from fieldmark.db.restore import restore_backup, verify_backup

    copy = write_backup(store, tmp_path / "nightly.db")
    report = verify_backup(copy)
    assert report.sound is True
    assert report.integrity == "ok"
    assert report.schema_version > 0
    assert report.tables > 0

    target = tmp_path / "restored.db"
    restored = restore_backup(copy, target)
    assert target.exists()
    assert restored.schema_version == report.schema_version


def test_a_missing_backup_is_named(store, tmp_path) -> None:
    import pytest

    from fieldmark.db.restore import verify_backup
    from fieldmark.errors import NotFoundError

    with pytest.raises(NotFoundError):
        verify_backup(tmp_path / "nothing.db")


def test_restoring_never_overwrites_a_database(store, tmp_path) -> None:
    import pytest

    from fieldmark.db.backup import write_backup
    from fieldmark.db.restore import restore_backup
    from fieldmark.errors import ValidationError

    copy = write_backup(store, tmp_path / "nightly.db")
    taken = tmp_path / "live.db"
    taken.write_text("in use", encoding="utf-8")
    with pytest.raises(ValidationError):
        restore_backup(copy, taken)


def test_a_file_that_is_not_a_database_is_refused(tmp_path) -> None:
    import pytest

    from fieldmark.db.restore import verify_backup
    from fieldmark.errors import EnvironmentFailure

    fake = tmp_path / "notes.txt"
    fake.write_text("not a database", encoding="utf-8")
    with pytest.raises(EnvironmentFailure):
        verify_backup(fake)


def test_a_backup_from_a_newer_version_is_not_restored(tmp_path: Path) -> None:
    """A file written by a later fieldmark holds records this one cannot read."""
    import sqlite3

    from fieldmark.db.restore import restore_backup
    from fieldmark.db.schema import SCHEMA_VERSION
    from fieldmark.errors import ValidationError

    ahead = tmp_path / "from-the-future.db"
    connection = sqlite3.connect(str(ahead))
    try:
        connection.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY,"
            " name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO schema_migrations (version, name, applied_at)"
            " VALUES (?, 'later', '2026-03-02T08:00:00Z')",
            (SCHEMA_VERSION + 1,),
        )
        connection.commit()
    finally:
        connection.close()
    with pytest.raises(ValidationError):
        restore_backup(ahead, tmp_path / "restored.db")
    assert not (tmp_path / "restored.db").exists()
