"""Checking a backup, and putting it back when it is needed.

A backup nobody has opened is a hope, not a copy. Verifying reads the file as a
database: it runs the engine's own integrity check, reads the schema version it
carries and counts what is in it. Restoring copies a verified file into place
and refuses to overwrite a database that is already there, because the usual
mistake is running it twice.
"""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from fieldmark.db import migrations
from fieldmark.db.schema import SCHEMA_VERSION
from fieldmark.errors import EnvironmentFailure, NotFoundError, ValidationError

RESTORED_MODE = 0o600


@dataclass(frozen=True)
class BackupReport:
    """What a backup file turned out to be."""

    path: str
    bytes: int
    schema_version: int
    tables: int
    integrity: str

    @property
    def sound(self) -> bool:
        """Whether the engine found nothing wrong with the file."""
        return self.integrity == "ok"


def verify_backup(path: Path) -> BackupReport:
    """Open a backup read-only and report what it holds."""
    source = path.expanduser()
    if not source.exists():
        raise NotFoundError(f"no backup at {source}", entity="backup", path=str(source))
    if not source.is_file():
        raise ValidationError("a backup is a file", field="path", value=str(source))
    try:
        connection = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    except sqlite3.Error as error:
        raise EnvironmentFailure(f"{source} is not a database", path=str(source)) from error
    try:
        integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        version = migrations.current_version(connection)
        tables = len(migrations.existing_tables(connection))
    except sqlite3.Error as error:
        raise EnvironmentFailure(f"{source} is not a database", path=str(source)) from error
    finally:
        connection.close()
    return BackupReport(
        path=str(source),
        bytes=source.stat().st_size,
        schema_version=version,
        tables=tables,
        integrity=integrity,
    )


def restore_backup(backup_path: Path, destination: Path) -> BackupReport:
    """Verify a backup and copy it to a database path that does not exist yet."""
    source = backup_path.expanduser()
    target = destination.expanduser()
    report = verify_backup(source)
    if not report.sound:
        raise EnvironmentFailure(
            f"the backup did not pass the integrity check: {report.integrity}",
            path=report.path,
        )
    if target.exists():
        raise ValidationError(
            "the database already exists; move it aside first", field="to", value=str(target)
        )
    if report.schema_version > SCHEMA_VERSION:
        raise ValidationError(
            "the backup was written by a newer fieldmark than this one, so it holds"
            " records this version cannot read",
            field="from",
            value=f"schema {report.schema_version} over {SCHEMA_VERSION}",
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(RESTORED_MODE)
    return report
