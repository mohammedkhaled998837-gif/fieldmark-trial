"""Which accounts have stopped buying, and what they used to be worth.

Losing a customer is quiet: no letter, no cancellation, just no invoice for a
few months. This reads the last invoice that went out against each account and
puts the money it used to bring beside the silence, so the accounts worth a call
are the ones at the top rather than the ones somebody happens to remember.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.reporting.accounts import account_report
from fieldmark.domain.sql import fill

QUIET_DAYS = 90
DORMANT_DAYS = 180


@dataclass(frozen=True)
class AccountSilence:
    """One account, when it last bought, and what it has been worth."""

    code: str
    name: str
    last_invoice_on: str | None
    days_since: int | None
    billed_cents: int
    state: str


@dataclass(frozen=True)
class StateTotal:
    """One state of account, how many are in it and what they were worth."""

    state: str
    accounts: int
    billed_cents: int
    quietest_days: int | None


def retention_by_state(report: RetentionReport) -> list[StateTotal]:
    """Gather the accounts by the state the report gave them, worst first.

    A list of accounts is a call sheet; the same rows by state answer the
    question a manager asks, which is how much of the book has gone quiet.
    """
    order = {"never": 0, "dormant": 1, "quiet": 2, "active": 3}
    gathered: dict[str, StateTotal] = {}
    for row in report.rows:
        seen = gathered.get(row.state)
        quietest = row.days_since
        if seen is not None and seen.quietest_days is not None:
            quietest = max(quietest or 0, seen.quietest_days)
        gathered[row.state] = StateTotal(
            state=row.state,
            accounts=1 if seen is None else seen.accounts + 1,
            billed_cents=row.billed_cents + (0 if seen is None else seen.billed_cents),
            quietest_days=quietest,
        )
    return sorted(gathered.values(), key=lambda item: (order.get(item.state, 9), item.state))


@dataclass(frozen=True)
class RetentionReport:
    """Every account, the quietest first."""

    as_of: str
    window_days: int
    rows: list[AccountSilence] = field(default_factory=list)

    @property
    def quiet(self) -> int:
        """Accounts that have not been billed for longer than the quiet mark."""
        return sum(1 for row in self.rows if row.state == "quiet")

    @property
    def dormant(self) -> int:
        """Accounts that have not been billed for longer than the dormant mark."""
        return sum(1 for row in self.rows if row.state == "dormant")

    @property
    def at_risk_cents(self) -> int:
        """What the quiet and dormant accounts were billed in the window."""
        return sum(row.billed_cents for row in self.rows if row.state in {"quiet", "dormant"})


def _state(days_since: int | None) -> str:
    """How long a silence has to be before somebody should pick up the phone."""
    if days_since is None:
        return "never"
    if days_since > DORMANT_DAYS:
        return "dormant"
    if days_since > QUIET_DAYS:
        return "quiet"
    return "active"


def retention(store: Store, *, days: int = 365, as_of: date | None = None) -> RetentionReport:
    """Every account with the day it last bought and the money it used to bring.

    The billing figure is the one the account report already counts, over the
    same window, so an account's worth here is the same number as everywhere
    else in the book.
    """
    today = as_of or local_day(store.clock.now(), store.zone)
    billing = {row.code: row for row in account_report(store, days=days, until=today).rows}
    last = {
        row.text("code"): row.optional_text("last_invoice")
        for row in store.query_all(
            fill(
                "SELECT c.code AS code, max(i.issued_on) AS last_invoice FROM customers c"
                " LEFT JOIN invoices i ON i.customer_id = c.id AND i.issued_on IS NOT NULL"
                " AND {not_void} GROUP BY c.id, c.code",
                not_void=not_void_sql(),
            )
        )
    }
    rows = []
    for code, account in billing.items():
        last_invoice = last.get(code)
        days_since = (
            None if last_invoice is None else (today - date.fromisoformat(last_invoice)).days
        )
        rows.append(
            AccountSilence(
                code=code,
                name=account.name,
                last_invoice_on=last_invoice,
                days_since=days_since,
                billed_cents=account.billed_cents,
                state=_state(days_since),
            )
        )
    rows.sort(
        key=lambda row: (
            row.days_since is None,
            -(row.days_since or 0),
            -row.billed_cents,
            row.code,
        )
    )
    return RetentionReport(as_of=today.isoformat(), window_days=days, rows=rows)


#: Where a band of silence ends, in days since the last invoice.
QUIET_BANDS: tuple[tuple[int, str], ...] = (
    (30, "under a month"),
    (90, "a month to a quarter"),
    (180, "a quarter to half a year"),
    (100_000, "over half a year"),
)


def quiet_band(days_since: int | None) -> str:
    """The band an account's silence falls in; one never billed has its own."""
    if days_since is None:
        return "never billed"
    for edge, label in QUIET_BANDS:
        if days_since <= edge:
            return label
    return QUIET_BANDS[-1][1]


@dataclass(frozen=True)
class QuietBand:
    """One stretch of silence, the accounts in it and what they were worth."""

    band: str
    accounts: int
    billed_cents: int
    quietest_days: int | None


def retention_by_band(report: RetentionReport) -> list[QuietBand]:
    """Gather the accounts by how long they have been silent, quietest first.

    The state view says which accounts are quiet, dormant or never billed, which
    is a label. The bands say how deep the silence goes: an account that has
    stopped for a month is a nudge and one that has stopped for a year is a
    win-back, and the two need different letters. Every account lands in exactly
    one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(QUIET_BANDS)}
    order["never billed"] = len(QUIET_BANDS)
    gathered: dict[str, list[AccountSilence]] = {}
    for row in report.rows:
        gathered.setdefault(quiet_band(row.days_since), []).append(row)
    bands = [
        QuietBand(
            band=band,
            accounts=len(rows),
            billed_cents=sum(row.billed_cents for row in rows),
            quietest_days=max(
                (row.days_since for row in rows if row.days_since is not None), default=None
            ),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 99), item.band))


@dataclass(frozen=True)
class LastInvoiceMonth:
    """One month an account last bought in, and what those accounts were worth."""

    month: str
    accounts: int
    billed_cents: int


def retention_by_month(report: RetentionReport) -> list[LastInvoiceMonth]:
    """Gather the accounts under the month they last bought in, oldest month first.

    The state view says how many accounts have gone quiet and the band view how
    deep the silence is. The month view says when they left: accounts whose last
    invoice all fall in one month left together, which is a price change or a
    lost contract, and accounts spread across a year are a slow drift. Accounts
    that were never invoiced have no month and are left out, as they are in the
    state view.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        if row.last_invoice_on is None:
            continue
        month = row.last_invoice_on[:7]
        seen = gathered.setdefault(month, {"accounts": 0, "billed": 0})
        seen["accounts"] += 1
        seen["billed"] += row.billed_cents
    months = [
        LastInvoiceMonth(month=month, accounts=counts["accounts"], billed_cents=counts["billed"])
        for month, counts in gathered.items()
    ]
    months.sort(key=lambda item: item.month)
    return months
