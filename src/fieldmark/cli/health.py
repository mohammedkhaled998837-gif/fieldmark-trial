"""Commands about the installation itself: create, check, and expose metrics."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_json
from fieldmark.db import connection as db_connection
from fieldmark.db.inspect import DatabaseReport, inspect_database
from fieldmark.db.migrations import current_version
from fieldmark.telemetry import METRICS


@click.command(name="init")
@click.pass_obj
def init(context: CliContext) -> int:
    """Create the database, or bring an existing one up to the current schema."""
    existed = db_connection.database_exists(context.db_path)
    store = context.store(create=True)
    version = current_version(store.connection)
    payload = {
        "path": str(context.db_path),
        "created": not existed,
        "schema_version": version,
    }
    if 0 < store.previous_version < 26:
        notice = "Existing shelf values retained. New issues use moving average per location."
        if store.count("SELECT count(*) FROM empty_shelf_residues"):
            from fieldmark.money import format_money

            residue = store.count("SELECT sum(residue) FROM empty_shelf_residues")
            notice += f" Separated {format_money(residue)} on empty shelves at upgrade. "
            notice += "Use report stock-moves to check the opening balance."
        payload["stock"] = notice
        if not context.json_output:
            click.echo(notice)
    if context.json_output:
        emit_json({"ok": True, "data": payload})
    else:
        verb = "opened" if existed else "created"
        click.echo(f"{verb} {payload['path']} at schema version {version}")
    return 0


@click.command(name="healthcheck")
@click.pass_obj
def healthcheck(context: CliContext) -> int:
    """Check that the database can be read, is consistent and is writable."""
    report = inspect_database(context.db_path)
    if context.json_output:
        emit_json({"ok": report.healthy, "data": _as_payload(report)})
    else:
        _print_text(report)
    return 0 if report.healthy else 1


def _as_payload(report: DatabaseReport) -> dict[str, object]:
    return {
        "status": "ok" if report.healthy else "degraded",
        "path": str(report.path),
        "checks": {
            "exists": report.exists,
            "integrity": report.integrity,
            "schema_version": report.schema_version,
            "schema_expected": report.expected_version,
            "writable": report.writable,
            "audited_events": report.audited_events,
        },
        "problems": list(report.problems),
    }


def _print_text(report: DatabaseReport) -> None:
    click.echo(f"status: {'ok' if report.healthy else 'degraded'}")
    click.echo(f"  database: {report.path}")
    click.echo(f"  integrity: {report.integrity}")
    click.echo(f"  schema_version: {report.schema_version}")
    click.echo(f"  writable: {report.writable}")
    click.echo(f"  audited_events: {report.audited_events}")
    for problem in report.problems:
        click.echo(f"  problem: {problem}", err=True)


@click.command(name="metrics")
@click.pass_obj
def metrics(context: CliContext) -> int:
    """Print the metrics gathered by this process in Prometheus text format."""
    text = METRICS.render()
    if context.json_output:
        emit_json({"ok": True, "data": {"exposition": text}})
    else:
        click.echo(text, nl=False)
    return 0
