"""Applying migrations in order, atomically, and refusing to guess."""

from __future__ import annotations

import sqlite3

from fieldmark.clock import Clock, format_instant, local_day, parse_instant
from fieldmark.db.schema import MIGRATIONS, SCHEMA_VERSION
from fieldmark.errors import EnvironmentFailure

_VERSION_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
)
"""


def ensure_bookkeeping(connection: sqlite3.Connection) -> None:
    connection.execute(_VERSION_TABLE)


def current_version(connection: sqlite3.Connection) -> int:
    """The highest migration version recorded, or 0 for an empty database."""
    ensure_bookkeeping(connection)
    row = connection.execute("SELECT max(version) FROM schema_migrations").fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def applied_versions(connection: sqlite3.Connection) -> list[int]:
    ensure_bookkeeping(connection)
    rows = connection.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    return [int(row[0]) for row in rows]


def check_contiguity(connection: sqlite3.Connection) -> None:
    """A gap in the recorded versions means the database cannot be trusted."""
    recorded = applied_versions(connection)
    expected = list(range(1, len(recorded) + 1))
    if recorded != expected:
        raise EnvironmentFailure(
            "the recorded migrations are not contiguous",
            recorded=recorded,
            expected=expected,
        )


def existing_tables(connection: sqlite3.Connection) -> set[str]:
    """Every table the database holds, other than the bookkeeping one."""
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name != 'schema_migrations'"
    ).fetchall()
    return {str(row[0]) for row in rows}


def upgrade(connection: sqlite3.Connection, clock: Clock, *, zone: str = "UTC") -> int:
    """Apply every pending migration in order, one transaction each.

    Returns the version the database is on afterwards. A database recorded as
    newer than this build understands is refused rather than opened, because a
    newer schema may hold records this code would misinterpret.
    """
    ensure_bookkeeping(connection)
    check_contiguity(connection)
    version = current_version(connection)
    if version == 0:
        orphans = existing_tables(connection)
        if orphans:
            raise EnvironmentFailure(
                "the database holds tables but records no applied migration, so its shape"
                " cannot be trusted",
                tables=sorted(orphans),
            )
    if version > SCHEMA_VERSION:
        raise EnvironmentFailure(
            "the database was written by a newer build of fieldmark",
            database_version=version,
            supported_version=SCHEMA_VERSION,
        )
    if version < 24:
        connection.create_function(
            "migration_day", 1, lambda value: local_day(parse_instant(value), zone).isoformat()
        )
    for migration in MIGRATIONS:
        if migration.version <= version:
            continue
        connection.execute("BEGIN IMMEDIATE")
        try:
            for statement in migration.statements:
                connection.execute(statement)
            if migration.version == 20:
                # The original upgrade guessed the withdrawal date from the
                # last edit. Leave it for the audit recovery in migration 24.
                connection.execute("UPDATE invoices SET voided_at=NULL WHERE status='void'")
            connection.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (migration.version, migration.name, format_instant(clock.now())),
            )
        except sqlite3.Error as error:
            connection.execute("ROLLBACK")
            raise EnvironmentFailure(
                f"migration {migration.version} ({migration.name}) failed",
                version=migration.version,
            ) from error
        connection.execute("COMMIT")
        version = migration.version
    return version
