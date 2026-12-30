"""Copying a live database without stopping the command that is using it."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fieldmark.db import connection as db_connection
from fieldmark.db.store import Store
from fieldmark.errors import ConflictError, EnvironmentFailure, ValidationError

BACKUP_MODE = 0o600


def write_backup(store: Store, destination: Path, *, replace: bool = False) -> Path:
    """Write a consistent copy of the database to ``destination``.

    The engine's backup call takes a read lock for the duration and copies page
    by page, so a backup taken while a command is running is still a database
    rather than half of one. An existing file is not overwritten unless the
    operator says so: a backup that silently replaced last night's copy would be
    worse than no backup.
    """
    target = destination.expanduser()
    if target.is_dir():
        raise ValidationError(
            "that is a directory; name the file to write inside it", field="to", value=str(target)
        )
    if target.exists() and not replace:
        raise ConflictError(
            f"{target} already exists; pass --force to replace it, or choose a new name",
            path=str(target),
        )
    db_connection.ensure_directory(target)
    connection = sqlite3.connect(str(target))
    try:
        store.connection.backup(connection)
    except sqlite3.Error as error:
        raise EnvironmentFailure(
            f"the backup did not complete: {target}", path=str(target)
        ) from error
    finally:
        connection.close()
    try:
        target.chmod(BACKUP_MODE)
    except OSError as error:
        raise EnvironmentFailure(
            f"cannot restrict permissions on the backup: {target}", path=str(target)
        ) from error
    return target
