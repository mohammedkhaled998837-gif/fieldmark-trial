"""Contracts that are about to run out, and how much notice they need.

A renewal is won or lost before the end date: the notice window decides
whether a contract can still be stopped, so the report leads with it. Money is
shown at the price the contract is billed at, which is what the customer is
deciding to keep paying.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store
from fieldmark.domain.contracts import Contract, ContractRepository


@dataclass(frozen=True)
class Renewal:
    """One contract ending soon, with the room left to act on it."""

    contract_id: str
    code: str
    customer_id: str
    ends_on: str
    days_left: int
    price_cents: int
    auto_renew: bool
    notice_days: int
    notice_deadline: str
    notice_passed: bool


@dataclass(frozen=True)
class RenewalMonth:
    """One month a contract ends in, and what keeping them all is worth."""

    month: str
    renewals: int
    value_cents: int
    at_risk: int


def renewals_by_month(listing: RenewalList) -> list[RenewalMonth]:
    """Gather the endings under the month they fall in, soonest month first.

    The list is a diary, one page per contract. By month it is a calendar: which
    month asks for the renewals conversation, and whether one month carries more
    of the book than a person can hold at once.
    """
    gathered: dict[str, dict[str, int]] = {}
    for row in listing.renewals:
        month = row.ends_on[:7]
        seen = gathered.setdefault(month, {"renewals": 0, "value": 0, "at_risk": 0})
        seen["renewals"] += 1
        seen["value"] += row.price_cents
        seen["at_risk"] += 1 if row.notice_passed else 0
    months = [
        RenewalMonth(
            month=month,
            renewals=counts["renewals"],
            value_cents=counts["value"],
            at_risk=counts["at_risk"],
        )
        for month, counts in gathered.items()
    ]
    return sorted(months, key=lambda item: item.month)


@dataclass(frozen=True)
class RenewalList:
    """Every contract ending inside the window, soonest first."""

    as_of: str
    window_days: int
    renewals: list[Renewal] = field(default_factory=list)

    @property
    def value_cents(self) -> int:
        """What the whole list is worth if every one of them is kept."""
        return sum(renewal.price_cents for renewal in self.renewals)

    @property
    def at_risk(self) -> int:
        """Contracts whose notice window has already closed."""
        return sum(1 for renewal in self.renewals if renewal.notice_passed)


def renewals_due(store: Store, *, days: int = 60, as_of: date | None = None) -> RenewalList:
    """Contracts ending within ``days`` of ``as_of``, soonest first."""
    if days < 0:
        raise ValueError("the window cannot run backwards")
    today = as_of or local_day(store.clock.now(), store.zone)
    horizon = today + timedelta(days=days)
    contracts = ContractRepository(store)
    rows: list[Renewal] = []
    for contract in contracts.list_by_status("active"):
        end = contract.end_date
        if end < today or end > horizon:
            continue
        rows.append(_renewal(contract, today))
    rows.sort(key=lambda row: (row.days_left, row.code))
    return RenewalList(as_of=today.isoformat(), window_days=days, renewals=rows)


def _renewal(contract: Contract, today: date) -> Renewal:
    """Read one contract as a renewal decision."""
    deadline = contract.end_date - timedelta(days=contract.notice_days)
    return Renewal(
        contract_id=contract.id,
        code=contract.code,
        customer_id=contract.customer_id,
        ends_on=contract.ends_on,
        days_left=(contract.end_date - today).days,
        price_cents=contract.price_cents,
        auto_renew=contract.auto_renew,
        notice_days=contract.notice_days,
        notice_deadline=deadline.isoformat(),
        notice_passed=deadline < today,
    )


#: Where a band of room left to act ends, in days before the notice deadline.
NOTICE_BANDS: tuple[tuple[int, str], ...] = (
    (0, "notice gone"),
    (7, "this week"),
    (30, "this month"),
    (100_000, "later"),
)


def notice_band(days_to_notice: int) -> str:
    """The band a contract's room to act falls in."""
    for edge, label in NOTICE_BANDS:
        if days_to_notice <= edge:
            return label
    return NOTICE_BANDS[-1][1]


@dataclass(frozen=True)
class NoticeBand:
    """One band of room left to act, and what is in it."""

    band: str
    contracts: int
    value_cents: int
    soonest_days: int


def renewals_by_notice(listing: RenewalList, *, as_of: date) -> list[NoticeBand]:
    """Gather the endings by how long is left to give notice, tightest first.

    The month view says when the contracts end; this says whether anything can
    still be done about it. A contract that ends in March with ninety days'
    notice was lost in December, and a calendar of end dates cannot show that.
    Every contract in the list lands in exactly one band, so the bands add up to
    the list they came from.
    """
    order = {label: rank for rank, (_, label) in enumerate(NOTICE_BANDS)}
    gathered: dict[str, list[Renewal]] = {}
    for renewal in listing.renewals:
        deadline = date.fromisoformat(renewal.notice_deadline)
        gathered.setdefault(notice_band((deadline - as_of).days), []).append(renewal)
    bands = [
        NoticeBand(
            band=band,
            contracts=len(renewals),
            value_cents=sum(renewal.price_cents for renewal in renewals),
            soonest_days=min(renewal.days_left for renewal in renewals),
        )
        for band, renewals in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class CustomerRenewals:
    """One account's contracts ending, and what keeping them is worth."""

    customer_code: str
    contracts: int
    value_cents: int
    at_risk: int
    soonest_days: int


def renewals_by_customer(store: Store, listing: RenewalList) -> list[CustomerRenewals]:
    """Gather the endings under the account that has to say yes, soonest first.

    A contract at a time is a diary and a month at a time is a calendar. Per
    account it is the renewal meeting: one conversation, one price, one decision,
    which is how renewals are actually won. Accounts whose contracts are all
    past their notice date come first, because those are the calls that cannot
    wait. Every contract on the list lands in exactly one account.
    """
    from fieldmark.domain.customers import CustomerRepository

    codes = {row.id: row.code for row in CustomerRepository(store).list_all()}
    gathered: dict[str, list[Renewal]] = {}
    for renewal in listing.renewals:
        gathered.setdefault(codes.get(renewal.customer_id, renewal.customer_id), []).append(renewal)
    accounts = [
        CustomerRenewals(
            customer_code=code,
            contracts=len(renewals),
            value_cents=sum(renewal.price_cents for renewal in renewals),
            at_risk=sum(1 for renewal in renewals if renewal.notice_passed),
            soonest_days=min(renewal.days_left for renewal in renewals),
        )
        for code, renewals in gathered.items()
    ]
    accounts.sort(key=lambda row: (-row.at_risk, row.soonest_days, row.customer_code))
    return accounts
