"""Commands for quoting work before it is done."""

from __future__ import annotations

from dataclasses import asdict
from typing import cast

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_document, emit_record, emit_table
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import required
from fieldmark.cli.resolve import site as resolve_site
from fieldmark.db.store import Store
from fieldmark.domain.quotes import KINDS, Quote, Quotes
from fieldmark.errors import ValidationError
from fieldmark.money import format_money, parse_cents

QUOTE_HEADERS = ("NUMBER", "STATUS", "VALID UNTIL", "TOTAL", "ID")
LINE_HEADERS = ("KIND", "DESCRIPTION", "QUANTITY", "UNIT PRICE", "AMOUNT")


@click.group(name="quote")
def group() -> None:
    """Quote work, and turn a yes into a job."""


@group.command("raise")
@click.option("--customer", "customer_reference", required=True, help="Customer code or ID.")
@click.option("--site", "site_reference", required=True, help="Site code or ID.")
@click.option("--number", required=True, help="Quote number, unique in the database.")
@click.option(
    "--line",
    "lines",
    multiple=True,
    required=True,
    help="KIND:DESCRIPTION:QUANTITY:PRICE, for example labour:Strip down:2:85.00.",
)
@click.option("--valid-until", default=None, help="Last day the price stands, YYYY-MM-DD.")
@click.option("--note", default=None, help="Anything the customer should know.")
@click.pass_obj
def raise_quote(
    context: CliContext,
    customer_reference: str,
    site_reference: str,
    number: str,
    lines: tuple[str, ...],
    valid_until: str | None,
    note: str | None,
) -> int:
    """Raise a draft quote with one line per --line."""
    store = context.store(write=True)
    customer = resolve_customer(store, customer_reference)
    site = resolve_site(store, customer.id, site_reference)
    prepared: list[tuple[str, str, int, int]] = []
    for line in lines:
        prepared.append(_quote_line(line))
    quote = Quotes(store).raise_quote(
        number=number,
        customer_id=customer.id,
        site_id=site.id,
        lines=prepared,
        valid_until=valid_until,
        note=note,
    )
    total = Quotes(store).total_cents(quote.id)
    emit_record(
        context, data=asdict(quote), sentence=f"raised {quote.number} for {format_money(total)}"
    )
    return 0


@group.command("list")
@click.option(
    "--status", default=None, type=click.Choice(("draft", "sent", "accepted", "declined"))
)
@click.pass_obj
def list_quotes(context: CliContext, status: str | None) -> int:
    """List the quotes, with what each is worth."""
    store = context.store()
    quotes = Quotes(store)
    found = quotes.listing(status=status)
    emit_table(
        context,
        found,
        QUOTE_HEADERS,
        lambda quote: (
            quote.number,
            quote.status,
            quote.valid_until or "-",
            format_money(quotes.total_cents(quote.id)),
            quote.id,
        ),
        "no quotes yet",
        records_as_dict=True,
    )
    return 0


@group.command("show")
@click.argument("number")
@click.pass_obj
def show(context: CliContext, number: str) -> int:
    """Show one quote with its lines."""
    store = context.store()
    quotes = Quotes(store)
    found = _by_number(store, number)
    lines = quotes.lines(found.id)
    emit_document(
        context,
        found,
        f"{found.number} {found.status}",
        lines,
        LINE_HEADERS,
        lambda line: (
            line.kind,
            line.description,
            str(line.quantity),
            format_money(line.unit_price_cents),
            format_money(line.amount_cents),
        ),
        format_money(quotes.total_cents(found.id)),
        "this quote has no lines",
    )
    return 0


def _by_number(store: Store, number: str) -> Quote:
    """Find a quote by the number the trade reads out, or say there is none."""
    return cast(Quote, required(Quotes(store).find(number), kind="quote", reference=number))


@group.command("send")
@click.argument("number")
@click.pass_obj
def send(context: CliContext, number: str) -> int:
    """Mark the quote as given to the customer."""
    store = context.store(write=True)
    quote = Quotes(store).send(_by_number(store, number).id)
    emit_record(context, data=asdict(quote), sentence=f"{quote.number} is now {quote.status}")
    return 0


@group.command("accept")
@click.argument("number")
@click.option("--work-order", "code", required=True, help="Code for the job the yes authorises.")
@click.pass_obj
def accept(context: CliContext, number: str, code: str) -> int:
    """Record a yes, and open the draft job it authorises."""
    store = context.store(write=True)
    quote, order = Quotes(store).accept(_by_number(store, number).id, code=code)
    emit_record(
        context,
        data={"quote": quote.number, "status": quote.status, "work_order": order.code},
        sentence=f"{quote.number} accepted; {order.code} is drafted",
    )
    return 0


@group.command("decline")
@click.argument("number")
@click.option("--reason", required=True, help="Why the customer said no.")
@click.pass_obj
def decline(context: CliContext, number: str, reason: str) -> int:
    """Record that the customer said no."""
    store = context.store(write=True)
    quote = Quotes(store).decline(_by_number(store, number).id, reason=reason)
    emit_record(context, data=asdict(quote), sentence=f"{quote.number} is now {quote.status}")
    return 0


@group.command("withdraw")
@click.argument("number")
@click.pass_obj
def withdraw(context: CliContext, number: str) -> int:
    """Close a quote whose price lapsed, so the pipeline stops counting it."""
    store = context.store(write=True)
    quote = Quotes(store).withdraw(_by_number(store, number).id)
    emit_record(context, data=asdict(quote), sentence=f"{quote.number} is now {quote.status}")
    return 0


_ = KINDS


@group.command("revise")
@click.argument("reference")
@click.option("--number", required=True, help="Number for the new quote.")
@click.option("--valid-until", default=None, help="Expiry date for the new quote, YYYY-MM-DD.")
@click.pass_obj
def revise(context: CliContext, reference: str, number: str, valid_until: str | None) -> int:
    """Raise a revised draft that carries the lines of an earlier quote."""
    store = context.store(write=True)
    earlier = Quotes(store).find(reference) or Quotes(store).get(reference)
    revised = Quotes(store).revise(earlier.id, number=number, valid_until=valid_until)
    sentence = f"{revised.number} revises {earlier.number} and is still a draft"
    emit_record(context, data=asdict(revised), sentence=sentence)
    return 0


def _quote_line(text: str) -> tuple[str, str, int, int]:
    """One ``KIND:DESCRIPTION:QUANTITY:PRICE`` line, or a refusal that says how.

    Splitting a mistyped line on its own raises a ValueError that reaches the
    operator as a traceback, so the shape is checked before anything is read.
    """
    parts = text.split(":", 3)
    if len(parts) != 4:
        raise ValidationError(
            "a line is written KIND:DESCRIPTION:QUANTITY:PRICE", field="line", value=text
        )
    kind, description, quantity, price = parts
    try:
        count = int(quantity)
    except ValueError as error:
        raise ValidationError(
            "the quantity in a line is a whole number", field="line", value=text
        ) from error
    return kind, description, count, parse_cents(price, field="price")
