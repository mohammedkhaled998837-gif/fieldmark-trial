"""Quoting work: priced lines, a date it stands until, and the yes that opens a job."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fieldmark.domain.quotes import Quotes
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError


@pytest.fixture
def quotes(store) -> Quotes:
    return Quotes(store)


def _raise(quotes: Quotes, account, site, *, number: str = "Q-1") -> str:
    quote = quotes.raise_quote(
        number=number,
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Strip down and rebuild", 2, 8_500), ("parts", "Bearing", 1, 4_200)],
        valid_until="2026-04-01",
    )
    return quote.id


def test_a_quote_adds_up_its_lines(quotes: Quotes, account, site) -> None:
    quote_id = _raise(quotes, account, site)
    assert quotes.total_cents(quote_id) == 21_200
    assert [line.kind for line in quotes.lines(quote_id)] == ["labour", "parts"]


def test_a_quote_needs_lines(quotes: Quotes, account, site) -> None:
    with pytest.raises(ValidationError):
        quotes.raise_quote(number="Q-2", customer_id=account.id, site_id=site.id, lines=[])


def test_a_quote_line_cannot_be_priced_at_nothing(quotes: Quotes, account, site) -> None:
    """A free giveaway is a note, not a price: a zero line counts as won work worth nothing."""
    with pytest.raises(ValidationError):
        quotes.raise_quote(
            number="Q-FREE",
            customer_id=account.id,
            site_id=site.id,
            lines=[("labour", "Goodwill visit", 1, 0)],
        )


def test_a_quote_cannot_repeat_a_number(quotes: Quotes, account, site) -> None:
    _raise(quotes, account, site)
    with pytest.raises(ConflictError):
        _raise(quotes, account, site)


def test_accepting_a_quote_opens_a_draft_job(quotes: Quotes, account, site, store) -> None:
    quote_id = _raise(quotes, account, site)
    accepted, order = quotes.accept(quote_id, code="WO-Q1")
    assert accepted.status == "accepted"
    assert accepted.work_order_id == order.id
    assert order.status == "draft"
    assert WorkOrderRepository(store).get(order.id).code == "WO-Q1"


def test_a_declined_quote_cannot_be_accepted(quotes: Quotes, account, site) -> None:
    quote_id = _raise(quotes, account, site)
    quotes.decline(quote_id, reason="too expensive")
    with pytest.raises(ConflictError):
        quotes.accept(quote_id, code="WO-Q2")


def test_a_quote_can_be_sent_then_accepted(quotes: Quotes, account, site) -> None:
    quote_id = _raise(quotes, account, site)
    assert quotes.send(quote_id).status == "sent"
    accepted, _order = quotes.accept(quote_id, code="WO-Q3")
    assert accepted.status == "accepted"


def test_an_unknown_quote_is_reported(quotes: Quotes) -> None:
    assert quotes.find("Q-404") is None
    with pytest.raises(NotFoundError):
        quotes.get("quo_missing")


def test_quotes_can_be_listed_by_status(quotes: Quotes, account, site) -> None:
    _raise(quotes, account, site, number="Q-10")
    assert [quote.number for quote in quotes.listing(status="draft")] == ["Q-10"]
    assert quotes.listing(status="accepted") == []


def test_an_accepted_quote_can_be_billed(quotes: Quotes, account, site, store) -> None:
    from fieldmark.domain.billing import BillingService

    quote_id = _raise(quotes, account, site)
    quotes.accept(quote_id, code="WO-B1")
    invoice = BillingService(store).invoice_quote(quote_id, number="INV-Q1")
    assert invoice.total_cents == 21_200
    assert [line.kind for line in BillingService(store).lines(invoice.id)] == ["labour", "parts"]


def test_a_quote_that_was_not_accepted_cannot_be_billed(
    quotes: Quotes, account, site, store
) -> None:
    from fieldmark.domain.billing import BillingService

    quote_id = _raise(quotes, account, site)
    with pytest.raises(ConflictError):
        BillingService(store).invoice_quote(quote_id, number="INV-Q2")


def test_a_revision_carries_the_lines_and_the_link(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes

    quotes = Quotes(store)
    first = quotes.raise_quote(
        number="Q-900",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Two hours", 2, 8_500)],
        valid_until="2026-04-01",
    )
    revised = quotes.revise(first.id, number="Q-901")
    assert revised.supersedes_id == first.id
    assert revised.status == "draft"
    assert revised.valid_until == "2026-04-01"
    assert quotes.total_cents(revised.id) == quotes.total_cents(first.id)
    assert len(quotes.lines(revised.id)) == 1
    assert quotes.get(first.id).status == "draft"


def test_an_accepted_quote_cannot_be_revised(store, account, site) -> None:
    import pytest

    from fieldmark.domain.quotes import Quotes
    from fieldmark.errors import ConflictError

    quotes = Quotes(store)
    first = quotes.raise_quote(
        number="Q-902",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Two hours", 2, 8_500)],
    )
    quotes.send(first.id)
    quotes.accept(first.id, code="WO-902")
    with pytest.raises(ConflictError):
        quotes.revise(first.id, number="Q-903")


def test_a_quote_whose_price_lapsed_cannot_be_sent(quotes: Quotes, account, site, store) -> None:
    """A quote handed over after its price stopped standing cannot be accepted."""
    quote = quotes.raise_quote(
        number="Q-OLD",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
        valid_until="2026-03-02",
    )
    store.clock.advance(timedelta(days=1))
    with pytest.raises(ConflictError):
        quotes.send(quote.id)


def test_a_lapsed_quote_can_be_closed_out_of_the_pipeline(
    quotes: Quotes, account, site, store
) -> None:
    """An unanswered quote whose price lapsed sat open for ever."""
    quote = quotes.raise_quote(
        number="Q-LAPSE",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
        valid_until="2026-03-02",
    )
    store.clock.advance(timedelta(days=1))
    closed = quotes.withdraw(quote.id)
    assert closed.status == "declined"


def test_a_quote_whose_price_stands_is_declined_not_withdrawn(
    quotes: Quotes, account, site
) -> None:
    quote = quotes.raise_quote(
        number="Q-LIVE",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
        valid_until="2099-01-01",
    )
    with pytest.raises(ConflictError):
        quotes.withdraw(quote.id)
    open_ended = quotes.raise_quote(
        number="Q-OPEN",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    with pytest.raises(ConflictError):
        quotes.withdraw(open_ended.id)


def test_a_revision_cannot_be_priced_for_a_day_already_gone(quotes: Quotes, account, site) -> None:
    """A revision is a new price, and it cannot be lapsed on the day it is written."""
    quote = quotes.raise_quote(
        number="Q-REV1",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    with pytest.raises(ValidationError):
        quotes.revise(quote.id, number="Q-REV2", valid_until="2026-02-01")
    revised = quotes.revise(quote.id, number="Q-REV3", valid_until="2099-01-01")
    assert revised.supersedes_id == quote.id


def test_a_quote_with_no_lines_cannot_be_sent(store, account, site) -> None:
    """A quote with nothing on it asks for nothing and cannot be decided on."""
    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-EMPTY",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "two hours", 2, 8_500)],
    )
    store.execute("DELETE FROM quote_lines WHERE quote_id = ?", (quote.id,))
    with pytest.raises(ConflictError):
        quotes.send(quote.id)
    assert quotes.get(quote.id).status == "draft"


def test_a_quote_with_a_line_still_goes_out(store, account, site) -> None:
    """The refusal is about the empty quote, not about sending."""
    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-ONE",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "two hours", 2, 8_500)],
        valid_until="2026-12-31",
    )
    assert quotes.send(quote.id).status == "sent"


def test_the_lapse_day_is_read_the_same_way_by_every_path(store, account, site) -> None:
    """Sending, accepting and withdrawing agree on the day the price stops standing."""
    from fieldmark.domain.quotes import Quotes

    quotes = Quotes(store)
    today = store.clock.now().date().isoformat()
    live = quotes.raise_quote(
        number="Q-LIVE",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "two hours", 2, 8_500)],
        valid_until=today,
    )
    # The last day still stands: withdrawing is refused, accepting is allowed.
    with pytest.raises(ConflictError) as standing:
        quotes.withdraw(live.id)
    assert "price still stands" in str(standing.value)
    quotes.accept(live.id, code="WO-LIVE")

    store.clock.advance(timedelta(days=1))
    later = store.clock.now().date().isoformat()
    lapsed = quotes.raise_quote(
        number="Q-LAPSED",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "two hours", 2, 8_500)],
        valid_until=later,
    )
    store.clock.advance(timedelta(days=1))
    # The day after it lapsed: accepting is refused, withdrawing is the way out.
    with pytest.raises(ConflictError) as stopped:
        quotes.accept(lapsed.id, code="WO-LAPSED")
    assert "price stopped standing" in str(stopped.value)
    assert quotes.withdraw(lapsed.id).status == "declined"


def test_a_quote_lapses_at_midnight_where_the_customer_is(store, account) -> None:
    """The clock reads UTC, so the last day held for two hours too long in Cairo."""
    from datetime import datetime, timedelta, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.sites import SiteRepository
    from fieldmark.errors import ConflictError

    clock = FrozenClock(instant=datetime(2026, 3, 3, 10, 0, tzinfo=timezone.utc))
    store.clock = clock
    site = SiteRepository(store).create(
        customer_id=account.id, code="CAI", name="Cairo plant", timezone="Africa/Cairo"
    )
    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-LAP-1",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Two hours", 1, 17_000)],
        valid_until="2026-03-03",
    )
    quotes.send(quote.id)
    # Half past midnight on 4 March in Cairo is still 3 March in UTC.
    clock.advance(timedelta(hours=12, minutes=30))
    with pytest.raises(ConflictError) as refused:
        quotes.accept(quote.id, code="WO-LAP-1")
    assert "price stopped standing" in str(refused.value)


def test_an_accepted_quote_cannot_open_two_work_orders(store, account, site) -> None:
    """The yes and the order it authorises are one move."""
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.workorders import WorkOrderRepository
    from fieldmark.errors import ConflictError

    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-ACC-1",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Two hours", 1, 17_000)],
    )
    quotes.send(quote.id)
    first, order = quotes.accept(quote.id, code="WO-ACC-1")
    assert first.work_order_id == order.id
    with pytest.raises(ConflictError):
        quotes.accept(quote.id, code="WO-ACC-2")
    assert [item.code for item in WorkOrderRepository(store).list_all()] == ["WO-ACC-1"]
