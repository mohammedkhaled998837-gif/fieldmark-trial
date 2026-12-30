"""The money that went back."""

from __future__ import annotations

from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.report.books.rankings import ReasonTotal, _emit_by_reason
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.billing_reads import METHODS
from fieldmark.domain.reporting import (
    refunds,
    refunds_by_customer,
    refunds_by_method,
)
from fieldmark.domain.reporting.refunds import refunds_by_month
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


@group.command("refunds")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option("--customer", default=None, help="One customer, by code.")
@click.option("--method", default=None, type=click.Choice(METHODS), help="One way it went back.")
@click.option("--by-reason", "by_reason", is_flag=True, help="Group the money back by why.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the money back under the account that received it.",
)
@click.option(
    "--by-method",
    "by_method",
    is_flag=True,
    help="Gather the money back under the way it left.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the money back under the month it went out.",
)
@click.pass_obj
def refunds_listed(
    context: CliContext,
    days: int | None,
    customer: str | None,
    method: str | None,
    by_reason: bool,
    by_customer: bool,
    by_method: bool,
    by_month: bool,
) -> int:
    """Money handed back in the window, and what went back on each method."""
    store = context.store()
    span = None if days is None else window(store, days=days)
    account = resolve_customer(store, customer) if customer else None
    listed = refunds(
        store,
        window=span,
        customer_id=None if account is None else account.id,
        method=method,
    )
    if by_reason:
        return _emit_by_reason(
            context,
            [
                ReasonTotal(reason=row.reason, count=1, amount_cents=row.amount_cents, tax_cents=0)
                for row in listed.rows
            ],
            empty="nothing has been refunded",
            subject="REASON",
        )
    if by_month:
        months = refunds_by_month(listed)
        emit_report(
            context,
            months,
            ("MONTH", "REFUNDS", "AMOUNT"),
            lambda row: (row.month, str(row.refunds), format_money(row.amount_cents)),
            "nothing has been refunded",
            totals={
                "months": len(months),
                "refunds": len(listed.rows),
                "amount_cents": sum(row.amount_cents for row in months),
            },
            summary=(
                f"{len(listed.rows)} refunds over {len(months)} months,"
                f" {format_money(sum(row.amount_cents for row in months))}"
            ),
        )
        return 0
    if by_method:
        ways = refunds_by_method(listed)
        emit_report(
            context,
            ways,
            ("METHOD", "REFUNDS", "AMOUNT", "SHARE"),
            lambda row: (
                row.method,
                str(row.refunds),
                format_money(row.amount_cents),
                f"{row.share_bp / 100:.0f}%",
            ),
            "nothing has been refunded",
            totals={
                "methods": len(ways),
                "refunds": len(listed.rows),
                "amount_cents": listed.amount_cents,
            },
            summary=(f"{format_money(listed.amount_cents)} back over {len(ways)} methods"),
        )
        return 0
    if by_customer:
        gathered = refunds_by_customer(listed)
        emit_report(
            context,
            gathered,
            ("CUSTOMER", "NAME", "REFUNDS", "AMOUNT"),
            lambda row: (
                row.customer_code,
                row.customer_name,
                str(row.refunds),
                format_money(row.amount_cents),
            ),
            "nothing has been refunded",
            totals={
                "customers": len(gathered),
                "refunds": len(listed.rows),
                "amount_cents": sum(row.amount_cents for row in listed.rows),
            },
            summary=(
                f"{len(gathered)} accounts were refunded"
                f" {format_money(sum(row.amount_cents for row in listed.rows))}"
            ),
        )
        return 0
    emit_report(
        context,
        listed.rows,
        ("PAID", "CUSTOMER", "INVOICE", "AMOUNT", "METHOD", "REASON"),
        lambda row: (
            row.paid_on,
            f"{row.customer_code} {row.customer_name}",
            row.invoice_number,
            format_money(row.amount_cents),
            row.method,
            row.reason,
        ),
        "nothing has been refunded",
        totals={
            "refunded_cents": listed.amount_cents,
            "by_method": listed.by_method,
        },
    )
    if not context.json_output:
        emit_text(context, f"Refunded: {format_money(listed.amount_cents)}")
        for method, total in listed.by_method.items():
            emit_text(context, f"  {method}: {format_money(total)}")
    return 0
