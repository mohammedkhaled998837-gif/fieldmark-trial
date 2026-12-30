"""Reading the state of a database without changing it.

A health check has to be safe to run on a database it does not own, so nothing
here writes: the version, the integrity verdict and the audit count are all
read-only queries, and the write probe takes a lock and gives it straight back.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from fieldmark.db import connection as db_connection
from fieldmark.db.schema import SCHEMA_VERSION


@dataclass(frozen=True)
class DatabaseReport:
    """What an operator needs to know before trusting this database."""

    path: Path
    exists: bool
    integrity: str | None
    schema_version: int | None
    expected_version: int
    writable: bool | None
    audited_events: int | None
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def healthy(self) -> bool:
        return not self.problems


def _read_version(connection: sqlite3.Connection) -> int | None:
    try:
        row = connection.execute("SELECT max(version) FROM schema_migrations").fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None or row[0] is None:
        return 0
    return int(row[0])


def _read_audit_count(connection: sqlite3.Connection) -> int | None:
    try:
        row = connection.execute("SELECT count(*) FROM audit_log").fetchone()
    except sqlite3.OperationalError:
        return None
    return None if row is None else int(row[0])


def _probe_write(connection: sqlite3.Connection) -> bool:
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("ROLLBACK")
    except sqlite3.Error:
        return False
    return True


def inspect_database(path: Path) -> DatabaseReport:
    """Read the state of ``path`` and list everything wrong with it."""
    if not db_connection.database_exists(path):
        return DatabaseReport(
            path=path,
            exists=False,
            integrity=None,
            schema_version=None,
            expected_version=SCHEMA_VERSION,
            writable=None,
            audited_events=None,
            problems=(f"no database at {path}: run 'fieldmark init' first",),
        )
    connection = db_connection.connect(path, create=False)
    try:
        integrity = db_connection.integrity_report(connection)
        version = _read_version(connection)
        writable = _probe_write(connection)
        audited = _read_audit_count(connection)
    finally:
        connection.close()
    problems: list[str] = []
    if integrity != "ok":
        problems.append(f"integrity check said {integrity!r}")
    if version is None:
        problems.append("the database records no migration history")
    elif version != SCHEMA_VERSION:
        problems.append(f"schema is at version {version}, expected {SCHEMA_VERSION}")
    if not writable:
        problems.append("the database refused a write transaction")
    return DatabaseReport(
        path=path,
        exists=True,
        integrity=integrity,
        schema_version=version,
        expected_version=SCHEMA_VERSION,
        writable=writable,
        audited_events=audited,
        problems=tuple(problems),
    )
