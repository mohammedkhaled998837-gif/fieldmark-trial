"""What the next few days are already promised to bring in and pay out.

Money due in is money already billed; money out is orders already placed. Read
together they answer the question a quiet Monday asks, which is whether the week
pays for itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import balance_sql
from fieldmark.domain.reporting.money import _live


@dataclass(frozen=True)
class OutlookLine:
    """One movement the book already expects: money due in, or an order due out."""

    kind: str
    reference: str
    party: str
    expected_on: str
    amount_cents: int


@dataclass(frozen=True)
class Outlook:
    """What the next few days are already promised to bring in and pay out."""

    as_of: str
    until: str
    rows: list[OutlookLine] = field(default_factory=list)

    @property
    def in_cents(self) -> int:
        """Money already billed and due inside the window."""
        return sum(row.amount_cents for row in self.rows if row.kind == "in")

    @property
    def out_cents(self) -> int:
        """Orders already placed that are expected inside the window."""
        return sum(row.amount_cents for row in self.rows if row.kind == "out")

    @property
    def net_cents(self) -> int:
        """What the window is expected to leave."""
        return self.in_cents - self.out_cents


def outlook(store: Store, *, days: int = 30) -> Outlook:
    """Money due in and money already committed, day by day.

    The way in is the balance rule, not a second sum: an invoice's outstanding
    is what the rest of the book says it is, read as of today. The way out is
    every order that has not arrived, dated by the lead time its supplier
    promises. Nothing here is a forecast of new work: it is only what the book
    has already promised in both directions.
    """
    from fieldmark.domain.reporting.suppliers import open_orders

    if days <= 0:
        raise ValueError("an outlook needs some days")
    today = local_day(store.clock.now(), store.zone)
    last = today + timedelta(days=days)
    statement = balance_sql(
        _live(
            "SELECT i.number AS reference, i.due_on AS due_on,"
            " c.code AS party, {balance} AS outstanding FROM invoices i"
            " JOIN customers c ON c.id = i.customer_id"
            " WHERE {live} AND i.due_on IS NOT NULL"
            " AND i.due_on BETWEEN ? AND ?"
        ),
        as_of=today.isoformat(),
    )
    # The balance rule fills its own placeholders with the day it is read as of,
    # so the count comes from the statement rather than from a list somebody has
    # to keep in step with it. The two day bounds are the last two.
    bounds = (today.isoformat(), last.isoformat())
    due = store.query_all(statement, (today.isoformat(),) * (statement.count("?") - 2) + bounds)
    rows = [
        OutlookLine(
            kind="in",
            reference=row.text("reference"),
            party=row.text("party"),
            expected_on=row.text("due_on"),
            amount_cents=row.integer("outstanding"),
        )
        for row in due
        if row.integer("outstanding") > 0
    ]
    for order in open_orders(store, as_of=today).rows:
        if order.expected_on is None:
            continue
        if not (today.isoformat() <= order.expected_on <= last.isoformat()):
            continue
        rows.append(
            OutlookLine(
                kind="out",
                reference=order.number,
                party=order.supplier_code,
                expected_on=order.expected_on,
                amount_cents=order.value_cents,
            )
        )
    rows.sort(key=lambda row: (row.expected_on, row.kind, row.reference))
    return Outlook(as_of=today.isoformat(), until=last.isoformat(), rows=rows)


@dataclass(frozen=True)
class PartyOutlook:
    """One party, and what the window is expected to move with them.

    The net is a field so a JSON reader sees the figure the table prints.
    """

    party: str
    lines: int
    in_cents: int
    out_cents: int
    net_cents: int
    first_on: str
    last_on: str


def outlook_by_party(report: Outlook) -> list[PartyOutlook]:
    """The same window, gathered under the party on the other side of it.

    A day-by-day list answers what happens next; this answers who it happens
    with. A customer who owes three invoices and a supplier who is owed for two
    orders are one line each, so the week can be read as a handful of
    conversations rather than a dozen dates. The window and the money are the
    same rows the day view prints, only gathered: nothing is added and nothing
    is dropped, so the parties always add up to the report they came from.
    """
    gathered: dict[str, list[OutlookLine]] = {}
    for line in report.rows:
        gathered.setdefault(line.party, []).append(line)
    rows = [
        PartyOutlook(
            party=party,
            lines=len(lines),
            in_cents=sum(line.amount_cents for line in lines if line.kind == "in"),
            out_cents=sum(line.amount_cents for line in lines if line.kind == "out"),
            net_cents=sum(
                line.amount_cents if line.kind == "in" else -line.amount_cents for line in lines
            ),
            first_on=min(line.expected_on for line in lines),
            last_on=max(line.expected_on for line in lines),
        )
        for party, lines in gathered.items()
    ]
    rows.sort(key=lambda row: (-abs(row.net_cents), -row.lines, row.party))
    return rows


@dataclass(frozen=True)
class MonthOutlook:
    """One month of the window: what is due in, what is committed out, and the net."""

    month: str
    in_cents: int
    out_cents: int
    net_cents: int


def outlook_by_month(report: Outlook) -> list[MonthOutlook]:
    """Gather the window under the month each movement falls in, soonest month first.

    The party view says who owes what. The month view says whether the window
    pays for itself: a month where the orders going out are larger than the
    invoices coming in is a month the book is funding the buying, and no
    per-party row says that. Every movement falls in exactly one month.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        month = row.expected_on[:7]
        seen = gathered.setdefault(month, {"in": 0, "out": 0})
        if row.kind == "in":
            seen["in"] += row.amount_cents
        else:
            seen["out"] += row.amount_cents
    months = [
        MonthOutlook(
            month=month,
            in_cents=counts["in"],
            out_cents=counts["out"],
            net_cents=counts["in"] - counts["out"],
        )
        for month, counts in gathered.items()
    ]
    months.sort(key=lambda item: item.month)
    return months
