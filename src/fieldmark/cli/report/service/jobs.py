"""One job, one month, and what is overdue."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.export import refuse_an_existing_file
from fieldmark.cli.output import emit_record, emit_report, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import workorder as resolve_workorder
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.reporting import job_cost, monthly_pack, overdue_invoices
from fieldmark.errors import ValidationError
from fieldmark.money import format_money


@group.command("monthly")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--month", "month", required=True, help="Month to report on, YYYY-MM.")
@click.option(
    "--out",
    "destination",
    default=None,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write the pack to this file instead of the screen.",
)
@click.pass_obj
def monthly(
    context: CliContext, customer_reference: str, month: str, destination: Path | None
) -> int:
    """One page with the promises, the money and the time."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    if len(month) != 7 or month[4] != "-" or not month.replace("-", "").isdigit():
        raise ValidationError("a month reads YYYY-MM", field="month", value=month)
    pack = monthly_pack(store, customer.id, month=month)
    if destination is not None:
        refuse_an_existing_file(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(pack, encoding="utf-8")
        emit_text(context, f"wrote the {month} pack to {destination}")
        return 0
    emit_text(context, pack)
    return 0


OVERDUE_HEADERS = ("NUMBER", "DUE", "DAYS LATE", "TOTAL", "OUTSTANDING")
PRIORITY_HEADERS = ("PRIORITY", "JOBS", "RESPONSE MET", "RESOLUTION MET", "WORST LATE (MIN)")


@dataclass(frozen=True)
class LateInvoice:
    """One invoice past its due date, and whose it is."""

    customer_code: str
    number: str
    due_on: str
    days_late: int
    total_cents: int
    outstanding_cents: int


@group.command("overdue")
@click.option(
    "--customer", "customer_reference", default=None, help="One customer; every one by default."
)
@click.option("--until", "until", default=None, help="Read the book as it stood that day.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="One line per account instead of one per invoice.",
)
@click.option(
    "--by-age",
    "by_age",
    is_flag=True,
    help="Gather the late invoices by how late they are.",
)
@click.option(
    "--by-month",
    "by_month",
    is_flag=True,
    help="Gather the late invoices under the month they were due.",
)
@click.pass_obj
def overdue(
    context: CliContext,
    customer_reference: str | None,
    until: str | None,
    by_customer: bool,
    by_age: bool,
    by_month: bool,
) -> int:
    """Invoices past their due date with money still owed, one account or all."""
    store = context.store()
    as_of = parse_day(until) if until else None
    if customer_reference is not None:
        account = resolve_customer(store, customer_reference)
        found = [(account.code, item) for item in overdue_invoices(store, account.id, as_of=as_of)]
        empty = f"{account.code} owes nothing past its due date"
    else:
        found = [
            (account.code, item)
            for account in CustomerRepository(store).list_all()
            for item in overdue_invoices(store, account.id, as_of=as_of)
        ]
        empty = "nothing is past its due date"
    late = [
        LateInvoice(
            customer_code=code,
            number=item.number,
            due_on=item.due_on,
            days_late=item.days_late,
            total_cents=item.total_cents,
            outstanding_cents=item.outstanding_cents,
        )
        for code, item in found
    ]
    late.sort(key=lambda row: (-row.days_late, row.customer_code, row.number))
    if by_age:
        _emit_late_by_age(context, late, empty)
        return 0
    if by_month:
        _emit_late_by_month(context, late, empty)
        return 0
    if by_customer:
        accounts = _late_by_customer(late)
        emit_report(
            context,
            accounts,
            ("CUSTOMER", "INVOICES", "OLDEST LATE", "OUTSTANDING"),
            lambda row: (
                row.customer_code,
                str(row.invoices),
                f"{row.oldest_days} days",
                format_money(row.outstanding_cents),
            ),
            empty,
            totals={
                "customers": len(accounts),
                "invoices": len(late),
                "outstanding_cents": sum(row.outstanding_cents for row in late),
            },
            summary=(
                f"{len(accounts)} accounts owe"
                f" {format_money(sum(row.outstanding_cents for row in late))}"
                f" across {len(late)} invoices past their due date"
            ),
        )
        return 0
    emit_report(
        context,
        late,
        ("CUSTOMER", *OVERDUE_HEADERS),
        lambda row: (
            row.customer_code,
            row.number,
            row.due_on,
            str(row.days_late),
            format_money(row.total_cents),
            format_money(row.outstanding_cents),
        ),
        empty,
        totals={
            "invoices": len(late),
            "outstanding_cents": sum(row.outstanding_cents for row in late),
            "customers": len({row.customer_code for row in late}),
        },
        summary=(
            f"{len(late)} invoices past due,"
            f" {format_money(sum(row.outstanding_cents for row in late))} owed"
        ),
    )
    return 0


@group.command("job")
@click.argument("reference")
@click.pass_obj
def show_job(context: CliContext, reference: str) -> int:
    """What one job earned, what its parts cost, and what was left on it."""
    store = context.store()
    order = resolve_workorder(store, reference)
    costed = job_cost(store, order.id)
    sentence = (
        f"{costed.code}: billed {format_money(costed.billed_cents)},"
        f" parts cost {format_money(costed.parts_cost_cents)},"
        f" margin {format_money(costed.margin_cents)}"
    )
    emit_record(
        context,
        data={
            "job": costed.code,
            "billed_cents": costed.billed_cents,
            "labour_value_cents": costed.labour_value_cents,
            "parts_cost_cents": costed.parts_cost_cents,
            "parts_charged_cents": costed.parts_charged_cents,
            "margin_cents": costed.margin_cents,
            "margin_share": round(costed.margin_share, 4),
        },
        sentence=sentence,
    )
    return 0


@dataclass(frozen=True)
class LateAccount:
    """One account's overdue money, gathered instead of listed invoice by invoice."""

    customer_code: str
    invoices: int
    oldest_days: int
    outstanding_cents: int


@dataclass(frozen=True)
class LateBand:
    """One stretch of lateness, the invoices in it and what is still owed."""

    band: str
    invoices: int
    outstanding_cents: int


LATE_BANDS = (
    ("under a month", 1, 30),
    ("one to two months", 31, 60),
    ("two to three months", 61, 90),
    ("over three months", 91, 100_000),
)


def _late_band(days_late: int) -> str:
    """Which stretch of lateness an invoice falls in."""
    for name, low, high in LATE_BANDS:
        if low <= days_late <= high:
            return name
    return "over three months"


def _late_by_age(late: list[LateInvoice]) -> list[LateBand]:
    """Gather the late invoices by how late they are, the worst band first.

    A list of invoices is a chasing sheet. By age it says how much of the money
    owed has been owed too long, which is the number a credit controller reports
    and the number a bad-debt provision is made from.
    """
    order = {name: index for index, (name, _, _) in enumerate(LATE_BANDS)}
    gathered: dict[str, LateBand] = {}
    for row in late:
        band = _late_band(row.days_late)
        seen = gathered.get(band)
        gathered[band] = LateBand(
            band=band,
            invoices=1 if seen is None else seen.invoices + 1,
            outstanding_cents=row.outstanding_cents
            + (0 if seen is None else seen.outstanding_cents),
        )
    return sorted(gathered.values(), key=lambda item: (order.get(item.band, 9), item.band))


def _emit_late_by_age(context: CliContext, late: list[LateInvoice], empty: str) -> None:
    """Print the late invoices by how late they are, worst band first."""
    bands = _late_by_age(late)
    outstanding = sum(row.outstanding_cents for row in late)
    emit_report(
        context,
        bands,
        ("BAND", "INVOICES", "OUTSTANDING"),
        lambda row: (row.band, str(row.invoices), format_money(row.outstanding_cents)),
        empty,
        totals={
            "bands": len(bands),
            "invoices": len(late),
            "outstanding_cents": outstanding,
        },
        summary=(
            f"{format_money(outstanding)} overdue across {len(late)} invoices in {len(bands)} bands"
        ),
    )


def _late_by_customer(late: list[LateInvoice]) -> list[LateAccount]:
    """Gather the late invoices under the account that owes the money.

    A list of invoices is what a credit controller works from; the same rows by
    account answer the question a manager asks, which is who is not paying.
    """
    gathered: dict[str, LateAccount] = {}
    for row in late:
        seen = gathered.get(row.customer_code)
        gathered[row.customer_code] = LateAccount(
            customer_code=row.customer_code,
            invoices=1 if seen is None else seen.invoices + 1,
            oldest_days=max(row.days_late, 0 if seen is None else seen.oldest_days),
            outstanding_cents=row.outstanding_cents
            + (0 if seen is None else seen.outstanding_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.outstanding_cents, item.customer_code))


@dataclass(frozen=True)
class DueMonth:
    """One month the book promised to be paid in, and what is still owed from it."""

    month: str
    invoices: int
    outstanding_cents: int
    worst_days: int


def _late_by_month(late: list[LateInvoice]) -> list[DueMonth]:
    """Gather the late invoices under the month they were due, oldest month first.

    By age the page says how bad the money is; by due month it says which month
    the book stopped collecting, which is the month whose promises were never
    worth making. Every invoice falls in exactly one month, so the months add
    back up to the total.
    """
    gathered: dict[str, DueMonth] = {}
    for row in late:
        month = row.due_on[:7]
        seen = gathered.get(month)
        gathered[month] = DueMonth(
            month=month,
            invoices=1 if seen is None else seen.invoices + 1,
            outstanding_cents=row.outstanding_cents
            + (0 if seen is None else seen.outstanding_cents),
            worst_days=max(row.days_late, 0 if seen is None else seen.worst_days),
        )
    return sorted(gathered.values(), key=lambda item: (item.month, item.worst_days))


def _emit_late_by_month(context: CliContext, late: list[LateInvoice], empty: str) -> None:
    """Print the late money under the month it was due, oldest month first."""
    months = _late_by_month(late)
    outstanding = sum(row.outstanding_cents for row in late)
    emit_report(
        context,
        months,
        ("DUE MONTH", "INVOICES", "OUTSTANDING", "WORST"),
        lambda row: (
            row.month,
            str(row.invoices),
            format_money(row.outstanding_cents),
            f"{row.worst_days} days",
        ),
        empty,
        totals={
            "months": len(months),
            "invoices": len(late),
            "outstanding_cents": outstanding,
        },
        summary=(
            f"{format_money(outstanding)} overdue from {len(months)} due months,"
            f" {len(late)} invoices"
        ),
    )
