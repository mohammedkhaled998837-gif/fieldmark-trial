"""Rankings: credits, payments, and who earns what."""

from __future__ import annotations

from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report, emit_table, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.reporting import (
    Costs,
    credit_notes,
    credits_by_customer,
    margins_by_band,
    margins_by_customer,
    profit_by_contract,
    profit_by_customer,
)
from fieldmark.domain.reporting.credit_notes import credits_by_band, credits_by_month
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


def _ranking_line(
    subject: str, costs: Costs, margin_cents: int, margin_share: float
) -> RankingLine:
    """One ranking row, built from the same costs every margin report reads."""
    return RankingLine(
        subject=subject,
        billed_cents=costs.billed_cents,
        credited_cents=costs.credited_cents,
        parts_cost_cents=costs.parts_cost_cents,
        labour_cost_cents=costs.labour_cost_cents,
        margin_cents=margin_cents,
        margin_bp=round(margin_share * 10_000),
    )


def _emit_ranking(context: CliContext, rows: list[RankingLine], header: str) -> None:
    """A ranking's table: one subject column, then the money.

    The rows are records rather than formatted cells, because the same page is
    read by a person and by a script: a caller asking for JSON gets the money as
    numbers, and the table is formatted here instead of in the reader.
    """
    emit_table(
        context,
        rows,
        (header, "BILLED", "CREDITED", "PARTS", "LABOUR", "MARGIN", "SHARE"),
        lambda row: (
            row.subject,
            format_money(row.billed_cents),
            format_money(row.credited_cents),
            format_money(row.parts_cost_cents),
            format_money(row.labour_cost_cents),
            format_money(row.margin_cents),
            f"{row.margin_bp / 100:.0f}%",
        ),
        "nothing has been billed yet",
    )


@dataclass(frozen=True)
class ReasonTotal:
    """One reason money was given back, and what it came to."""

    reason: str
    count: int
    amount_cents: int
    tax_cents: int


def _emit_by_reason(
    context: CliContext, parts: list[ReasonTotal], *, empty: str, subject: str
) -> int:
    """Group the money given back by the reason written on it.

    One reason per row, biggest first, with the count and the tax. The reasons
    are free text, so a book that says "goodwill" and "good will" shows two rows:
    that is the book's own inconsistency, and hiding it would be worse.
    """
    totals: dict[str, ReasonTotal] = {}
    for part in parts:
        seen = totals.get(part.reason)
        totals[part.reason] = ReasonTotal(
            reason=part.reason,
            count=(seen.count if seen else 0) + 1,
            amount_cents=(seen.amount_cents if seen else 0) + part.amount_cents,
            tax_cents=(seen.tax_cents if seen else 0) + part.tax_cents,
        )
    rows = sorted(totals.values(), key=lambda row: (-row.amount_cents, row.reason))
    emit_report(
        context,
        rows,
        (subject, "COUNT", "AMOUNT", "TAX"),
        lambda row: (
            row.reason,
            str(row.count),
            format_money(row.amount_cents),
            format_money(row.tax_cents),
        ),
        empty,
        totals={
            "reasons": len(rows),
            "notes": sum(row.count for row in rows),
            "amount_cents": sum(row.amount_cents for row in rows),
            "tax_cents": sum(row.tax_cents for row in rows),
        },
        summary=(
            f"{sum(row.count for row in rows)} notes over {len(rows)} reasons,"
            f" {format_money(sum(row.amount_cents for row in rows))}"
        ),
    )
    return 0


@group.command("profitability")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the accounts by the margin they left.",
)
@click.pass_obj
def profitability(context: CliContext, days: int | None, by_band: bool) -> int:
    """Every customer ranked by what they left after parts and labour."""
    store = context.store()
    span = None if days is None else window(store, days=days)
    rows = profit_by_customer(store, window=span)
    if by_band:
        bands = margins_by_band(rows)
        emit_report(
            context,
            bands,
            ("BAND", "ACCOUNTS", "BILLED", "MARGIN", "SHARE"),
            lambda row: (
                row.band,
                str(row.accounts),
                format_money(row.billed_cents),
                format_money(row.margin_cents),
                f"{row.share_bp / 100:.0f}%",
            ),
            "no billed work in the window",
            totals={
                "bands": len(bands),
                "accounts": len(rows),
                "billed_cents": sum(row.costs.net_billed_cents for row in rows),
                "margin_cents": sum(row.margin_cents for row in rows),
            },
            summary=(
                f"{len(rows)} accounts in {len(bands)} bands,"
                f" {format_money(sum(row.margin_cents for row in rows))} left"
            ),
        )
        return 0
    ranked = [
        _ranking_line(f"{row.code} {row.name}", row.costs, row.margin_cents, row.margin_share)
        for row in rows
    ]
    _emit_ranking(context, ranked, "CUSTOMER")
    return 0


