"""The numbers a service manager asks for, kept next to the thing they measure."""

from __future__ import annotations

from fieldmark.db.store import Store


def quote_summary(store: Store) -> dict[str, tuple[int, int]]:
    """How many quotes sit in each state, and what they are worth.

    The two numbers together answer the question a sales manager asks: of the
    work we priced, how much did the customer say yes to.
    """
    from fieldmark.domain.quotes import Quotes

    quotes = Quotes(store)
    summary: dict[str, tuple[int, int]] = {}
    for status in ("draft", "sent", "accepted", "declined"):
        found = quotes.listing(status=status)
        summary[status] = (len(found), sum(quotes.total_cents(quote.id) for quote in found))
    return summary


def quote_conversion(summary: dict[str, tuple[int, int]]) -> float:
    """The share of decided quotes, by value, that the customer accepted."""
    accepted = summary["accepted"][1]
    decided = accepted + summary["declined"][1]
    return 0.0 if decided == 0 else accepted / decided
