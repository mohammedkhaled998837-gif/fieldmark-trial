"""Writing the money out as CSV: the invoices, the payments and what was lost."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.export import (
    CREDIT_COLUMNS,
    DESTINATION,
    INVOICE_COLUMNS,
    PAYMENT_COLUMNS,
    PAYMENT_MONTH_COLUMNS,
    REFUND_COLUMNS,
    REFUND_METHOD_COLUMNS,
    group,
    write_rows,
)
from fieldmark.cli.output import emit_text
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.domain.billing import BillingService
from fieldmark.domain.purchasing import Purchasing
from fieldmark.domain.reporting import (
    credit_notes,
    jobs_at_a_loss,
    open_orders,
    orders_by_supplier,
    payments,
    payments_by_month,
    refunds,
    refunds_by_method,
    shrinkage,
    unbilled_jobs,
)
from fieldmark.domain.reporting.window import window


@group.command("invoices")
@DESTINATION
@click.option("--customer", default=None, help="One customer, by code.")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.pass_obj
def export_invoices(
    context: CliContext, destination: Path, customer: str | None, days: int | None
) -> int:
    """Write the invoices as CSV, one row each, or one customer's, or one window."""
    store = context.store()
    account = resolve_customer(store, customer) if customer else None
    span = None if days is None else window(store, days=days)
    chosen: list[object] = []
    if span is None:
        chosen.extend(
            invoice
            for invoice in BillingService(store).list_all()
            if account is None or invoice.customer_id == account.id
        )
    else:
        owner = account.id if account else None
        rows = store.query_all(
            """WITH postings AS (
            SELECT id,issued_on,event,NULL AS due,subtotal_cents,tax_cents,0 AS seq
            FROM charges WHERE event!='correction'
            UNION ALL SELECT invoice_id,issued_on,'correction',due_on,amount_cents,tax_cents,id
            FROM corrections WHERE amount_cents!=0 OR tax_cents!=0)
            SELECT i.number,i.customer_id,p.issued_on,coalesce(p.due,i.due_on) AS due_on,
            CASE p.event WHEN 'issue' THEN 'issued' ELSE p.event END AS status,
            p.subtotal_cents,p.tax_cents,p.subtotal_cents+p.tax_cents AS total_cents
            FROM postings p JOIN invoices i ON i.id=p.id WHERE p.issued_on BETWEEN ? AND ?
            AND (? IS NULL OR i.customer_id=?) ORDER BY p.issued_on,i.number,p.seq""",
            (span.since, span.until, owner, owner),
        )
        chosen.extend(SimpleNamespace(**{c: row.text(c) for c in INVOICE_COLUMNS}) for row in rows)
    written = write_rows(destination, INVOICE_COLUMNS, chosen)
    emit_text(context, f"wrote {written} invoices to {destination}")
    return 0


@group.command("payments")
@DESTINATION
@click.option("--customer", default=None, help="One customer, by code.")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option(
    "--by-month", "by_month", is_flag=True, help="Write the months rather than the payments."
)
@click.pass_obj
def export_payments(
    context: CliContext,
    destination: Path,
    customer: str | None,
    days: int | None,
    by_month: bool,
) -> int:
    """Write the payments as CSV, one row each, or one customer's, or one window."""
    store = context.store()
    account = resolve_customer(store, customer) if customer else None
    span = None if days is None else window(store, days=days)
    if by_month:
        months = payments_by_month(
            payments(store, window=span, customer_id=None if account is None else account.id)
        )
        written = write_rows(destination, PAYMENT_MONTH_COLUMNS, months)
        emit_text(context, f"wrote {written} months to {destination}")
        return 0
    written = write_rows(
        destination,
        PAYMENT_COLUMNS,
        payments(store, window=span, customer_id=None if account is None else account.id).rows,
    )
    emit_text(context, f"wrote {written} payments to {destination}")
    return 0


@group.command("credits")
@DESTINATION
@click.option("--customer", default=None, help="One customer, by code.")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.pass_obj
def export_credits(
    context: CliContext, destination: Path, customer: str | None, days: int | None
) -> int:
    """Write the credit notes as CSV, one row each, or one customer's, or one window."""
    store = context.store()
    account = resolve_customer(store, customer) if customer else None
    span = None if days is None else window(store, days=days)
    written = write_rows(
        destination,
        CREDIT_COLUMNS,
        credit_notes(store, window=span, customer_id=None if account is None else account.id).rows,
    )
    emit_text(context, f"wrote {written} credit notes to {destination}")
    return 0


