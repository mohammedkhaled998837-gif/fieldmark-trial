"""Writing records out as CSV, so a spreadsheet can read them."""

from __future__ import annotations

import csv
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import Command
from fieldmark.cli.output import emit_text
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.assets import AssetRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.reporting import (
    billing_gaps,
)
from fieldmark.domain.reporting.window import instants, window
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError

WORK_ORDER_COLUMNS = (
    "code",
    "customer_id",
    "site_id",
    "asset_id",
    "contract_id",
    "kind",
    "priority",
    "status",
    "summary",
    "reported_at",
    "response_due_at",
    "resolution_due_at",
)
CUSTOMER_COLUMNS = ("code", "name", "billing_email", "payment_terms_days", "tax_exempt")
ASSET_COLUMNS = (
    "code",
    "name",
    "category",
    "site_id",
    "manufacturer",
    "model",
    "serial_number",
    "criticality",
    "status",
    "warranty_until",
)

PAYMENT_MONTH_COLUMNS = ("month", "payments", "amount_cents", "average_cents")

PAYMENT_COLUMNS = ("received_on", "customer_code", "invoice_number", "amount_cents", "method")
CREDIT_COLUMNS = (
    "number",
    "issued_on",
    "customer_code",
    "invoice_number",
    "amount_cents",
    "tax_cents",
)
REFUND_METHOD_COLUMNS = ("method", "refunds", "amount_cents", "share_bp")

REFUND_COLUMNS = ("paid_on", "customer_code", "invoice_number", "amount_cents", "method", "reason")
INVOICE_COLUMNS = (
    "number",
    "customer_id",
    "issued_on",
    "due_on",
    "status",
    "subtotal_cents",
    "tax_cents",
    "total_cents",
)
CONTRACT_COLUMNS = (
    "code",
    "name",
    "customer_id",
    "coverage",
    "billing_cadence",
    "price_cents",
    "starts_on",
    "ends_on",
    "status",
    "auto_renew",
)

STOCK_COLUMNS = (
    "sku",
    "name",
    "location_code",
    "location_kind",
    "quantity",
    "cost_cents",
    "retail_cents",
)

TURNOVER_COLUMNS = ("sku", "name", "issued", "issued_cents", "on_hand", "tied_cents", "cover_days")


GAP_COLUMNS = ("code", "customer_code", "cadence", "due", "billed", "missing", "oldest_missing")


DESTINATION = click.option(
    "--out",
    "destination",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="File to write. Refused when it is already there, unless --force.",
)

ONE_CUSTOMER = click.option("--customer", default=None, help="One customer, by code.")

LAST_DAYS = click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)


def days_window(default: int, help_text: str) -> Callable[[Command], Command]:
    """A ``--days`` that always has a value, for an export that reads a window."""
    return click.option(
        "--days",
        "days",
        type=click.IntRange(min=1),
        default=default,
        show_default=True,
        help=help_text,
    )


@click.group(name="export")
def group() -> None:
    """Write records out for another program to read."""


def _cell(value: object) -> object:
    """One field as it goes into the file: absent stays empty, zero stays zero.

    ``value or ""`` looked harmless and was not: a tax of zero, a quantity of
    zero and a false flag all became an empty cell, so a spreadsheet read "no
    tax charged" as "nobody said", and a sum over the column skipped the row.
    """
    return "" if value is None else value


def refuse_an_existing_file(destination: Path) -> None:
    """Refuse to write over a file that is already there, unless asked to.

    A command that replaces a file of the same name loses whatever was in it,
    and nothing about the run says so: ``export workorders --out june.csv``
    written twice leaves one file, and the first month is gone. A backup already
    refuses this way, so every path that writes a file asks the same question
    before it opens anything, and the operator who does want to replace a file
    says so once with ``--force`` rather than moving the old one out of the way.
    """
    target = destination.expanduser()
    if target.is_dir():
        raise ValidationError(
            "that is a directory; name the file to write inside it",
            field="out",
            value=str(target),
        )
    if target.exists() and not _overwrite_allowed():
        raise ConflictError(
            f"{destination} already exists; pass --force to replace it, or choose a new name",
            path=str(destination),
        )


