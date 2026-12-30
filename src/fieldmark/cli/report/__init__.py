"""Commands that answer the questions a service manager asks each month."""

from __future__ import annotations

import click


@click.group(name="report")
def group() -> None:
    """Report on the promises the book carries."""


# Each module hangs its own commands on the group above.
from fieldmark.cli.report import (  # noqa: E402, F401
    accounts,
    backlog,
    board,
    books,
    callbacks,
    certificates,
    cover,
    coverage,
    effort,
    fixes,
    plan,
    promises,
    quote_track,
    renewals_page,
    revisions,
    service,
    shape,
    team,
    variance,
    warranty,
    work_shape,
)
from fieldmark.cli.report.books import stock  # noqa: E402, F401
