"""Commands that keep the installation itself healthy."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_json
from fieldmark.db.backup import write_backup
from fieldmark.db.restore import restore_backup, verify_backup


@click.command(name="backup")
@click.option(
    "--to",
    "destination",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="File to write the copy to. Refused when it is already there, unless --force.",
)
@click.pass_obj
def backup(context: CliContext, destination: Path) -> int:
    """Write a consistent copy of the database."""
    store = context.store()
    written = write_backup(store, destination, replace=context.force)
    size = written.stat().st_size
    if context.json_output:
        emit_json({"ok": True, "data": {"path": str(written), "bytes": size}})
    else:
        click.echo(f"wrote {written} ({size} bytes)")
    return 0


@click.command(name="verify-backup")
@click.option(
    "--from",
    "source",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Backup file to check.",
)
@click.pass_obj
def verify_backup_command(context: CliContext, source: Path) -> int:
    """Check that a backup is a sound database, and say what is in it."""
    report = verify_backup(source)
    if context.json_output:
        emit_json({"ok": True, "data": asdict(report)})
    else:
        click.echo(
            f"{report.path}: {report.integrity}, schema {report.schema_version},"
            f" {report.tables} tables, {report.bytes} bytes"
        )
    return 0 if report.sound else 1


@click.command(name="restore")
@click.option(
    "--from",
    "source",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Backup file to restore.",
)
@click.option(
    "--to",
    "destination",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Database file to create. Must not already exist.",
)
@click.pass_obj
def restore_command(context: CliContext, source: Path, destination: Path) -> int:
    """Put a verified backup back as a database."""
    report = restore_backup(source, destination)
    if context.json_output:
        emit_json({"ok": True, "data": {**asdict(report), "restored_to": str(destination)}})
    else:
        click.echo(f"restored {report.path} to {destination} at schema {report.schema_version}")
    return 0
