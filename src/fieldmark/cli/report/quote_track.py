"""The quotes that are still waiting, and the ones the book won."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.domain.reporting import (
    open_quotes,
    open_quotes_by_customer,
    quote_wins,
    quote_wins_by_band,
)
from fieldmark.domain.reporting.quote_age import open_quotes_by_age_band, open_quotes_by_month
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("quote-age")
@click.option(
    "--stale",
    "stale_days",
    type=click.IntRange(min=0),
    default=30,
    show_default=True,
    help="Days after which a quote counts as having waited too long.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the open quotes under the account that has not answered.",
)
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the open quotes by how long they have been waiting.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the open quotes under the month they were priced.",
)
@click.pass_obj
def show_quote_age(
    context: CliContext, stale_days: int, by_customer: bool, by_band: bool, by_month: bool
) -> int:
    """Quotes still waiting for an answer, the one that has waited longest first."""
    report = open_quotes(context.store(), stale_days=stale_days)
    stale = report.stale(stale_days)
    if by_month:
        months = open_quotes_by_month(report)
        emit_report(
            context,
            months,
            ("PRICED IN", "QUOTES", "VALUE", "OLDEST"),
            lambda row: (
                row.month,
                str(row.quotes),
                format_money(row.amount_cents),
                f"{row.oldest_days} days",
            ),
            "no quote is waiting for an answer",
            totals={
                "months": len(months),
                "quotes": len(report.rows),
                "amount_cents": report.amount_cents,
                "oldest_days": report.oldest_days,
                "stale": stale,
            },
            summary=(
                f"{len(report.rows)} quotes open across {len(months)} months,"
                f" {format_money(report.amount_cents)} of pipeline"
            ),
        )
        return 0
    if by_band:
        bands = open_quotes_by_age_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "QUOTES", "VALUE", "OLDEST"),
            lambda row: (
                row.band,
                str(row.quotes),
                format_money(row.amount_cents),
                f"{row.oldest_days} days",
            ),
            "no quote is waiting for an answer",
            totals={
                "bands": len(bands),
                "quotes": len(report.rows),
                "amount_cents": report.amount_cents,
                "oldest_days": report.oldest_days,
                "stale": stale,
            },
            summary=(
                f"{len(report.rows)} quotes open in {len(bands)} bands,"
                f" {format_money(report.amount_cents)} waiting on an answer"
            ),
        )
        return 0
    if by_customer:
        gathered = open_quotes_by_customer(report)
        emit_report(
            context,
            gathered,
            ("CUSTOMER", "QUOTES", "OLDEST", "VALUE"),
            lambda row: (
                row.customer_code,
                str(row.quotes),
                f"{row.oldest_days} days",
                format_money(row.amount_cents),
            ),
            "no quote is waiting for an answer",
            totals={
                "customers": len(gathered),
                "quotes": len(report.rows),
                "amount_cents": report.amount_cents,
                "oldest_days": report.oldest_days,
            },
            summary=(
                f"{len(gathered)} accounts have {len(report.rows)} quotes open, worth"
                f" {format_money(report.amount_cents)}"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("QUOTE", "CUSTOMER", "STATE", "RAISED", "AGE", "VALID UNTIL", "VALUE"),
        lambda row: (
            row.number,
            row.customer_code,
            row.status,
            row.raised_on,
            f"{row.age_days}d",
            row.valid_until or "-",
            format_money(row.amount_cents),
        ),
        "no quote is waiting for an answer",
        totals={
            "quotes": len(report.rows),
            "stale": len(stale),
            "stale_days": stale_days,
            "amount_cents": report.amount_cents,
            "oldest_days": report.oldest_days,
        },
        summary=(
            f"{len(report.rows)} quotes are still open, worth"
            f" {format_money(report.amount_cents)}; {len(stale)} have waited more than"
            f" {stale_days} days"
        ),
    )
    return 0


@group.command("quote-win")
@window_options(365, help_text="How far back to take the quotes that were raised.")
@click.option(
    "--by-band",
    "by_band",
    is_flag=True,
    help="Gather the accounts by the share of their decided quotes they won.",
)
@click.pass_obj
def show_quote_win(context: CliContext, days: int, until: str | None, by_band: bool) -> int:
    """How each customer answered the work we priced for them."""
    store = context.store()
    span = window(store, days=days, until=parse_day(until) if until else None)
    report = quote_wins(store, window=span)
    if by_band:
        bands = quote_wins_by_band(report)
        emit_report(
            context,
            bands,
            ("BAND", "ACCOUNTS", "WON", "LOST", "SHARE"),
            lambda row: (
                row.band,
                str(row.accounts),
                format_money(row.won_cents),
                format_money(row.lost_cents),
                f"{row.won_bp / 100:.0f}%",
            ),
            "no quotes were raised in the window",
            totals={
                "bands": len(bands),
                "accounts": len(report.rows),
                "won_cents": sum(row.won_cents for row in report.rows),
                "lost_cents": sum(row.lost_cents for row in report.rows),
            },
            summary=(
                f"{len(report.rows)} accounts in {len(bands)} bands,"
                f" {format_money(sum(row.won_cents for row in report.rows))} won"
            ),
        )
        return 0
    emit_report(
        context,
        report.rows,
        ("CUSTOMER", "PRICED", "WON", "LOST", "OPEN", "WON VALUE", "OPEN VALUE", "WIN"),
        lambda row: (
            row.customer_code,
            str(row.priced),
            str(row.won),
            str(row.lost),
            str(row.open),
            format_money(row.won_cents),
            format_money(row.open_cents),
            "-" if row.won + row.lost == 0 else f"{row.won_bp / 100:.0f}%",
        ),
        "nobody was quoted for in this window",
        totals={
            "customers": len(report.rows),
            "won_cents": report.won_cents,
            "lost_cents": report.lost_cents,
            "open_cents": report.open_cents,
            "won_bp": report.won_bp,
        },
        summary=(
            f"{len(report.rows)} customers were priced for since {report.since}:"
            f" {format_money(report.won_cents)} accepted, {format_money(report.lost_cents)}"
            f" declined, {format_money(report.open_cents)} still open"
        ),
    )
    return 0
