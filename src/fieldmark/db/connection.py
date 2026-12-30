"""Opening the SQLite database with the pragmas this program depends on."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fieldmark.errors import EnvironmentFailure

_FILE_MODE = 0o600


def database_exists(path: Path) -> bool:
    return path.exists() and path.is_file()


def ensure_directory(path: Path) -> None:
    """Create the directory a file is about to be written into."""
    parent = path.parent
    if parent and not parent.exists():
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise EnvironmentFailure(
                f"cannot create the directory {parent}", path=str(parent)
            ) from error


def connect(path: Path, *, create: bool) -> sqlite3.Connection:
    """Open ``path``, creating the file (mode 0600) only when asked to."""
    target = path.expanduser()
    if not create and not database_exists(target):
        raise EnvironmentFailure(
            f"no database at {target}: run 'fieldmark init' first", path=str(target)
        )
    if create:
        ensure_directory(target)
    try:
        connection = sqlite3.connect(str(target), isolation_level=None)
    except sqlite3.Error as error:
        raise EnvironmentFailure(
            f"cannot open the database at {target}", path=str(target)
        ) from error
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    if create:
        _tighten_permissions(target)
    return connection


def _tighten_permissions(path: Path) -> None:
    """A database holding customer records is readable by its owner only."""
    try:
        path.chmod(_FILE_MODE)
    except OSError as error:
        raise EnvironmentFailure(
            f"cannot restrict permissions on {path}", path=str(path)
        ) from error


def integrity_report(connection: sqlite3.Connection) -> str:
    """Run SQLite's own consistency check and return its verdict."""
    row = connection.execute("PRAGMA integrity_check").fetchone()
    return str(row[0]) if row else "unknown"
