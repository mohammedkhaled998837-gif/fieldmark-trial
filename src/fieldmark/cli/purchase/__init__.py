"""Commands for buying parts from suppliers."""

from __future__ import annotations

import click


@click.group(name="purchase")
def group() -> None:
    """Suppliers, the orders raised on them, and what comes back."""


from fieldmark.cli.purchase import orders, suppliers  # noqa: E402,F401
