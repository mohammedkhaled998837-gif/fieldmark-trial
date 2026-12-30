"""Commands for service contracts."""

from __future__ import annotations

import click


@click.group(name="contract")
def group() -> None:
    """Manage the agreements that pay for the work."""


from fieldmark.cli.contract import coverage, lifecycle, terms  # noqa: E402,F401
