"""How the money moved and what the next days already promise."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.db.store import Store
from fieldmark.domain.reporting import (
    cash_by_method,
    outlook,
)
from fieldmark.domain.reporting.cash import cash_by_customer, cash_by_month_and_method
from fieldmark.domain.reporting.outlook import Outlook, outlook_by_month, outlook_by_party
from fieldmark.money import format_money


def _methods_by_month(context: CliContext, store: Store, months: int) -> None:
    """The same window, split into the month each movement happened in."""
    rows = cash_by_month_and_method(store, months=months)
    emit_report(
        context,
        rows,
        ("MONTH", "METHOD", "IN", "OUT", "NET"),
        lambda row: (
            row.month,
            row.method,
            format_money(row.in_cents),
            format_money(row.out_cents),
            format_money(row.net_cents),
        ),
        "no money has moved yet",
        totals={
            "rows": len(rows),
            "months": len({row.month for row in rows}),
            "methods": len({row.method for row in rows}),
            "in_cents": sum(row.in_cents for row in rows),
            "out_cents": sum(row.out_cents for row in rows),
            "net_cents": sum(row.net_cents for row in rows),
        },
        summary=(
            f"{len({row.method for row in rows})} methods over"
            f" {len({row.month for row in rows})} months,"
            f" in {format_money(sum(row.in_cents for row in rows))},"
            f" out {format_money(sum(row.out_cents for row in rows))}"
        ),
    )


@group.command("methods")
@click.option(
    "--months",
    type=click.IntRange(min=1),
    default=6,
    show_default=True,
    help="How many months back to show.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Split each way of paying into the months it moved in.",
)
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="Gather the money that moved under the account it moved for.",
)
@click.pass_obj
def show_methods(context: CliContext, months: int, by_month: bool, by_customer: bool) -> int:
    """What came in and went back out on each way of paying."""
    if by_customer:
        accounts = cash_by_customer(context.store(), months=months)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "METHOD", "IN", "OUT", "NET"),
            lambda row: (
                row.customer_code,
                row.method,
                format_money(row.in_cents),
                format_money(row.out_cents),
                format_money(row.net_cents),
            ),
            "no money moved in the window",
            totals={
                "accounts": len({row.customer_code for row in accounts}),
                "in_cents": sum(row.in_cents for row in accounts),
                "out_cents": sum(row.out_cents for row in accounts),
                "net_cents": sum(row.net_cents for row in accounts),
            },
            summary=(
                f"{format_money(sum(row.net_cents for row in accounts))} net across"
                f" {len({row.customer_code for row in accounts})} accounts"
            ),
        )
        return 0
    store = context.store()
    if by_month:
        _methods_by_month(context, store, months)
        return 0
    rows = cash_by_method(store, months=months)
    emit_report(
        context,
        rows,
        ("METHOD", "IN", "OUT", "NET"),
        lambda row: (
            row.method,
            format_money(row.in_cents),
            format_money(row.out_cents),
            format_money(row.net_cents),
        ),
        "no money has moved yet",
        totals={
            "methods": len(rows),
            "in_cents": sum(row.in_cents for row in rows),
            "out_cents": sum(row.out_cents for row in rows),
            "net_cents": sum(row.net_cents for row in rows),
        },
        summary=(
            f"{len(rows)} methods over {months} months,"
            f" in {format_money(sum(row.in_cents for row in rows))},"
            f" out {format_money(sum(row.out_cents for row in rows))}"
        ),
    )
    return 0


def _outlook_by_party(context: CliContext, report: Outlook, days: int) -> None:
    """The same window, gathered under the party on the other side of it."""
    gathered = outlook_by_party(report)
    emit_report(
        context,
        gathered,
        ("PARTY", "LINES", "IN", "OUT", "NET", "FIRST", "LAST"),
        lambda row: (
            row.party,
            str(row.lines),
            format_money(row.in_cents),
            format_money(row.out_cents),
            format_money(row.net_cents),
            row.first_on,
            row.last_on,
        ),
        "nothing is due either way in that window",
        totals={
            "parties": len(gathered),
            "lines": sum(row.lines for row in gathered),
            "in_cents": sum(row.in_cents for row in gathered),
            "out_cents": sum(row.out_cents for row in gathered),
            "net_cents": sum(row.net_cents for row in gathered),
            "until": report.until,
        },
        summary=(
            f"{len(gathered)} parties to {report.until} over {days} days,"
            f" in {format_money(sum(row.in_cents for row in gathered))},"
            f" out {format_money(sum(row.out_cents for row in gathered))}"
        ),
    )


@group.command("outlook")
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=30,
    show_default=True,
    help="How far ahead to look.",
)
@click.option(
    "--by-party",
    "by_party",
    is_flag=True,
    help="Gather the window under the party on the other side of it.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the window under the month each movement falls in.",
)
@click.pass_obj
def show_outlook(context: CliContext, days: int, by_party: bool, by_month: bool) -> int:
    """What the book already promises to bring in and pay out in the next days."""
    report = outlook(context.store(), days=days)
    if by_month:
        months = outlook_by_month(report)
        emit_report(
            context,
            months,
            ("MONTH", "IN", "OUT", "NET"),
            lambda row: (
                row.month,
                format_money(row.in_cents),
                format_money(row.out_cents),
                format_money(row.net_cents),
            ),
            "nothing is promised inside the window",
            totals={
                "months": len(months),
                "in_cents": report.in_cents,
                "out_cents": report.out_cents,
                "net_cents": report.net_cents,
            },
            summary=(
                f"{format_money(report.net_cents)} expected across"
                f" {len(months)} months from {report.as_of}"
            ),
        )
        return 0
    if by_party:
        _outlook_by_party(context, report, days)
        return 0
    emit_report(
        context,
        report.rows,
        ("DAY", "WAY", "WHAT", "PARTY", "AMOUNT"),
        lambda row: (
            row.expected_on,
            "in" if row.kind == "in" else "out",
            row.reference,
            row.party,
            format_money(row.amount_cents),
        ),
        "nothing is due either way in that window",
        totals={
            "lines": len(report.rows),
            "in_cents": report.in_cents,
            "out_cents": report.out_cents,
            "net_cents": report.net_cents,
            "as_of": report.as_of,
            "until": report.until,
        },
        summary=(
            f"to {report.until}: in {format_money(report.in_cents)},"
            f" out {format_money(report.out_cents)}, net {format_money(report.net_cents)}"
        ),
    )
    return 0
