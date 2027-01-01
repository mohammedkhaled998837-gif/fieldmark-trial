"""How long a customer takes to answer a quote.

The quote-age page says how long the quotes still open have waited and the win
rate says how many came back signed. Neither says how long the answer takes when
it comes, which is what a follow-up call is timed by: a customer who answers in
two days and one who answers in five weeks need the phone put down at different
moments, and a pipeline that looks healthy can be one long silence.

The answer is the day the quote stopped being open, and the wait is measured
from the day it was raised. Only decided quotes count: an open one has not
answered yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import instants
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class CustomerSpeed:
    """One account's decided quotes and how long the answers took."""

    code: str
    name: str
    decided: int
    won: int
    average_days: int
    slowest_days: int
    within_week: int
    win_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the win share as a field, so the JSON carries it."""
        object.__setattr__(
            self, "win_bp", 0 if self.decided == 0 else round(10_000 * self.won / self.decided)
        )


@dataclass(frozen=True)
class QuoteSpeedReport:
    """Every account that answered a quote in the window, slowest first."""

    since: str
    until: str
    rows: list[CustomerSpeed] = field(default_factory=list)

    @property
    def decided(self) -> int:
        """Quotes answered across the accounts listed."""
        return sum(row.decided for row in self.rows)


def quote_speeds(store: Store, *, days: int = 365, until: date | None = None) -> QuoteSpeedReport:
    """Measure the wait between a quote going out and the customer answering."""
    end = until or local_day(store.clock.now(), store.zone)
    start = date.fromordinal(end.toordinal() - (days - 1))
    rows = store.query_all(
        "SELECT cu.code AS code, cu.name AS name, q.status AS status,"
        " q.created_at AS created_at, q.updated_at AS updated_at"
        " FROM quotes q JOIN customers cu ON cu.id = q.customer_id"
        " WHERE q.status IN ('accepted', 'declined')"
        " AND q.created_at >= ? AND q.created_at < ?",
        instants(store, start, end),
    )
    gathered: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        # The wait is counted in days where the customer is, so a quote raised
        # at half past midnight in Athens is not a day older than it is.
        raised_on = local_day(parse_instant(row.text("created_at")), store.zone)
        answered_on = local_day(parse_instant(row.text("updated_at")), store.zone)
        waited = max(0, (answered_on - raised_on).days)
        counted = gathered.setdefault((row.text("code"), row.text("name")), [0, 0, 0, 0, 0])
        counted[0] += 1
        counted[1] += 1 if row.text("status") == "accepted" else 0
        counted[2] += waited
        counted[3] = max(counted[3], waited)
        counted[4] += 1 if waited <= 7 else 0
    found = [
        CustomerSpeed(
            code=code,
            name=name,
            decided=counted[0],
            won=counted[1],
            average_days=divide_rounded(counted[2], counted[0]) if counted[0] else 0,
            slowest_days=counted[3],
            within_week=counted[4],
        )
        for (code, name), counted in sorted(
            gathered.items(), key=lambda item: (-(item[1][2] / max(1, item[1][0])), item[0][0])
        )
    ]
    return QuoteSpeedReport(since=start.isoformat(), until=end.isoformat(), rows=found)
