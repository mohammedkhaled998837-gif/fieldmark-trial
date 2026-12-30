"""One command for finding a record by what it was about."""

from __future__ import annotations

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_report
from fieldmark.domain.search import find
from fieldmark.errors import ValidationError


@click.command(name="find")
@click.argument("query")
@click.option("--limit", type=int, default=50, show_default=True, help="Most matches to show.")
@click.pass_obj
def command(context: CliContext, query: str, limit: int) -> int:
    """Find accounts, places, equipment, jobs and quotes by what they say."""
    try:
        result = find(context.store(), query, limit=limit)
    except ValueError as error:
        raise ValidationError(str(error), field="limit", value=limit) from error
    summary = ", ".join(f"{kind} {count}" for kind, count in result.kinds.items())
    emit_report(
        context,
        result.matches,
        ("KIND", "REFERENCE", "ABOUT", "WHAT IT SAYS"),
        lambda match: (match.kind, match.reference, match.about, match.label),
        f"nothing matching {result.query}",
        totals={"matches": len(result.matches), "kinds": dict(result.kinds)},
        summary=f"{len(result.matches)} matches for {result.query}"
        + (f": {summary}" if summary else ""),
    )
    return 0
