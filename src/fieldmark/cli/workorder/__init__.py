"""Commands for work orders, split by the question they answer."""

from __future__ import annotations

import click


@click.group(name="workorder")
def group() -> None:
    """Open a job, move it through its states, and put hours on it."""


from fieldmark.cli.workorder import jobs, labour, lifecycle  # noqa: E402,F401
