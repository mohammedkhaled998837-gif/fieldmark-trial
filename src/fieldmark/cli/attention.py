"""One screen for everything that falls due."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_table
from fieldmark.domain.attention import Attention

HEADERS = ("KIND", "REFERENCE", "DUE", "DAYS", "DETAIL")


@click.command(name="attention")
@click.option(
    "--within-days",
    type=int,
    default=7,
    show_default=True,
    help="How far ahead to look for promises, visits and contract ends.",
)
@click.pass_obj
def command(context: CliContext, within_days: int) -> int:
    """Everything that needs a person in the next few days, soonest first."""
    items = Attention(context.store()).list(within_days=within_days)
    emit_table(
        context,
        items,
        HEADERS,
        lambda item: (
            item.kind,
            item.reference,
            item.due_on,
            str(item.days_left),
            item.detail,
        ),
        "nothing falls due in that window",
    )
    return 0
