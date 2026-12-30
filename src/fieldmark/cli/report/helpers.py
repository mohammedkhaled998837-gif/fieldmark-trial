"""Small pieces two report modules both need."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import TypeVar

import click

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.errors import ValidationError

Report = TypeVar("Report")
F = TypeVar("F")


def parse_day(text: str) -> date:
    """A day written as YYYY-MM-DD, refused in the same words wherever it is read."""
    try:
        return date.fromisoformat(text)
    except ValueError as error:
        raise ValidationError("a day is written as YYYY-MM-DD", field="on", value=text) from error


def day(store: Store, on_date: str | None) -> date:
    """The day the report is about, defaulting to the store's own clock."""
    if on_date is None:
        return local_day(store.clock.now(), store.zone)
    return parse_day(on_date)


def minutes(total: int) -> str:
    """Minutes as hours and minutes, which is how a day is spoken about."""
    return f"{total // 60}h{total % 60:02d}"


def window_options(
    default_days: int = 365, *, help_text: str = "Window to count."
) -> Callable[[Callable[..., int]], Callable[..., int]]:
    """The two options every time-boxed report takes, applied as one decorator."""

    def apply(function: Callable[..., int]) -> Callable[..., int]:
        with_until = click.option(
            "--until", "until", default=None, help="Last day in the window, YYYY-MM-DD."
        )(function)
        return click.option(
            "--days",
            type=click.IntRange(min=1),
            default=default_days,
            show_default=True,
            help=help_text,
        )(with_until)

    return apply


def windowed(
    store: Store,
    *,
    days: int,
    until: str | None,
    build: Callable[..., Report],
) -> Report:
    """Run a time-boxed report, turning a bad window into a usage error.

    Every report in this package asks for the same two options and fails the
    same way when the window makes no sense, so the boundary is written once.
    """
    try:
        return build(store, days=days, until=day(store, until) if until else None)
    except ValueError as error:
        raise ValidationError(str(error), field="days", value=days) from error


def dated(
    store: Store,
    *,
    days: int,
    as_of: str | None,
    build: Callable[..., Report],
) -> Report:
    """Run a report measured from a day, turning a bad input into a usage error."""
    try:
        return build(store, days=days, as_of=day(store, as_of) if as_of else None)
    except ValueError as error:
        raise ValidationError(str(error), field="days", value=days) from error
