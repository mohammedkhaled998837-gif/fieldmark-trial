"""What is still owed, and the account as it stood on a day."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.export import refuse_an_existing_file
from fieldmark.cli.output import emit_report, emit_text
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import parse_day, window_options
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.db.store import Store
from fieldmark.domain.reporting import aged_debt, bucket_labels, statement
from fieldmark.domain.reporting.dso import days_to_pay
from fieldmark.money import format_money


def _aged_table_by_customer(
    context: CliContext, store: Store, as_of: date | None, customer_id: str | None = None
) -> int:
    """The same debt, one row per account, with a column per age band."""
    labels = bucket_labels()
    rows = _aged_by_customer(store, as_of, customer_id)
    emit_report(
        context,
        rows,
        ("CUSTOMER", "NAME", *labels, "OWED"),
        lambda row: (
            row.code,
            row.name,
            *(format_money(row.buckets.get(label, 0)) for label in labels),
            format_money(row.owed_cents),
        ),
        "nothing is owed",
        totals={
            "customers": len(rows),
            "owed_cents": sum(row.owed_cents for row in rows),
            "buckets": {label: sum(row.buckets.get(label, 0) for row in rows) for label in labels},
        },
        summary=(f"{len(rows)} accounts owe {format_money(sum(row.owed_cents for row in rows))}"),
    )
    return 0


@dataclass(frozen=True)
class AgeBucket:
    """One age band of the money owed."""

    bucket: str
    outstanding_cents: int


@dataclass(frozen=True)
class AgedCustomer:
    """One account's money owed, split into the same age bands."""

    code: str
    name: str
    buckets: dict[str, int]
    owed_cents: int


def _aged_by_customer(
    store: Store, as_of: date | None, customer_id: str | None = None
) -> list[AgedCustomer]:
    """Every account with money owed, the largest debt first."""
    from fieldmark.domain.customers import CustomerRepository

    rows = []
    for account in CustomerRepository(store).list_all():
        if customer_id is not None and account.id != customer_id:
            continue
        buckets = aged_debt(store, customer_id=account.id, as_of=as_of)
        owed = sum(buckets.values())
        if owed > 0:
            rows.append(
                AgedCustomer(code=account.code, name=account.name, buckets=buckets, owed_cents=owed)
            )
    rows.sort(key=lambda row: (-row.owed_cents, row.code))
    return rows


@group.command("aged")
@click.option(
    "--customer",
    "customer_reference",
    default=None,
    help="Only this customer; every customer by default.",
)
@click.option("--until", "until", default=None, help="Read the book as it stood that day.")
@click.option(
    "--by-customer",
    "by_customer",
    is_flag=True,
    help="One row per account instead of one per band.",
)
@click.pass_obj
def aged(
    context: CliContext,
    customer_reference: str | None,
    until: str | None,
    by_customer: bool,
) -> int:
    """Money owed, split into how late it is."""
    store = context.store()
    customer_id = None
    if customer_reference is not None:
        customer_id = resolve_customer(store, customer_reference).id
    if by_customer:
        return _aged_table_by_customer(
            context, store, parse_day(until) if until else None, customer_id
        )
    totals = aged_debt(
        store,
        customer_id=customer_id,
        as_of=parse_day(until) if until else None,
    )
    buckets = [
        AgeBucket(bucket=bucket, outstanding_cents=cents) for bucket, cents in totals.items()
    ]
    emit_report(
        context,
        buckets,
        ("BUCKET", "OUTSTANDING"),
        lambda bucket: (bucket.bucket, format_money(bucket.outstanding_cents)),
        "nothing is owed",
        totals={"buckets": dict(totals), "outstanding_cents": sum(totals.values())},
    )
    return 0


@group.command("statement")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option(
    "--out",
    "destination",
    default=None,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write the statement to this file instead of the screen.",
)
@click.option("--until", "until", default=None, help="Stop the account at that day, YYYY-MM-DD.")
@click.pass_obj
def show_statement(
    context: CliContext, customer_reference: str, destination: Path | None, until: str | None
) -> int:
    """What a customer was billed, what they paid, and the balance."""
    store = context.store()
    customer = resolve_customer(store, customer_reference)
    page = statement(store, customer.id, as_of=until or store.today().isoformat())
    if destination is not None:
        refuse_an_existing_file(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(page, encoding="utf-8")
        emit_text(context, f"wrote the statement for {customer.code} to {destination}")
        return 0
    emit_text(context, page)
    return 0


@group.command("days-to-pay")
@window_options(365, help_text="Window to read the invoices that were settled.")
@click.pass_obj
def show_days_to_pay(context: CliContext, days: int, until: str | None) -> int:
    """How long the money took to arrive, account by account."""
    report = days_to_pay(context.store(), days=days, until=parse_day(until) if until else None)
    emit_report(
        context,
        report.rows,
        ("CUSTOMER", "NAME", "INVOICES", "DAYS TO PAY", "SLOWEST", "LATE"),
        lambda row: (
            row.customer_code,
            row.name,
            str(row.invoices),
            f"{row.average_days} days",
            f"{row.slowest_days} days",
            f"{row.late_bp / 100:.0f}%",
        ),
        "no invoice was settled in the window",
        totals={
            "customers": len(report.rows),
            "invoices": report.invoices,
            "average_days": report.average_days,
            "since": report.since,
        },
        summary=(
            f"{report.invoices} invoices settled since {report.since},"
            f" {report.average_days} days to pay on average"
        ),
    )
    return 0
