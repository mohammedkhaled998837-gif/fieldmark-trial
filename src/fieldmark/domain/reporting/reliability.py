"""Which equipment keeps coming back, and what it costs to keep patching it.

A machine that takes three corrective visits in a quarter is a decision, not a
job: replace it, or find out why. This reads the work order book per asset and
ranks the ones that are earning their keep the wrong way. Only corrective work
counts, so a planned maintenance visit does not make a healthy machine look bad.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store

# A machine needs at least this many corrective visits before it is a pattern.
PATTERN = 2


@dataclass(frozen=True)
class TroubleAsset:
    """One asset with a repeat history, and what that history cost."""

    asset_id: str
    code: str
    name: str
    site_id: str
    site_code: str
    jobs: int
    open_jobs: int
    labour_minutes: int
    labour_cents: int
    last_reported_on: str


@dataclass(frozen=True)
class SiteTrouble:
    """One site, the machines there that keep failing and what patching them cost."""

    site_code: str
    assets: int
    jobs: int
    open_jobs: int
    labour_cents: int


def trouble_by_site(listing: TroubleList) -> list[SiteTrouble]:
    """Gather the repeat offenders under the site they stand on, worst cost first.

    Per machine the list says which unit to replace. Per site it says which
    building is the problem, and a site where six machines each fail twice is a
    different decision from one machine failing twelve times.
    """
    gathered: dict[str, dict[str, int]] = {}
    for asset in listing.assets:
        seen = gathered.setdefault(asset.site_code, {"assets": 0, "jobs": 0, "open": 0, "cents": 0})
        seen["assets"] += 1
        seen["jobs"] += asset.jobs
        seen["open"] += asset.open_jobs
        seen["cents"] += asset.labour_cents
    sites = [
        SiteTrouble(
            site_code=code,
            assets=counts["assets"],
            jobs=counts["jobs"],
            open_jobs=counts["open"],
            labour_cents=counts["cents"],
        )
        for code, counts in gathered.items()
    ]
    return sorted(sites, key=lambda item: (-item.labour_cents, item.site_code))


@dataclass(frozen=True)
class TroubleList:
    """Assets ranked by how much corrective work they pulled in."""

    since: str
    until: str
    assets: list[TroubleAsset] = field(default_factory=list)

    @property
    def labour_cents(self) -> int:
        """Labour spent patching everything on the list."""
        return sum(asset.labour_cents for asset in self.assets)


def trouble_assets(
    store: Store,
    *,
    days: int = 90,
    minimum: int = PATTERN,
    until: date | None = None,
) -> TroubleList:
    """Assets with at least ``minimum`` corrective visits in the window."""
    if days <= 0:
        raise ValueError("the window has to be some days")
    if minimum <= 0:
        raise ValueError("a pattern takes at least one visit")
    end = until or local_day(store.clock.now(), store.zone)
    start = end - timedelta(days=days)
    rows = store.query_all(
        "SELECT o.asset_id AS asset_id, a.code AS code, a.name AS name,"
        " a.site_id AS site_id, s.code AS site_code, count(*) AS jobs,"
        " sum(CASE WHEN o.status NOT IN ('completed', 'cancelled', 'invoiced')"
        " THEN 1 ELSE 0 END) AS open_jobs,"
        " coalesce(sum((SELECT sum(l.minutes) FROM work_order_labour l"
        " WHERE l.work_order_id = o.id)), 0) AS minutes,"
        " coalesce(sum((SELECT sum(l.minutes * l.rate_cents) FROM work_order_labour l"
        " WHERE l.work_order_id = o.id)), 0) AS cents,"
        " max(o.reported_at) AS last_at"
        " FROM work_orders o JOIN assets a ON a.id = o.asset_id"
        " JOIN sites s ON s.id = a.site_id"
        " WHERE o.kind = 'corrective' AND o.asset_id IS NOT NULL"
        " AND o.reported_at >= ? AND o.reported_at < ?"
        " GROUP BY o.asset_id, a.code, a.name, a.site_id, s.code"
        " HAVING count(*) >= ?"
        " ORDER BY count(*) DESC, cents DESC, a.code",
        (
            f"{start.isoformat()}T00:00:00",
            f"{(end + timedelta(days=1)).isoformat()}T00:00:00",
            minimum,
        ),
    )
    assets = [
        TroubleAsset(
            asset_id=row.text("asset_id"),
            code=row.text("code"),
            name=row.text("name"),
            site_id=row.text("site_id"),
            site_code=row.text("site_code"),
            jobs=row.integer("jobs"),
            open_jobs=row.integer("open_jobs"),
            labour_minutes=row.integer("minutes"),
            labour_cents=row.integer("cents"),
            last_reported_on=_day_of(store, row.text("last_at")),
        )
        for row in rows
    ]
    return TroubleList(since=start.isoformat(), until=end.isoformat(), assets=assets)


def _day_of(store: Store, moment: str) -> str:
    """The day a stored instant falls on where the work happens."""
    try:
        return local_day(parse_instant(moment), store.zone).isoformat()
    except ValueError:
        return moment[:10]


#: Where a band of visits ends, in corrective jobs on one machine.
VISIT_BANDS: tuple[tuple[int, str], ...] = (
    (2, "twice"),
    (3, "three times"),
    (5, "four or five times"),
    (100_000, "six or more times"),
)


def visit_band(jobs: int) -> str:
    """The band a machine's repeat history falls in."""
    for edge, label in VISIT_BANDS:
        if jobs <= edge:
            return label
    return VISIT_BANDS[-1][1]