def _overwrite_allowed() -> bool:
    """Whether this run was told to replace files that are already there."""
    context = click.get_current_context(silent=True)
    if context is None:
        return False
    root = context.find_root()
    return bool(root.params.get("force"))


def write_rows(destination: Path, columns: Sequence[str], items: Iterable[object]) -> int:
    """Write one row per item, and say how many were written."""
    rows = list(items)
    refuse_an_existing_file(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for item in rows:
            writer.writerow([_cell(getattr(item, column)) for column in columns])
    return len(rows)


@group.command("workorders")
@DESTINATION
@click.option("--open-only", is_flag=True, help="Only jobs that are still open.")
@ONE_CUSTOMER
@click.option("--days", "days", type=click.IntRange(min=1), default=None, help="Last N days.")
@click.pass_obj
def export_workorders(
    context: CliContext,
    destination: Path,
    open_only: bool,
    customer: str | None,
    days: int | None,
) -> int:
    """Write the work orders as CSV, one row each, or one customer's, or one window."""
    store = context.store()
    orders = WorkOrderRepository(store)
    account = resolve_customer(store, customer) if customer else None
    span = None if days is None else window(store, days=days)
    opens, closes = (None, None) if span is None else instants(store, span.start, span.end)
    chosen = [
        order
        for order in (orders.list_open() if open_only else orders.list_all())
        if (account is None or order.customer_id == account.id)
        and (
            opens is None
            or (opens <= order.reported_at and (closes is None or order.reported_at < closes))
        )
    ]
    written = write_rows(destination, WORK_ORDER_COLUMNS, chosen)
    emit_text(context, f"wrote {written} work orders to {destination}")
    return 0


@group.command("customers")
@DESTINATION
@click.pass_obj
def export_customers(context: CliContext, destination: Path) -> int:
    """Write every customer as CSV, one row each."""
    written = write_rows(
        destination, CUSTOMER_COLUMNS, CustomerRepository(context.store()).list_all()
    )
    emit_text(context, f"wrote {written} customers to {destination}")
    return 0


@group.command("assets")
@DESTINATION
@click.pass_obj
def export_assets(context: CliContext, destination: Path) -> int:
    """Write every asset as CSV, one row each."""
    written = write_rows(destination, ASSET_COLUMNS, AssetRepository(context.store()).list_all())
    emit_text(context, f"wrote {written} assets to {destination}")
    return 0


@group.command("gaps")
@DESTINATION
@click.pass_obj
def export_gaps(context: CliContext, destination: Path) -> int:
    """Write the unbilled contract periods as CSV, one contract each."""
    written = write_rows(destination, GAP_COLUMNS, billing_gaps(context.store()).rows)
    emit_text(context, f"wrote {written} contracts to {destination}")
    return 0


OUTLOOK_COLUMNS = ("kind", "reference", "party", "expected_on", "amount_cents")

PARTY_OUTLOOK_COLUMNS = (
    "party",
    "lines",
    "in_cents",
    "out_cents",
    "net_cents",
    "first_on",
    "last_on",
)

CHECK_COLUMNS = ("rule", "reference", "detail")

STOCK_TURN_COLUMNS = (
    "category",
    "parts",
    "moved",
    "dead",
    "issued_cents",
    "tied_cents",
    "turns_bp",
)

SUPPLIER_SCORE_COLUMNS = (
    "code",
    "name",
    "orders",
    "ordered_cents",
    "received_cents",
    "open_orders",
    "arrived",
    "promised_days",
    "average_days",
    "over_days",
    "on_time",
    "on_time_bp",
)

TECHNICIAN_DAYS_COLUMNS = (
    "code",
    "name",
    "days",
    "visits",
    "jobs",
    "minutes",
    "minutes_per_day",
    "visits_per_day",
)

PARTS_PER_JOB_COLUMNS = (
    "code",
    "customer_code",
    "closed_on",
    "parts_cost_cents",
    "parts_charged_cents",
    "billed_cents",
    "parts_share_bp",
    "markup_bp",
)

GIVEN_AWAY_COLUMNS = (
    "code",
    "name",
    "visits",
    "minutes",
    "given_minutes",
    "given_cents",
    "share_bp",
)

JOB_MARGIN_COLUMNS = (
    "code",
    "name",
    "jobs",
    "minutes",
    "labour_value_cents",
    "parts_cost_cents",
    "billed_cents",
    "margin_cents",
    "margin_bp",
)

JOB_MIX_COLUMNS = (
    "kind",
    "priority",
    "jobs",
    "parts_cost_cents",
    "labour_value_cents",
    "billed_cents",
    "margin_cents",
    "average_margin_cents",
)

JOB_MIX_CUSTOMER_COLUMNS = (
    "customer_code",
    "jobs",
    "parts_cost_cents",
    "labour_value_cents",
    "billed_cents",
    "margin_cents",
    "average_margin_cents",
)

CONTRACT_COVER_COLUMNS = (
    "contract_code",
    "customer_code",
    "asset_code",
    "asset_name",
    "criticality",
    "visits",
    "last_visit_on",
)

COVER_COLUMNS = (
    "sku",
    "name",
    "on_hand",
    "issued",
    "cover_days",
    "runs_out_on",
    "tied_cents",
)

QUOTE_AGE_COLUMNS = (
    "number",
    "customer_code",
    "status",
    "raised_on",
    "valid_until",
    "age_days",
    "amount_cents",
)

QUOTE_WIN_COLUMNS = (
    "customer_code",
    "won",
    "lost",
    "open",
    "won_cents",
    "lost_cents",
    "open_cents",
    "won_bp",
)

ACCOUNT_COLUMNS = (
    "code",
    "name",
    "contracts",
    "open_jobs",
    "billed_cents",
    "owed_cents",
    "oldest_due_on",
)

DEBT_BAND_COLUMNS = ("band", "accounts", "owed_cents", "billed_cents", "worst_days")

CALLBACK_COLUMNS = ("code", "name", "jobs", "callbacks", "rate_bp")

CALLBACK_ACCOUNT_COLUMNS = ("code", "name", "jobs", "callbacks", "assets", "rate_bp")

PLAN_COLUMNS = ("code", "due", "done", "open_jobs", "overdue", "adherence_bp")

PLAN_BAND_COLUMNS = ("band", "contracts", "due", "done", "overdue", "adherence_bp")

RETENTION_COLUMNS = (
    "code",
    "name",
    "last_invoice_on",
    "days_since",
    "billed_cents",
    "state",
)

STATE_TOTAL_COLUMNS = ("state", "accounts", "billed_cents", "quietest_days")

SCORECARD_COLUMNS = (
    "code",
    "name",
    "closed",
    "reopened",
    "visits",
    "minutes",
    "billable_minutes",
    "billable_bp",
    "value_cents",
    "per_hour_cents",
    "stuck_bp",
)

PRICE_LIST_COLUMNS = (
    "sku",
    "name",
    "cost_cents",
    "price_cents",
    "margin_cents",
    "margin_bp",
    "on_hand",
)

REORDER_COLUMNS = (
    "sku",
    "name",
    "supplier_code",
    "lead_days",
    "on_hand",
    "reorder_point",
    "consumed",
    "cover_days",
    "suggested",
    "unit_cost_cents",
    "value_cents",
)

LEAD_TIME_COLUMNS = (
    "code",
    "name",
    "promised_days",
    "orders",
    "average_days",
    "worst_days",
    "over_days",
)


from fieldmark.cli import export_money as _export_money  # noqa: E402, F401
from fieldmark.cli import export_reports as _export_reports  # noqa: E402, F401
from fieldmark.cli import export_stock as _export_stock  # noqa: E402, F401
