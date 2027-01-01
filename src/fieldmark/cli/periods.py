"""Give dated reports and their exports the same desk day and window."""

from __future__ import annotations

from datetime import date

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.options import parse_day
from fieldmark.domain.reporting.as_of import at_close
from fieldmark.domain.reporting.window import Window
from fieldmark.domain.run import month_bounds


def _day_window(names: set[str], name: str | None) -> bool:
    return "days" in names and not names.intersection({"on_date", "as_of"}) and name != "outlook"


def period_options(group: click.Group) -> None:
    for command in group.commands.values():
        if command.name in {"certificates", "warranty"}:
            continue
        if command.name in {"outlook", "job", "parts"}:
            command.params.append(
                click.Option(["--as-of"], help="Read the book at close of YYYY-MM-DD.")
            )
        names = {param.name for param in command.params}
        rolling = "months" in names
        span = _day_window(names, command.name)
        if span or (rolling and command.name != "earned") or command.name == "tax":
            command.params.append(
                click.Option(
                    ["--since"], help="First day, YYYY-MM-DD. Overrides the window length."
                )
            )
        added = (
            span
            or rolling
            or command.name
            in {
                "quote-age",
                "quotes",
                "revisions",
                "price-list",
                "stock",
                "stock-value",
                "gaps",
                "contracts",
                "open-orders",
                "purchase-orders",
                "suppliers",
            }
        ) and not names.intersection({"until", "on_date", "as_of"})
        if added:
            command.params.append(click.Option(["--until"], help="Last day, YYYY-MM-DD."))
        if added or names.intersection({"until", "as_of", "on_date", "month"}):
            _wrap(command, added, rolling)


def _wrap(command: click.Command, added: bool, rolling: bool) -> None:
    callback = command.callback
    if callback is None:
        return

    def dated(**options: object) -> object:
        context: CliContext = click.get_current_context().obj
        until = options.get("until", options.get("as_of", options.get("on_date")))
        if command.name in {"outlook", "job", "parts"}:
            options.pop("as_of")
        if added:
            options.pop("until")
        since = options.pop("since", None)
        if until is None and command.name in {"price-list", "stock", "stock-value", "cover-value"}:
            until = context.store().today()
        if until is not None or since is not None or options.get("month"):
            _close(context, command.name, options, until, since, rolling)
        return callback(**options)

    command.callback = dated


def _first_month(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - months, 12)
    return date(max(1, year), month + 1, 1)


def _close(
    context: CliContext,
    name: str | None,
    options: dict[str, object],
    until: object,
    since: object,
    rolling: bool,
) -> None:
    store = context.store()
    last = parse_day(str(until)) if until is not None else store.today()
    if options.get("month"):
        last = month_bounds(str(options["month"]))[1]
    first = None
    if since is not None:
        first = parse_day(str(since))
        _span(options, Window(first, last))
    elif rolling and name != "earned":
        first = _first_month(last, int(str(options["months"])))
    if name == "margin" and options["days"] is None:
        from fieldmark.errors import ValidationError

        raise ValidationError("--until needs --days or --since for report margin")
    if "days" in options and options["days"] is None:
        options["days"] = last.toordinal()
    at_close(
        store,
        last,
        since=first if "days" not in options else None,
        directory=name in {"retention", "monthly", "statement"},
    )


def _span(options: dict[str, object], period: Window) -> None:
    if "days" in options:
        options["days"] = (period.end - period.start).days + 1
    elif "months" in options:
        options["months"] = (
            (period.end.year - period.start.year) * 12 + period.end.month - period.start.month + 1
        )