@dataclass(frozen=True)
class BandTrouble:
    """One band of repeat visits, the machines in it and what patching them cost."""

    band: str
    assets: int
    jobs: int
    open_jobs: int
    labour_cents: int


def trouble_by_band(listing: TroubleList) -> list[BandTrouble]:
    """Gather the repeat offenders by how often they came back, worst first.

    A site view is where the problem is. The bands say what kind of problem it
    is: a fleet with twenty machines seen twice is a maintenance plan, and one
    with three seen six times is three replacements waiting for a signature.
    Every machine on the list lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(VISIT_BANDS)}
    gathered: dict[str, list[TroubleAsset]] = {}
    for row in listing.assets:
        gathered.setdefault(visit_band(row.jobs), []).append(row)
    bands = [
        BandTrouble(
            band=band,
            assets=len(rows),
            jobs=sum(row.jobs for row in rows),
            open_jobs=sum(row.open_jobs for row in rows),
            labour_cents=sum(row.labour_cents for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 99), item.band))


@dataclass(frozen=True)
class MonthTrouble:
    """One month of corrective work: the visits, the machines and what they cost."""

    month: str
    visits: int
    machines: int
    labour_minutes: int
    labour_cents: int


def trouble_by_month(
    store: Store, *, days: int = 365, until: date | None = None
) -> list[MonthTrouble]:
    """Gather the corrective work under the month it was reported, newest first.

    The machine view says which equipment to replace and the site view which
    building to look at. The month says when the trade got worse: a month with
    twice the corrective visits is a heatwave, a batch of bad parts or a
    building that changed hands, and a steady year hides it. Every corrective
    visit lands in exactly one month.
    """
    if days <= 0:
        raise ValueError("the window has to be some days")
    end = until or local_day(store.clock.now(), store.zone)
    start = end - timedelta(days=days)
    rows = store.query_all(
        "SELECT substr(desk_day(o.reported_at), 1, 7) AS month, count(*) AS visits,"
        " count(DISTINCT o.asset_id) AS machines,"
        " coalesce(sum((SELECT sum(l.minutes) FROM work_order_labour l"
        " WHERE l.work_order_id = o.id)), 0) AS minutes,"
        " coalesce(sum((SELECT sum(l.minutes * l.rate_cents) FROM work_order_labour l"
        " WHERE l.work_order_id = o.id)), 0) AS cents"
        " FROM work_orders o"
        " WHERE o.kind = 'corrective' AND o.asset_id IS NOT NULL"
        " AND o.reported_at >= ? AND o.reported_at < ?"
        " GROUP BY month ORDER BY month DESC",
        (
            f"{start.isoformat()}T00:00:00",
            f"{(end + timedelta(days=1)).isoformat()}T00:00:00",
        ),
    )
    return [
        MonthTrouble(
            month=row.text("month"),
            visits=row.integer("visits"),
            machines=row.integer("machines"),
            labour_minutes=row.integer("minutes"),
            labour_cents=row.integer("cents"),
        )
        for row in rows
    ]
