"""When each part runs out, and what runs out first.

`report turnover` lists every part and how fast the work consumes it, dead stock
included, because the question there is what the shelves are worth. The question
a buyer asks in the morning is narrower: at the rate the work is taking each
part, which ones run out soon and on what day. That needs a date rather than a
number of days, and it needs the parts that never moved left out, because a part
nobody uses cannot run out.

The rate is read from ``stock_turnover`` rather than counted again, so the days
of cover here and the days of cover there are the same figure.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.reporting.turnover import stock_turnover
from fieldmark.domain.reporting.window import Window

DEFAULT_SOON_DAYS = 30


@dataclass(frozen=True)
class CoverLine:
    """One part the work is consuming, and the day its shelf runs out."""

    sku: str
    name: str
    on_hand: int
    issued: int
    cover_days: int
    tied_cents: int
    runs_out_on: str


@dataclass(frozen=True)
class CoverReport:
    """Parts the work is consuming, the one that runs out first at the top."""

    since: str
    until: str
    days: int
    soon_days: int
    rows: list[CoverLine] = field(default_factory=list)

    @property
    def tied_cents(self) -> int:
        """What the shelves of these parts hold, at cost."""
        return sum(row.tied_cents for row in self.rows)

    @property
    def soon(self) -> int:
        """Parts that run out inside the window the caller called soon."""
        return sum(1 for row in self.rows if row.cover_days <= self.soon_days)


def cover_report(
    store: Store, *, window: Window, soon_days: int = DEFAULT_SOON_DAYS
) -> CoverReport:
    """Every part the window's work consumed, the shortest cover first.

    A part already at nothing has no days of cover to divide out: the rate says
    how fast it went, and the shelf says it is gone, so it is listed with zero
    and runs out on the day the window closes. It belongs at the top of the list,
    which is where a zero puts it.
    """
    if soon_days < 0:
        raise ValueError("the soon window cannot be negative")
    turnover = stock_turnover(store, window=window)
    closes_on = date.fromisoformat(turnover.until)
    rows: list[CoverLine] = []
    for row in turnover.rows:
        if row.issued <= 0:
            continue
        cover = row.cover_days if row.cover_days is not None else 0
        rows.append(
            CoverLine(
                sku=row.sku,
                name=row.name,
                on_hand=row.on_hand,
                issued=row.issued,
                cover_days=cover,
                tied_cents=row.tied_cents,
                runs_out_on=(closes_on + timedelta(days=cover)).isoformat(),
            )
        )
    rows.sort(key=lambda line: (line.cover_days, line.sku))
    return CoverReport(
        since=turnover.since,
        until=turnover.until,
        days=turnover.days,
        soon_days=soon_days,
        rows=rows,
    )
