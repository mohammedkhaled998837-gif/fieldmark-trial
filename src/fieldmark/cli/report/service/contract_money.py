"""What each agreement billed, what its work cost, and what it left behind.

The money side of one agreement, read beside the promise side next door: what
the fee bought, what the visits and the parts cost, and how much of the fee has
been served without a bill behind it.
"""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.cli.report import group
from fieldmark.cli.report.helpers import day, window_options
from fieldmark.domain.reporting.contract_margin import contract_margins
from fieldmark.domain.reporting.contract_parts import contract_parts
from fieldmark.domain.reporting.contract_unbilled import contract_unbilled
from fieldmark.domain.reporting.visit_gap import visit_gaps
from fieldmark.domain.reporting.window import window
from fieldmark.money import format_money


@group.command("visit-gap")
@window_options(365, help_text="Window to read the visits and the gaps between them.")
@click.pass_obj
def show_visit_gap(context: CliContext, days: int, until: str | None) -> int:
    """How long each contract went between visits, the quietest first."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = visit_gaps(store, window=span)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "VISITS", "LAST VISIT", "QUIET DAYS", "AVERAGE GAP", "LONGEST"),
        lambda row: (
            row.code,
            row.customer_code,
            str(row.visits),
            row.last_visit,
            str(row.quiet_days),
            str(row.average_gap_days),
            str(row.longest_gap_days),
        ),
        "no contract was visited in the window",
        totals={
            "contracts": len(report.rows),
            "visits": report.visits,
            "since": report.since,
        },
        summary=(
            f"{report.visits} visits across {len(report.rows)} contracts since {report.since}"
        ),
    )
    return 0


@group.command("contract-unbilled")
@click.option("--as-of", "as_of", default=None, help="Count the served days up to that day.")
@click.pass_obj
def show_contract_unbilled(context: CliContext, as_of: str | None) -> int:
    """The contract fee already served and never billed, the dearest first."""
    store = context.store()
    report = contract_unbilled(store, as_of=day(store, as_of) if as_of else None)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "SERVED", "UNBILLED", "VALUE", "FIRST UNBILLED"),
        lambda row: (
            row.code,
            row.customer_code,
            str(row.served),
            str(row.unbilled),
            format_money(row.value_cents),
            row.first_unbilled,
        ),
        "no contract has fee waiting to be billed",
        totals={
            "contracts": len(report.rows),
            "periods": report.periods,
            "value_cents": report.value_cents,
            "as_of": report.as_of,
        },
        summary=(
            f"{format_money(report.value_cents)} of contract fee is served and unbilled"
            f" as of {report.as_of}"
        ),
    )
    return 0


@group.command("contract-margin")
@window_options(365, help_text="How far back to take the bills and the work under each contract.")
@click.pass_obj
def show_contract_margin(context: CliContext, days: int, until: str | None) -> int:
    """What each contract billed, what its work cost, and what was left."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = contract_margins(store, window=span)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "JOBS", "BILLED", "LABOUR", "PARTS", "MARGIN", "MARGIN %"),
        lambda row: (
            row.code,
            row.customer_code,
            str(row.jobs),
            format_money(row.billed_cents),
            format_money(row.labour_cost_cents),
            format_money(row.parts_cost_cents),
            format_money(row.margin_cents),
            f"{row.margin_bp / 100:.1f}%",
        ),
        "no contract billed or cost anything in the window",
        totals={
            "contracts": len(report.rows),
            "billed_cents": report.billed_cents,
            "cost_cents": report.cost_cents,
            "margin_cents": report.margin_cents,
            "margin_bp": report.margin_bp,
            "since": report.since,
            "until": report.until,
        },
        summary=(
            f"{len(report.rows)} contracts billed {format_money(report.billed_cents)}"
            f" and kept {format_money(report.margin_cents)}"
            f" ({report.margin_bp / 100:.1f}%) since {report.since}"
        ),
    )
    return 0


@group.command("contract-parts")
@window_options(365, help_text="How far back to take the parts fitted and the parts billed.")
@click.pass_obj
def show_contract_parts(context: CliContext, days: int, until: str | None) -> int:
    """What the parts under each contract cost, what they were billed at, and the gap."""
    store = context.store()
    span = window(store, days=days, until=day(store, until) if until else None)
    report = contract_parts(store, window=span)
    emit_report(
        context,
        report.rows,
        ("CONTRACT", "CUSTOMER", "UNITS", "COST", "CHARGED", "MARKUP", "MARKUP %"),
        lambda row: (
            row.code,
            row.customer_code,
            str(row.units),
            format_money(row.cost_cents),
            format_money(row.charged_cents),
            format_money(row.markup_cents),
            f"{row.markup_bp / 100:.1f}%",
        ),
        "no contract fitted or billed parts in the window",
        totals={
            "contracts": len(report.rows),
            "cost_cents": report.cost_cents,
            "charged_cents": report.charged_cents,
            "markup_cents": report.markup_cents,
            "markup_bp": report.markup_bp,
            "since": report.since,
            "until": report.until,
        },
        summary=(
            f"{len(report.rows)} contracts fitted {format_money(report.cost_cents)} of parts"
            f" and billed {format_money(report.charged_cents)}"
            f" ({report.markup_bp / 100:.1f}% markup) since {report.since}"
        ),
    )
    return 0
