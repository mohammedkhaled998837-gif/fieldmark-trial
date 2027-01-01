"""The command-line entry point.

The group only wires configuration and output mode; every command parses its
options, calls one domain operation and formats the result. Errors are typed,
so the exit status is decided here and nowhere else.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import click

from fieldmark.cli import asset as asset_commands
from fieldmark.cli import attention as attention_commands
from fieldmark.cli import check as check_commands
from fieldmark.cli import contract as contract_commands
from fieldmark.cli import customer as customer_commands
from fieldmark.cli import export as export_commands
from fieldmark.cli import find as find_commands
from fieldmark.cli import health as health_commands
from fieldmark.cli import import_ as import_commands
from fieldmark.cli import invoice as invoice_commands

# Imported for its side effect: the module adds its commands to the invoice
# group when it is imported, so nothing here reads the name.
from fieldmark.cli import (  # noqa: F401  # pylint: disable=unused-import
    invoice_payments as invoice_payment_commands,
)
from fieldmark.cli import maintenance as maintenance_commands
from fieldmark.cli import plan as plan_commands
from fieldmark.cli import purchase as purchase_commands
from fieldmark.cli import quote as quote_commands
from fieldmark.cli import report as report_commands
from fieldmark.cli import rota as rota_commands
from fieldmark.cli import run as run_commands
from fieldmark.cli import site as site_commands
from fieldmark.cli import stock as stock_commands
from fieldmark.cli import technician as technician_commands
from fieldmark.cli import workorder as workorder_commands
from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_error, finish_document, start_document
from fieldmark.cli.periods import period_options
from fieldmark.config import Settings
from fieldmark.errors import EXIT_UNUSABLE, FieldmarkError
from fieldmark.telemetry import METRICS, configure_error_tracking, configure_logging
from fieldmark.version import __version__

LOG_LEVEL_CHOICES = ("debug", "info", "warning", "error")


@click.group(name="fieldmark", context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--db",
    "db_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Database file to operate on. Defaults to FIELDMARK_DB.",
)
@click.option(
    "--actor", default=None, help="Operator recorded on every change. Defaults to FIELDMARK_ACTOR."
)
@click.option(
    "--json",
    "json_output",
    is_flag=True,
    default=False,
    help="Emit machine-readable JSON instead of text.",
)
@click.option(
    "--log-level",
    type=click.Choice(LOG_LEVEL_CHOICES),
    default=None,
    help="Verbosity of the log on stderr.",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Let a command replace a file that is already there, such as an export.",
)
@click.version_option(version=__version__, prog_name="fieldmark")
@click.pass_context
def cli(
    ctx: click.Context,
    db_path: Path | None,
    actor: str | None,
    json_output: bool,
    log_level: str | None,
    force: bool,
) -> None:
    """Field-service operations for equipment maintenance."""
    settings = Settings.from_environ(os.environ)
    if db_path is not None:
        settings = replace(settings, db_path=db_path)
    if actor is not None:
        settings = replace(settings, actor=actor.strip() or None)
    if log_level is not None:
        settings = replace(settings, log_level=log_level)
    configure_logging(settings.log_level, settings.log_json)
    configure_error_tracking(settings.sentry_dsn)
    context = CliContext(settings=settings, json_output=json_output, force=force)
    ctx.obj = context
    ctx.call_on_close(context.close)


cli.add_command(health_commands.init)
period_options(report_commands.group)
period_options(export_commands.group)
cli.add_command(health_commands.healthcheck)
cli.add_command(health_commands.metrics)
cli.add_command(maintenance_commands.backup)
cli.add_command(maintenance_commands.verify_backup_command)
cli.add_command(maintenance_commands.restore_command)
cli.add_command(customer_commands.group)
cli.add_command(site_commands.group)
cli.add_command(asset_commands.group)
cli.add_command(contract_commands.group)
cli.add_command(workorder_commands.group)
cli.add_command(plan_commands.group)
cli.add_command(export_commands.group)
cli.add_command(import_commands.group)
cli.add_command(report_commands.group)
cli.add_command(rota_commands.group)
cli.add_command(attention_commands.command)
cli.add_command(find_commands.command)
cli.add_command(check_commands.command)
cli.add_command(run_commands.command)
cli.add_command(purchase_commands.group)
cli.add_command(quote_commands.group)
cli.add_command(invoice_commands.group)
cli.add_command(stock_commands.group)
cli.add_command(technician_commands.group)


def _command_label(argv: Sequence[str]) -> str:
    """The command path an operator typed, for the metrics label."""
    words = [token for token in argv if not token.startswith("-")]
    return " ".join(words[:2]) if words else "fieldmark"


def main(args: Sequence[str] | None = None) -> int:
    """Run the CLI and return the process exit status.

    When JSON was asked for, the documents the command produced are written once
    at the end: a command answers once, and half a document is not an answer.
    """
    argv = list(sys.argv[1:] if args is None else args)
    json_output = "--json" in argv
    if not json_output:
        return _dispatch(argv, json_output=False)
    start_document()
    try:
        return _dispatch(argv, json_output=True)
    finally:
        finish_document()


def _dispatch(argv: Sequence[str], *, json_output: bool) -> int:
    """Run one command and record how it went."""
    label = _command_label(argv)
    started = time.perf_counter()
    try:
        result = cli.main(args=argv, prog_name="fieldmark", standalone_mode=False)
    except click.exceptions.Exit as signal:
        METRICS.record_command(label, "ok", time.perf_counter() - started)
        return int(signal.exit_code)
    except click.exceptions.Abort:
        METRICS.record_command(label, "aborted", time.perf_counter() - started)
        return EXIT_UNUSABLE
    except click.ClickException as error:
        error.show()
        METRICS.record_command(label, "unusable", time.perf_counter() - started)
        return EXIT_UNUSABLE
    except FieldmarkError as error:
        emit_error(error, json_output=json_output)
        METRICS.record_command(label, "error", time.perf_counter() - started)
        return error.exit_status
    status = result if isinstance(result, int) else 0
    METRICS.record_command(
        label, "ok" if status == 0 else "negative", time.perf_counter() - started
    )
    return status