@group.command("refunds")
@DESTINATION
@click.option("--customer", default=None, help="One customer, by code.")
@click.option(
    "--days", "days", type=click.IntRange(min=1), default=None, help="Only the last N days."
)
@click.option(
    "--by-method", "by_method", is_flag=True, help="Write the ways back rather than the refunds."
)
@click.pass_obj
def export_refunds(
    context: CliContext,
    destination: Path,
    customer: str | None,
    days: int | None,
    by_method: bool,
) -> int:
    """Write the refunds as CSV, one row each, or one customer's."""
    store = context.store()
    account = resolve_customer(store, customer) if customer else None
    span = None if days is None else window(store, days=days)
    if by_method:
        ways = refunds_by_method(
            refunds(store, window=span, customer_id=None if account is None else account.id)
        )
        written = write_rows(destination, REFUND_METHOD_COLUMNS, ways)
        emit_text(context, f"wrote {written} methods to {destination}")
        return 0
    written = write_rows(
        destination,
        REFUND_COLUMNS,
        refunds(
            store,
            window=span,
            customer_id=None if account is None else account.id,
        ).rows,
    )
    emit_text(context, f"wrote {written} refunds to {destination}")
    return 0


SUPPLIER_COLUMNS = ("code", "name", "email", "lead_days")
SUPPLIER_ORDERS_COLUMNS = (
    "supplier_code",
    "supplier_name",
    "orders",
    "late",
    "worst_days_late",
    "value_cents",
)

ORDER_COLUMNS = (
    "number",
    "supplier_id",
    "status",
    "ordered_on",
    "received_on",
    "note",
)


@group.command("suppliers")
@DESTINATION
@click.pass_obj
def export_suppliers(context: CliContext, destination: Path) -> int:
    """Write every supplier as CSV, one row each."""
    written = write_rows(destination, SUPPLIER_COLUMNS, Purchasing(context.store()).suppliers())
    emit_text(context, f"wrote {written} suppliers to {destination}")
    return 0


@group.command("purchase-orders")
@DESTINATION
@click.option(
    "--status",
    default=None,
    type=click.Choice(("draft", "ordered", "received", "cancelled")),
    help="Only orders in this state.",
)
@click.pass_obj
def export_purchase_orders(context: CliContext, destination: Path, status: str | None) -> int:
    """Write the purchase orders as CSV, one row each, or one state of them."""
    written = write_rows(
        destination, ORDER_COLUMNS, Purchasing(context.store()).orders(status=status)
    )
    emit_text(context, f"wrote {written} purchase orders to {destination}")
    return 0


OPEN_ORDER_COLUMNS = (
    "number",
    "supplier_code",
    "status",
    "ordered_on",
    "expected_on",
    "days_late",
    "value_cents",
)


@group.command("open-orders")
@DESTINATION
@click.option(
    "--by-supplier",
    "by_supplier",
    is_flag=True,
    help="Write the suppliers rather than the orders.",
)
@click.pass_obj
def export_open_orders(context: CliContext, destination: Path, by_supplier: bool) -> int:
    """Write what is still on order, with the day it was due and how late it is."""
    listing = open_orders(context.store())
    if by_supplier:
        suppliers = orders_by_supplier(listing)
        written = write_rows(destination, SUPPLIER_ORDERS_COLUMNS, suppliers)
        emit_text(context, f"wrote {written} suppliers to {destination}")
        return 0
    written = write_rows(destination, OPEN_ORDER_COLUMNS, listing.rows)
    emit_text(context, f"wrote {written} open orders to {destination}")
    return 0


LOSS_COLUMNS = (
    "code",
    "customer_code",
    "closed_on",
    "billed_cents",
    "parts_cost_cents",
    "loss_cents",
)

WRITE_OFF_COLUMNS = ("recorded_on", "sku", "location_code", "quantity", "cost_cents", "reason")


@group.command("losses")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to look.",
)
@click.pass_obj
def export_losses(context: CliContext, destination: Path, days: int) -> int:
    """Write the jobs that lost money as CSV, one row each."""
    store = context.store()
    report = jobs_at_a_loss(store, window=window(store, days=days))
    written = write_rows(destination, LOSS_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} losing jobs to {destination}")
    return 0


@group.command("write-offs")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to count.",
)
@click.pass_obj
def export_write_offs(context: CliContext, destination: Path, days: int) -> int:
    """Write what went missing off the shelves as CSV, one row each."""
    store = context.store()
    report = shrinkage(store, window=window(store, days=days))
    written = write_rows(destination, WRITE_OFF_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} write-offs to {destination}")
    return 0


UNBILLED_COLUMNS = ("code", "customer_code", "closed_on", "labour_value_cents", "parts_cost_cents")


@group.command("unbilled")
@DESTINATION
@click.option(
    "--days",
    "days",
    type=click.IntRange(min=1),
    default=90,
    show_default=True,
    help="How far back to look.",
)
@click.pass_obj
def export_unbilled(context: CliContext, destination: Path, days: int) -> int:
    """Write the closed jobs nobody invoiced as CSV, one row each."""
    store = context.store()
    report = unbilled_jobs(store, window=window(store, days=days))
    written = write_rows(destination, UNBILLED_COLUMNS, report.rows)
    emit_text(context, f"wrote {written} unbilled jobs to {destination}")
    return 0
