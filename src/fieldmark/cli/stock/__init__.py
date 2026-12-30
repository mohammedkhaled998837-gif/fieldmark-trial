"""Commands for parts and the shelves they stand on."""

from __future__ import annotations

import click


@click.group(name="stock")
def group() -> None:
    """The catalogue, the places it stands in, and what moves."""


from fieldmark.cli.stock import moves, parts, places  # noqa: E402,F401
