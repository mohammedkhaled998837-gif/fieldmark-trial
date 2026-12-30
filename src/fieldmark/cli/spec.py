"""Building a family of commands from one table.

A group of commands that differ only in which move they run, whether they take
a reason, and the sentence they print does not need a function each. Writing
them once as rows keeps the family in one place, so a new member is a row
rather than another copy of the same decorators.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import click

from fieldmark.cli.context import CliContext


@dataclass(frozen=True)
class Move:
    """One command in a family that runs a named move on a record."""

    name: str
    help: str
    needs_reason: bool = False
    takes_customer: bool = True

    def build(self, run: Callable[..., int]) -> click.Command:
        """Turn the row into a click command that calls ``run``."""

        def callback(context: CliContext, /, **values: str) -> int:
            return run(context, self.name, **values)

        parameters: list[click.Parameter] = []
        if self.takes_customer:
            parameters.append(
                click.Option(
                    ["--customer", "customer_reference"],
                    required=True,
                    help="Customer code or ID.",
                )
            )
        parameters.append(click.Argument(["reference"]))
        if self.needs_reason:
            parameters.append(
                click.Option(["--reason"], required=True, help="Why the contract moved.")
            )
        return click.Command(
            name=self.name,
            callback=click.pass_obj(callback),
            params=parameters,
            help=self.help,
        )
