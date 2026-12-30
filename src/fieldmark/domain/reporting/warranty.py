"""Equipment whose warranty is about to run out.

A warranty is a date somebody paid for and then forgets. Read as a list, it is a
decision: extend the cover, plan the replacement, or accept the risk knowingly.
Only machines still in service are worth listing, because a retired one has no
risk left to carry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store


@dataclass(frozen=True)
class WarrantyRow:
    """One asset and how long its cover has left."""

    asset_id: str
    code: str
    name: str
    customer_id: str
    site_id: str
    warranty_until: str
    days_left: int

    @property
    def lapsed(self) -> bool:
        """Whether the cover has already run out."""
        return self.days_left < 0


@dataclass(frozen=True)
class WarrantyBand:
    """One stretch of cover left, and the machines standing in it."""

    band: str
    machines: int
    soonest_days: int


WARRANTY_BANDS = (
    ("lapsed", -100_000, -1),
    ("this month", 0, 30),
    ("this quarter", 31, 90),
    ("later", 91, 100_000),
)


def _warranty_band(days_left: int) -> str:
    """Which stretch of cover left a machine is standing in."""
    for name, low, high in WARRANTY_BANDS:
        if low <= days_left <= high:
            return name
    return "later"


def warranty_by_band(listing: WarrantyList) -> list[WarrantyBand]:
    """Gather the machines by how much cover they have left, the tightest first.

    A list of dates is a diary. Counted by band it is the decision in front of a
    manager: how many machines lose their cover before the quarter is out.
    """
    order = {name: index for index, (name, _, _) in enumerate(WARRANTY_BANDS)}
    gathered: dict[str, list[int]] = {}
    for row in listing.rows:
        gathered.setdefault(_warranty_band(row.days_left), []).append(row.days_left)
    bands = [
        WarrantyBand(band=name, machines=len(days), soonest_days=min(days))
        for name, days in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class WarrantyList:
    """Every asset whose cover ends inside the window, soonest first."""

    as_of: str
    window_days: int
    rows: list[WarrantyRow] = field(default_factory=list)

    @property
    def lapsed(self) -> int:
        """Assets whose warranty has already run out."""
        return sum(1 for row in self.rows if row.lapsed)


def warranty_running_out(
    store: Store, *, days: int = 90, as_of: date | None = None
) -> WarrantyList:
    """In-service assets whose warranty ends within ``days``."""
    if days < 0:
        raise ValueError("the window cannot run backwards")
    today = as_of or local_day(store.clock.now(), store.zone)
    horizon = today + timedelta(days=days)
    rows = store.query_all(
        "SELECT a.id AS asset_id, a.code AS code, a.name AS name,"
        " s.customer_id AS customer_id, a.site_id AS site_id, a.warranty_until AS until"
        " FROM assets a JOIN sites s ON s.id = a.site_id"
        " WHERE a.status = 'in_service' AND a.warranty_until IS NOT NULL"
        " AND a.warranty_until <= ? ORDER BY a.warranty_until, a.code",
        (horizon.isoformat(),),
    )
    return WarrantyList(
        as_of=today.isoformat(),
        window_days=days,
        rows=[
            WarrantyRow(
                asset_id=row.text("asset_id"),
                code=row.text("code"),
                name=row.text("name"),
                customer_id=row.text("customer_id"),
                site_id=row.text("site_id"),
                warranty_until=row.text("until"),
                days_left=(date.fromisoformat(row.text("until")) - today).days,
            )
            for row in rows
        ],
    )


@dataclass(frozen=True)
class CustomerWarranty:
    """One account, the machines losing cover and the tightest of them."""

    code: str
    name: str
    machines: int
    lapsed: int
    soonest_days: int


def warranty_by_customer(store: Store, listing: WarrantyList) -> list[CustomerWarranty]:
    """The same machines, gathered under the account that owns them.

    A date per machine is a maintenance diary; per account it is a letter and a
    budget line. The account that loses cover on six chillers in one month is
    the one to ring before it happens, and that is invisible in a list ordered by
    date. Nothing is filtered: every machine in the listing lands in exactly one
    account, so the accounts add up to the list they came from.
    """
    from fieldmark.domain.customers import CustomerRepository

    accounts = {row.id: row for row in CustomerRepository(store).list_all()}
    gathered: dict[str, list[WarrantyRow]] = {}
    for row in listing.rows:
        gathered.setdefault(row.customer_id, []).append(row)
    rows = [
        CustomerWarranty(
            code=accounts[customer_id].code if customer_id in accounts else customer_id,
            name=accounts[customer_id].name if customer_id in accounts else customer_id,
            machines=len(machines),
            lapsed=sum(1 for row in machines if row.lapsed),
            soonest_days=min(row.days_left for row in machines),
        )
        for customer_id, machines in gathered.items()
    ]
    rows.sort(key=lambda row: (row.soonest_days, -row.machines, row.code))
    return rows


@dataclass(frozen=True)
class SiteWarranty:
    """One site, the machines losing cover there and the tightest of them."""

    site_code: str
    site_name: str
    machines: int
    lapsed: int
    soonest_days: int


def warranty_by_site(store: Store, listing: WarrantyList) -> list[SiteWarranty]:
    """The same machines, gathered under the place they stand.

    Per account it is a letter; per site it is a visit. A building losing cover
    on four chillers in one month is one conversation with one caretaker, and a
    list ordered by date scatters those four across the page. Nothing is
    filtered: every machine in the listing lands in exactly one site.
    """
    places = {
        row.text("id"): (row.text("code"), row.text("name"))
        for row in store.query_all("SELECT id, code, name FROM sites", ())
    }
    gathered: dict[str, list[WarrantyRow]] = {}
    for row in listing.rows:
        gathered.setdefault(row.site_id, []).append(row)
    rows = [
        SiteWarranty(
            site_code=places[site_id][0] if site_id in places else site_id,
            site_name=places[site_id][1] if site_id in places else site_id,
            machines=len(machines),
            lapsed=sum(1 for row in machines if row.lapsed),
            soonest_days=min(row.days_left for row in machines),
        )
        for site_id, machines in gathered.items()
    ]
    rows.sort(key=lambda row: (row.soonest_days, -row.machines, row.site_code))
    return rows


@dataclass(frozen=True)
class CategoryWarranty:
    """One kind of equipment, and how much of it is losing cover."""

    category: str
    machines: int
    lapsed: int
    soonest_days: int


def warranty_by_category(store: Store, listing: WarrantyList) -> list[CategoryWarranty]:
    """The same machines, gathered under the kind of equipment they are.

    A site view is a visit and an account view is a letter. The category view is
    the replacement plan: six chillers coming out of cover in one quarter is a
    capital conversation, and six of anything else is a different one. Machines
    with no category recorded are gathered under ``unknown`` rather than dropped.
    """
    kinds = {
        row.text("id"): row.text("category")
        for row in store.query_all("SELECT id, category FROM assets", ())
    }
    gathered: dict[str, list[WarrantyRow]] = {}
    for row in listing.rows:
        gathered.setdefault(kinds.get(row.asset_id, "unknown"), []).append(row)
    lines = [
        CategoryWarranty(
            category=category,
            machines=len(machines),
            lapsed=sum(1 for row in machines if row.lapsed),
            soonest_days=min(row.days_left for row in machines),
        )
        for category, machines in gathered.items()
    ]
    lines.sort(key=lambda row: (row.soonest_days, -row.machines, row.category))
    return lines


@dataclass(frozen=True)
class MonthWarranty:
    """One month of cover ending, and what it takes out of cover."""

    month: str
    machines: int
    lapsed: int
    customers: int


def warranty_by_month(store: Store, listing: WarrantyList) -> list[MonthWarranty]:
    """The same machines, gathered under the month their cover ends.

    A date list is a diary and the bands say how tight it is. By month it is a
    budget: the quarter that takes six machines out of cover is the quarter to
    ask for the money in, and the machines themselves do not say that. Every
    machine in the listing lands in exactly one month.
    """
    owners = {
        row.text("id"): row.text("customer_id")
        for row in store.query_all("SELECT id, customer_id FROM sites", ())
    }
    accounts = {
        row.text("id"): owners.get(row.text("site_id"), row.text("site_id"))
        for row in store.query_all("SELECT id, site_id FROM assets", ())
    }
    gathered: dict[str, list[WarrantyRow]] = {}
    for row in listing.rows:
        gathered.setdefault(row.warranty_until[:7], []).append(row)
    months = [
        MonthWarranty(
            month=month,
            machines=len(machines),
            lapsed=sum(1 for row in machines if row.lapsed),
            customers=len({accounts.get(row.asset_id, row.customer_id) for row in machines}),
        )
        for month, machines in gathered.items()
    ]
    months.sort(key=lambda row: row.month)
    return months
