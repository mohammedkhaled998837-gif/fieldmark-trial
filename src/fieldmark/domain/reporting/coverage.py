"""Equipment that is in service but nobody has promised to look after.

Every machine on a site should sit under a live contract. One that does not is
work waiting to happen unpaid: the customer still calls, and the visit still
costs money. The list reads the coverage table against the contracts that are
actually in force, and shows how long each uncovered machine has gone without
being touched, worst first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from fieldmark.clock import parse_instant
from fieldmark.db.store import Store


@dataclass(frozen=True)
class UncoveredAsset:
    """One machine with no live contract behind it."""

    asset_id: str
    code: str
    name: str
    category: str
    criticality: str
    customer_id: str
    site_id: str
    last_service_on: str | None
    days_since_service: int | None


@dataclass(frozen=True)
class CriticalityCount:
    """One level of criticality, the machines at it and how long since a visit."""

    criticality: str
    machines: int
    never_served: int
    worst_days_since: int | None


def uncovered_by_criticality(listing: UncoveredList) -> list[CriticalityCount]:
    """Gather the uncovered machines by how much a failure would hurt.

    The list says which machine to chase. Counted by criticality it says whether
    the estate without a contract is the equipment that matters or the equipment
    nobody worries about, and only the first is a problem worth a price rise.
    """
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    gathered: dict[str, CriticalityCount] = {}
    for row in listing.rows:
        seen = gathered.get(row.criticality)
        worst = row.days_since_service
        earlier = None if seen is None else seen.worst_days_since
        if earlier is not None and (worst is None or earlier > worst):
            worst = earlier
        gathered[row.criticality] = CriticalityCount(
            criticality=row.criticality,
            machines=1 if seen is None else seen.machines + 1,
            never_served=(1 if row.days_since_service is None else 0)
            + (0 if seen is None else seen.never_served),
            worst_days_since=worst,
        )
    counts = list(gathered.values())
    return sorted(counts, key=lambda item: (order.get(item.criticality, 9), item.criticality))


@dataclass(frozen=True)
class UncoveredList:
    """Every uncovered machine, the most critical and most neglected first."""

    rows: list[UncoveredAsset] = field(default_factory=list)

    @property
    def critical(self) -> int:
        """Machines marked high or critical that carry no contract."""
        return sum(1 for row in self.rows if row.criticality in {"high", "critical"})


def uncovered_assets(store: Store) -> UncoveredList:
    """In-service assets with no live contract, worst first."""
    rows = store.query_all(
        "SELECT a.id AS asset_id, a.code AS code, a.name AS name, a.category AS category,"
        " a.criticality AS criticality, s.customer_id AS customer_id, a.site_id AS site_id,"
        " (SELECT max(o.completed_at) FROM work_orders o"
        " WHERE o.asset_id = a.id AND o.completed_at IS NOT NULL) AS last_at"
        " FROM assets a JOIN sites s ON s.id = a.site_id"
        " WHERE a.status = 'in_service' AND NOT EXISTS ("
        " SELECT 1 FROM contract_assets ca"
        " JOIN service_contracts c ON c.id = ca.contract_id"
        " WHERE ca.asset_id = a.id AND c.status = 'active')"
        " ORDER BY CASE a.criticality WHEN 'critical' THEN 0 WHEN 'high' THEN 1"
        " WHEN 'normal' THEN 2 ELSE 3 END, a.code"
    )
    moment = store.clock.now()
    assets = [
        UncoveredAsset(
            asset_id=row.text("asset_id"),
            code=row.text("code"),
            name=row.text("name"),
            category=row.text("category"),
            criticality=row.text("criticality"),
            customer_id=row.text("customer_id"),
            site_id=row.text("site_id"),
            last_service_on=_day_of(row.optional_text("last_at")),
            days_since_service=_days_since(row.optional_text("last_at"), moment),
        )
        for row in rows
    ]
    return UncoveredList(rows=assets)


def _days_since(moment_text: str | None, now: datetime) -> int | None:
    """Whole days between a stored instant and now, or nothing when untouched."""
    if moment_text is None:
        return None
    return max(0, (now - parse_instant(moment_text)).days)


def _day_of(moment: str | None) -> str | None:
    """The date part of a stored instant, which is how a day is spoken about."""
    if moment is None:
        return None
    return parse_instant(moment).date().isoformat()


@dataclass(frozen=True)
class SiteUncovered:
    """One site, the machines standing there with no contract behind them."""

    site_code: str
    site_name: str
    machines: int
    critical: int
    longest_days: int | None


def uncovered_by_site(store: Store, listing: UncoveredList) -> list[SiteUncovered]:
    """Gather the uncovered machines under the place they stand, worst site first.

    A list of machines is what an engineer walks; per site it is a quote to
    write. A building with four machines and no cover is one conversation and one
    price, and the machine list scatters it down the page in the order the
    service dates fall. Every uncovered machine lands in exactly one site.
    """
    places = {
        row.text("id"): (row.text("code"), row.text("name"))
        for row in store.query_all("SELECT id, code, name FROM sites", ())
    }
    gathered: dict[str, list[UncoveredAsset]] = {}
    for row in listing.rows:
        gathered.setdefault(row.site_id, []).append(row)
    sites = []
    for site_id, machines in gathered.items():
        days = [row.days_since_service for row in machines if row.days_since_service is not None]
        sites.append(
            SiteUncovered(
                site_code=places[site_id][0] if site_id in places else site_id,
                site_name=places[site_id][1] if site_id in places else site_id,
                machines=len(machines),
                critical=sum(1 for row in machines if row.criticality in {"high", "critical"}),
                longest_days=max(days) if days else None,
            )
        )
    sites.sort(key=lambda row: (-row.critical, -row.machines, row.site_code))
    return sites