@group.command("credits")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option("--customer", default=None, help="One customer, by code.")
@click.option(
    "--include-reversed",
    "include_reversed",
    is_flag=True,
    default=False,
    help="Also the notes that were taken back out.",
)
@click.option("--by-reason", "by_reason", is_flag=True, help="Group the notes by why.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the notes under the account they were raised against.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the notes under the month they were issued.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the notes by how much each one took off.",
)
@click.pass_obj
def credits_listed(
    context: CliContext,
    days: int | None,
    customer: str | None,
    include_reversed: bool,
    by_reason: bool,
    by_customer: bool,
    by_month: bool,
    by_band: bool,
) -> int:
    """Every credit note in the window, with the tax it handed back."""
    store = context.store()
    span = None if days is None else window(store, days=days)
    account = resolve_customer(store, customer) if customer else None
    if by_month and span is None:
        span = window(store, days=store.today().toordinal())
    listed = credit_notes(
        store,
        window=span,
        customer_id=None if account is None else account.id,
        include_reversed=include_reversed,
    )
    if by_band:
        bands = credits_by_band(listed)
        emit_report(
            context,
            bands,
            ("BAND", "NOTES", "AMOUNT", "TAX"),
            lambda row: (
                row.band,
                str(row.notes),
                format_money(row.amount_cents),
                format_money(row.tax_cents),
            ),
            "no credit notes were raised",
            totals={
                "bands": len(bands),
                "notes": len(listed.rows),
                "amount_cents": listed.amount_cents,
                "tax_cents": listed.tax_cents,
            },
            summary=(
                f"{len(listed.rows)} notes in {len(bands)} bands,"
                f" {format_money(listed.amount_cents)} credited"
            ),
        )
        return 0
    if by_month:
        months = credits_by_month(listed)
        emit_report(
            context,
            months,
            ("MONTH", "NOTES", "AMOUNT", "TAX"),
            lambda row: (
                row.month,
                str(row.notes),
                format_money(row.amount_cents),
                format_money(row.tax_cents),
            ),
            "no credit notes were raised",
            totals={
                "months": len(months),
                "notes": len(listed.rows),
                "amount_cents": sum(row.amount_cents for row in months),
                "tax_cents": sum(row.tax_cents for row in months),
            },
            summary=(
                f"{len(listed.rows)} notes over {len(months)} months,"
                f" {format_money(sum(row.amount_cents for row in months))} credited"
            ),
        )
        return 0
    if by_customer:
        gathered = credits_by_customer(listed)
        emit_report(
            context,
            gathered,
            ("CUSTOMER", "NAME", "NOTES", "AMOUNT", "TAX"),
            lambda row: (
                row.customer_code,
                row.customer_name,
                str(row.notes),
                format_money(row.amount_cents),
                format_money(row.tax_cents),
            ),
            "no credit notes were raised",
            totals={
                "customers": len(gathered),
                "notes": len(listed.rows),
                "amount_cents": listed.amount_cents,
                "tax_cents": listed.tax_cents,
            },
            summary=(
                f"{len(gathered)} accounts were credited"
                f" {format_money(listed.amount_cents)} across {len(listed.rows)} notes"
            ),
        )
        return 0
    if by_reason:
        return _emit_by_reason(
            context,
            [
                ReasonTotal(
                    reason=row.reason,
                    count=1,
                    amount_cents=row.amount_cents,
                    tax_cents=row.tax_cents,
                )
                for row in listed.rows
            ],
            empty="nothing has been credited",
            subject="REASON",
        )
    emit_report(
        context,
        listed.rows,
        ("CREDIT NOTE", "ISSUED", "CUSTOMER", "INVOICE", "AMOUNT", "TAX", "REASON"),
        lambda row: (
            row.number,
            row.issued_on,
            f"{row.customer_code} {row.customer_name}",
            row.invoice_number,
            format_money(row.amount_cents),
            format_money(row.tax_cents),
            row.reason,
        ),
        "nothing has been credited",
        totals={
            "credited_cents": listed.amount_cents,
            "tax_cents": listed.tax_cents,
        },
    )
    if not context.json_output:
        emit_text(
            context,
            f"Credited: {format_money(listed.amount_cents)}"
            f" of which tax: {format_money(listed.tax_cents)}",
        )
    return 0


@group.command("margins")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the contracts by the margin they left.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the contracts under the account that holds them.",
)
@click.pass_obj
def margins(context: CliContext, days: int | None, by_band: bool, by_customer: bool) -> int:
    """Every contract ranked by what it left after parts and labour."""
    store = context.store()
    span = None if days is None else window(store, days=days)
    rows = profit_by_contract(store, window=span)
    if by_customer:
        accounts = margins_by_customer(rows)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "CONTRACTS", "BILLED", "MARGIN", "SHARE"),
            lambda row: (
                row.customer_code,
                str(row.contracts),
                format_money(row.billed_cents),
                format_money(row.margin_cents),
                f"{row.margin_bp / 100:.0f}%",
            ),
            "no contract has money against it in the window",
            totals={
                "customers": len(accounts),
                "contracts": len(rows),
                "margin_cents": sum(row.margin_cents for row in rows),
            },
            summary=(
                f"{len(rows)} contracts across {len(accounts)} accounts,"
                f" {format_money(sum(row.margin_cents for row in rows))} left"
            ),
        )
        return 0
    if by_band:
        bands = margins_by_band(rows)
        emit_report(
            context,
            bands,
            ("BAND", "CONTRACTS", "BILLED", "MARGIN", "SHARE"),
            lambda row: (
                row.band,
                str(row.accounts),
                format_money(row.billed_cents),
                format_money(row.margin_cents),
                f"{row.share_bp / 100:.0f}%",
            ),
            "no contract has money against it in the window",
            totals={
                "bands": len(bands),
                "contracts": len(rows),
                "margin_cents": sum(row.margin_cents for row in rows),
            },
            summary=(
                f"{len(rows)} contracts in {len(bands)} bands,"
                f" {format_money(sum(row.margin_cents for row in rows))} left"
            ),
        )
        return 0
    ranked = [
        _ranking_line(
            f"{row.code} ({row.customer_code})", row.costs, row.margin_cents, row.margin_share
        )
        for row in rows
    ]
    _emit_ranking(context, ranked, "CONTRACT")
    return 0
