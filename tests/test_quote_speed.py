"""How long a customer takes to answer a quote."""

from __future__ import annotations

from datetime import timedelta

from fieldmark.domain.reporting.quote_speed import quote_speeds


def test_the_wait_runs_from_the_quote_to_the_answer(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes

    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-601",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    store.clock.advance(timedelta(days=3))
    quotes.accept(quote.id, code="WO-601")

    report = quote_speeds(store, days=365)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == account.code
    assert only.decided == 1
    assert only.won == 1
    assert only.average_days == 3
    assert only.within_week == 1
    assert only.win_bp == 10_000


def test_an_open_quote_has_not_answered_yet(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes

    Quotes(store).raise_quote(
        number="Q-602",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    report = quote_speeds(store, days=365)
    assert report.rows == []
    assert report.decided == 0


def test_the_days_counted_are_the_managers_days(store, account, site) -> None:
    """A quote raised after midnight in Cairo was raised on that day, not the one before."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.quotes import Quotes

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 22, 30, tzinfo=timezone.utc))
    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-603",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    quotes.accept(quote.id, code="WO-603")
    assert quote_speeds(store, days=1, until=date(2026, 3, 1)).rows == []
    assert len(quote_speeds(store, days=1, until=date(2026, 3, 2)).rows) == 1


def test_the_wait_is_counted_where_the_customer_is(store, account, site) -> None:
    """A quote raised at half past midnight and answered two hours later is zero days."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.quotes import Quotes

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 22, 30, tzinfo=timezone.utc))
    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-604",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    store.clock = FrozenClock(datetime(2026, 3, 2, 0, 30, tzinfo=timezone.utc))
    quotes.accept(quote.id, code="WO-604")
    report = quote_speeds(store, days=7, until=date(2026, 3, 3))
    assert [(row.decided, row.average_days, row.slowest_days) for row in report.rows] == [(1, 0, 0)]
