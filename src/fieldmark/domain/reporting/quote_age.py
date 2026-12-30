"""Quotes that are still open, and how long they have been waiting.

`report quotes` counts the book by state, and `report quote-win` says what each
customer did with the prices they were given. Neither answers the question a
sales desk works from: which quotes are still open, how long each has been
waiting, and which ones are old enough that the price on them is no longer the
price. A quote that has sat for three months is not a maybe, it is a decision
nobody made, and the value of that indecision is worth counting.

Age is counted from the day the quote was raised, because that is the day the
price was worked out and the day the customer's clock started.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants, narrow

OPEN_STATUSES = ("draft", "sent")


@dataclass(frozen=True)
class OpenQuote:
    """One quote still waiting for an answer."""

    number: str
    customer_code: str
    status: str
    raised_on: str
    valid_until: str | None
    amount_cents: int
    age_days: int

    @property
    def lapsed(self) -> bool:
        """Whether the price stopped standing before anybody answered."""
        return self.valid_until is not None and self.valid_until < self.raised_on


@dataclass(frozen=True)
class CustomerQuoteAge:
    """One customer's open quotes, and how long the oldest has waited."""

    customer_code: str
    quotes: int
    oldest_days: int
    amount_cents: int


def open_quotes_by_customer(report: QuoteAgeReport) -> list[CustomerQuoteAge]:
    """Gather the open quotes under the customer who has not answered.

    A list sorted by age is what a sales desk works through; the same rows by
    account answer the question a manager asks, which is whose answer is holding
    the pipeline up.
    """
    gathered: dict[str, CustomerQuoteAge] = {}
    for row in report.rows:
        seen = gathered.get(row.customer_code)
        gathered[row.customer_code] = CustomerQuoteAge(
            customer_code=row.customer_code,
            quotes=1 if seen is None else seen.quotes + 1,
            oldest_days=max(row.age_days, 0 if seen is None else seen.oldest_days),
            amount_cents=row.amount_cents + (0 if seen is None else seen.amount_cents),
        )
    return sorted(gathered.values(), key=lambda item: (-item.amount_cents, item.customer_code))


@dataclass(frozen=True)
class QuoteAgeReport:
    """The open quotes, the one that has waited longest at the top."""

    as_of: str
    rows: list[OpenQuote] = field(default_factory=list)

    @property
    def amount_cents(self) -> int:
        """What the open quotes are worth."""
        return sum(row.amount_cents for row in self.rows)

    @property
    def oldest_days(self) -> int:
        """How long the longest-waiting quote has waited."""
        return max((row.age_days for row in self.rows), default=0)

    def stale(self, days: int) -> list[OpenQuote]:
        """The quotes that have waited longer than the caller called stale."""
        return [row for row in self.rows if row.age_days > days]


def open_quotes(
    store: Store, *, stale_days: int = 30, window: Window | None = None
) -> QuoteAgeReport:
    """Every quote still in draft or sent, oldest first, with the days it has waited.

    A quote can be given a validity day; when that day has passed and nobody has
    answered, the price on it is no longer one the business promised, so the row
    says so rather than leaving the reader to compare two dates.
    """
    if stale_days < 0:
        raise ValueError("the stale window cannot be negative")
    statement = (
        "SELECT q.number AS number, cu.code AS customer_code, q.status AS status,"
        " q.valid_until AS valid_until, q.created_at AS created_at,"
        " coalesce(sum(l.amount_cents), 0) AS amount"
        " FROM quotes q"
        " JOIN customers cu ON cu.id = q.customer_id"
        " LEFT JOIN quote_lines l ON l.quote_id = q.id"
        " WHERE q.status IN ('draft', 'sent')"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="q.created_at",
        moments=None if window is None else instants(store, window.start, window.end),
    )
    statement += " GROUP BY q.id, q.number, cu.code, q.status, q.valid_until, q.created_at"
    statement += " ORDER BY q.created_at, q.number"
    today = local_day(store.clock.now(), store.zone)
    rows = []
    for row in store.query_all(statement, parameters):
        raised_on = local_day(parse_instant(row.text("created_at")), store.zone).isoformat()
        age = (today - date.fromisoformat(raised_on)).days
        rows.append(
            OpenQuote(
                number=row.text("number"),
                customer_code=row.text("customer_code"),
                status=row.text("status"),
                raised_on=raised_on,
                valid_until=row.optional_text("valid_until"),
                amount_cents=row.integer("amount"),
                age_days=max(0, age),
            )
        )
    rows.sort(key=lambda quote: (-quote.age_days, quote.number))
    return QuoteAgeReport(as_of=today.isoformat(), rows=rows)


#: Where a band of waiting ends, in days since the quote was raised.
AGE_BANDS: tuple[tuple[int, str], ...] = (
    (14, "a fortnight"),
    (30, "a month"),
    (60, "two months"),
    (100_000, "over two months"),
)


def age_band(age_days: int) -> str:
    """The band a quote's wait falls in."""
    for edge, label in AGE_BANDS:
        if age_days <= edge:
            return label
    return AGE_BANDS[-1][1]


@dataclass(frozen=True)
class AgeBandQuotes:
    """One band of waiting, and what is stuck in it."""

    band: str
    quotes: int
    amount_cents: int
    oldest_days: int


def open_quotes_by_age_band(report: QuoteAgeReport) -> list[AgeBandQuotes]:
    """Gather the open quotes by how long they have been waiting, longest first.

    The list is what the desk works from; the bands say whether the book has a
    few fresh quotes or a pile old enough that the prices on them no longer
    stand. A quote that has sat for three months is not a maybe, it is a
    decision nobody made, and the value in the last band is what that indecision
    is worth. Every open quote lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(AGE_BANDS)}
    gathered: dict[str, list[OpenQuote]] = {}
    for quote in report.rows:
        gathered.setdefault(age_band(quote.age_days), []).append(quote)
    bands = [
        AgeBandQuotes(
            band=band,
            quotes=len(quotes),
            amount_cents=sum(quote.amount_cents for quote in quotes),
            oldest_days=max(quote.age_days for quote in quotes),
        )
        for band, quotes in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class MonthQuotes:
    """One month's open quotes: how many were priced then and what they are worth."""

    month: str
    quotes: int
    amount_cents: int
    oldest_days: int


def open_quotes_by_month(report: QuoteAgeReport) -> list[MonthQuotes]:
    """Gather the open quotes under the month they were priced, oldest month first.

    The age view says how long the pipeline has waited and the account view who
    is holding it. The month says when the pricing stopped landing: a month with
    a third of the open pipeline in it is a month's quotes nobody answered, which
    is a follow-up problem, and a spread over a year is a book that never chases.
    Every open quote was priced in exactly one month.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        month = row.raised_on[:7]
        seen = gathered.setdefault(month, {"quotes": 0, "amount": 0, "oldest": 0})
        seen["quotes"] += 1
        seen["amount"] += row.amount_cents
        seen["oldest"] = max(seen["oldest"], row.age_days)
    months = [
        MonthQuotes(
            month=month,
            quotes=counts["quotes"],
            amount_cents=counts["amount"],
            oldest_days=counts["oldest"],
        )
        for month, counts in gathered.items()
    ]
    months.sort(key=lambda item: item.month)
    return months
