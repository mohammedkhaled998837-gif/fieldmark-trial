"""What each customer did with the work we priced for them.

`report quotes` counts the whole book by state. A manager selling to twenty
accounts needs the same question asked one customer at a time: how much work we
priced for them, how much they said yes to, and how much is still open. A
customer who declines nine quotes in ten is not a slow payer, they are a
customer who should be priced differently, and the two look identical in a
book-wide count.

The value of a quote is read through ``Quotes.total_cents``, the same rule the
quote itself prints, so the report cannot disagree with the document the
customer was sent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants, narrow


@dataclass(frozen=True)
class CustomerQuotes:
    """One customer's quotes in the window, and what came of them."""

    customer_code: str
    won: int
    lost: int
    open: int
    won_cents: int
    lost_cents: int
    open_cents: int
    won_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Work out the share won by value, as a field the JSON can carry.

        Value rather than count, because one accepted quote for a year's contract
        is not the same yes as one accepted callout, and a count would call them
        equal.
        """
        decided = self.won_cents + self.lost_cents
        object.__setattr__(
            self, "won_bp", 0 if decided == 0 else round(10_000 * self.won_cents / decided)
        )

    @property
    def priced(self) -> int:
        """Quotes in the window, whatever became of them."""
        return self.won + self.lost + self.open


@dataclass(frozen=True)
class WinBand:
    """One band of win rate by value, the accounts in it and what they won."""

    band: str
    accounts: int
    won_cents: int
    lost_cents: int
    won_bp: int


WIN_BANDS = (
    ("under a third", 0, 3333),
    ("a third to a half", 3334, 4999),
    ("a half to three quarters", 5000, 7499),
    ("three quarters and up", 7500, 10000),
)


def _win_band(won_bp: int) -> str:
    """Which band an account's win rate falls in."""
    for name, low, high in WIN_BANDS:
        if low <= won_bp <= high:
            return name
    return "three quarters and up"


def quote_wins_by_band(report: QuoteWinReport) -> list[WinBand]:
    """Gather the accounts by the share of their decided quotes that were won.

    An account per row is a name to ring. The bands say whether the pricing is
    winning the work at all, which is a question about the price list and not
    about one customer's mood.
    """
    order = {name: index for index, (name, _, _) in enumerate(WIN_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _win_band(row.won_bp)
        seen = gathered.setdefault(band, {"accounts": 0, "won": 0, "lost": 0})
        seen["accounts"] += 1
        seen["won"] += row.won_cents
        seen["lost"] += row.lost_cents
    bands = [
        WinBand(
            band=name,
            accounts=counts["accounts"],
            won_cents=counts["won"],
            lost_cents=counts["lost"],
            won_bp=(
                0
                if counts["won"] + counts["lost"] == 0
                else round(10_000 * counts["won"] / (counts["won"] + counts["lost"]))
            ),
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class QuoteWinReport:
    """Every customer who was priced for in the window, best record first."""

    since: str
    until: str
    rows: list[CustomerQuotes] = field(default_factory=list)

    @property
    def won_cents(self) -> int:
        """Value the customers accepted in the window."""
        return sum(row.won_cents for row in self.rows)

    @property
    def lost_cents(self) -> int:
        """Value they turned down."""
        return sum(row.lost_cents for row in self.rows)

    @property
    def open_cents(self) -> int:
        """Value still waiting for an answer."""
        return sum(row.open_cents for row in self.rows)

    @property
    def decided_cents(self) -> int:
        """Value that has an answer either way."""
        return self.won_cents + self.lost_cents

    @property
    def won_bp(self) -> int:
        """The team's win rate by value, in basis points."""
        if self.decided_cents == 0:
            return 0
        return round(10_000 * self.won_cents / self.decided_cents)


def quote_wins(store: Store, *, window: Window) -> QuoteWinReport:
    """Group the window's quotes by customer and say how each answered.

    The window is taken on the day the quote was raised, because that is when
    the pricing decision was made; a quote accepted six months later still
    belongs to the month it was written in.
    """
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.quotes import Quotes

    quotes = Quotes(store)
    customers = {account.id: account.code for account in CustomerRepository(store).list_all()}
    gathered: dict[str, dict[str, int]] = {}
    statement = (
        "SELECT q.id AS id, q.customer_id AS customer_id, q.status AS status"
        " FROM quotes q WHERE 1 = 1"
    )
    parameters: tuple[str, ...] = ()
    statement, parameters = narrow(
        statement,
        parameters,
        window,
        column="q.created_at",
        moments=None if window is None else instants(store, window.start, window.end),
    )
    for row in store.query_all(statement, parameters):
        code = customers.get(row.text("customer_id"), row.text("customer_id"))
        bucket = gathered.setdefault(
            code, {"won": 0, "lost": 0, "open": 0, "won_cents": 0, "lost_cents": 0, "open_cents": 0}
        )
        status = row.text("status")
        amount = quotes.total_cents(row.text("id"))
        if status == "accepted":
            bucket["won"] += 1
            bucket["won_cents"] += amount
        elif status == "declined":
            bucket["lost"] += 1
            bucket["lost_cents"] += amount
        else:
            bucket["open"] += 1
            bucket["open_cents"] += amount
    rows = [
        CustomerQuotes(
            customer_code=code,
            won=bucket["won"],
            lost=bucket["lost"],
            open=bucket["open"],
            won_cents=bucket["won_cents"],
            lost_cents=bucket["lost_cents"],
            open_cents=bucket["open_cents"],
        )
        for code, bucket in gathered.items()
    ]
    rows.sort(key=lambda row: (-row.won_cents, -row.open_cents, row.customer_code))
    return QuoteWinReport(since=window.since, until=window.until, rows=rows)
