"""Option declarations several command groups share.

Each helper returns the decorator a command would otherwise have written
inline, so the destination name, the required flag and the help text are
declared once and cannot drift between groups.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from typing import TypeVar

import click

from fieldmark.clock import parse_instant
from fieldmark.domain.validation import check_iso_date
from fieldmark.errors import ValidationError

Command = TypeVar("Command", bound=Callable[..., object])


def customer_option() -> Callable[[Command], Command]:
    """A required ``--customer`` that accepts an id or a code."""
    return click.option(
        "--customer", "customer_reference", required=True, help="Customer id or code."
    )


def site_option() -> Callable[[Command], Command]:
    """A required ``--site`` that accepts an id or a code."""
    return click.option("--site", "site_reference", required=True, help="Site id or code.")


def parse_day(text: str, *, field: str = "day") -> date:
    """A day typed on the command line, or a refusal that names the field.

    A bare ``date.fromisoformat`` lets a mistyped day out as a ValueError, which
    reaches the operator as a traceback. Every command that takes a day reads it
    here, so a bad one is an answer like any other bad input.
    """
    try:
        check_iso_date(text, field=field)
        return date.fromisoformat(text)
    except (ValueError, ValidationError) as error:
        raise ValidationError("a day is written as YYYY-MM-DD", field=field, value=text) from error


def parse_moment(text: str, *, field: str = "at") -> datetime:
    """An instant typed on the command line, or a refusal that names the field."""
    try:
        parse_day(text[:10], field=field)
        return parse_instant(text)
    except ValueError as error:
        raise ValidationError(
            "an instant is written YYYY-MM-DDTHH:MM:SSZ", field=field, value=text
        ) from error
