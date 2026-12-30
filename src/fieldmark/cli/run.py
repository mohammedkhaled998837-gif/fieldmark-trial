"""The monthly invoice run, as a command."""

from __future__ import annotations

from dataclasses import asdict

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record, emit_table
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.run import InvoiceRun
from fieldmark.money import format_money

LINE_HEADERS = ("CONTRACT", "OUTCOME", "INVOICE", "TOTAL", "NOTE")


@click.command(name="run")
@click.option("--month", required=True, help="Month to bill, YYYY-MM.")
@click.option(
    "--customer",
    "customer_reference",
    default=None,
    help="Bill one customer only; every contract in force by default.",
)
@click.pass_obj
def command(context: CliContext, month: str, customer_reference: str | None) -> int:
    """Bill every contract in force for one month, once."""
    store = context.store(write=True)
    customer_id = None
    if customer_reference is not None:
        customer_id = resolve_customer(store, customer_reference).id
    report = InvoiceRun(store).run(month=month, customer_id=customer_id)
    if context.json_output:
        emit_record(
            context,
            data={
                "month": report.month,
                "billed": report.billed,
                "skipped": report.skipped,
                "failed": report.failed,
                "total_cents": report.total_cents,
                "lines": [asdict(line) for line in report.lines],
            },
            sentence="",
        )
    else:
        emit_table(
            context,
            list(report.lines),
            LINE_HEADERS,
            lambda line: (
                line.contract_code,
                line.status,
                line.invoice_number or "-",
                format_money(line.total_cents),
                line.note,
            ),
            "no contract in force to bill",
        )
        click.echo(
            f"billed {report.billed}, skipped {report.skipped}, failed {report.failed},"
            f" worth {format_money(report.total_cents)}"
        )
    return 1 if report.failed else 0
