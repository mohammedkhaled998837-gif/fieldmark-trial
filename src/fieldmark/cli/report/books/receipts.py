"""The money that came in and the way it arrived."""

from __future__ import annotations

from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.billing_reads import METHODS
from fieldmark.domain.reporting import (
    payments,
    payments_by_customer,
    payments_by_month,
)
from fieldmark.domain.reporting.payments import PaymentList, payments_by_band, payments_by_method
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@dataclass(frozen=True)
class RankingLine:
    """One row of a ranking, with the money as numbers so JSON carries figures."""

    subject: str
    billed_cents: int
    credited_cents: int
    parts_cost_cents: int
    labour_cost_cents: int
    margin_cents: int
    margin_bp: int


def _payments_by_method(context: CliContext, listed: PaymentList) -> None:
    """Print the money received under the way it arrived, biggest way first."""
    ways = payments_by_method(listed)
    emit_report(
        context,
        ways,
        ("METHOD", "PAYMENTS", "AMOUNT"),
        lambda row: (row.method, str(row.entries), format_money(row.amount_cents)),
        "nothing has been received",
        totals={
            "methods": len(ways),
            "payments": len(listed.rows),
            "amount_cents": sum(row.amount_cents for row in ways),
        },
        summary=(
            f"{len(listed.rows)} payments over {len(ways)} methods,"
            f" {format_money(sum(row.amount_cents for row in ways))} received"
        ),
    )


def _payments_by_band(context: CliContext, listed: PaymentList) -> None:
    """Print the receipts by the size of each one, smallest first."""
    bands = payments_by_band(listed)
    emit_report(
        context,
        bands,
        ("BAND", "PAYMENTS", "RECEIVED"),
        lambda row: (row.band, str(row.payments), format_money(row.amount_cents)),
        "no money was received in the window",
        totals={
            "bands": len(bands),
            "payments": len(listed.rows),
            "amount_cents": listed.total_cents,
        },
        summary=(
            f"{len(listed.rows)} receipts in {len(bands)} bands,"
            f" {format_money(listed.total_cents)} received"
        ),
    )


@group.command("payments")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option("--customer", default=None, help="One customer, by code.")
@click.option("--method", default=None, type=click.Choice(METHODS), help="One way it arrived.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the money received under the account that sent it.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the money received under the month it arrived.",
)
@click.option(
    "--by-method",
    "by_method",
    is_flag=True,
    help="Gather the money received under the way it arrived.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the receipts by the size of each one.",
)
@click.pass_obj
def payments_received(
    context: CliContext,
    days: int | None,
    customer: str | None,
    method: str | None,
    by_customer: bool,
    by_month: bool,
    by_method: bool,
    by_band: bool,
) -> int:
    """Money received, with the invoice it settled and the way it arrived."""
    store = context.store()
    span = None if days is None else window(store, days=days)
    account = resolve_customer(store, customer) if customer else None
    listed = payments(
        store,
        window=span,
        customer_id=None if account is None else account.id,
        method=method,
    )
    if by_band:
        _payments_by_band(context, listed)
        return 0
    if by_method:
        _payments_by_method(context, listed)
        return 0
    if by_month:
        months = payments_by_month(listed)
        emit_report(
            context,
            months,
            ("MONTH", "PAYMENTS", "AMOUNT", "AVERAGE"),
            lambda row: (
                row.month,
                str(row.payments),
                format_money(row.amount_cents),
                format_money(row.average_cents),
            ),
            "no money was received",
            totals={
                "months": len(months),
                "payments": len(listed.rows),
                "amount_cents": listed.total_cents,
            },
            summary=(f"{format_money(listed.total_cents)} in over {len(months)} months"),
        )
        return 0
    if by_customer:
        gathered = payments_by_customer(listed)
        emit_report(
            context,
            gathered,
            ("CUSTOMER", "NAME", "PAYMENTS", "AMOUNT"),
            lambda row: (
                row.customer_code,
                row.customer_name,
                str(row.entries),
                format_money(row.amount_cents),
            ),
            "no money was received",
            totals={
                "customers": len(gathered),
                "payments": len(listed.rows),
                "amount_cents": sum(row.amount_cents for row in listed.rows),
            },
            summary=(
                f"{len(gathered)} accounts paid"
                f" {format_money(sum(row.amount_cents for row in listed.rows))}"
                f" across {len(listed.rows)} payments"
            ),
        )
        return 0
    emit_report(
        context,
        listed.rows,
        ("RECEIVED", "CUSTOMER", "INVOICE", "AMOUNT", "METHOD", "REFERENCE"),
        lambda row: (
            row.received_on,
            f"{row.customer_code} {row.customer_name}",
            row.invoice_number,
            format_money(row.amount_cents),
            row.method,
            row.reference or "",
        ),
        "nothing has been received",
        totals={
            "received_cents": listed.total_cents,
            "refunded_cents": listed.refunded_cents,
            "net_cents": listed.net_cents,
            "by_method": listed.by_method,
        },
    )
    if not context.json_output:
        emit_text(context, f"Received: {format_money(listed.total_cents)}")
        for method, total in listed.by_method.items():
            emit_text(context, f"  {method}: {format_money(total)}")
        if listed.refunded_cents:
            emit_text(context, f"Refunded: {format_money(listed.refunded_cents)}")
            emit_text(context, f"Kept: {format_money(listed.net_cents)}")
    return 0
