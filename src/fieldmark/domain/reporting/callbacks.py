"""How often a job had to be followed by another one on the same machine.

A callback is a return visit: work opened because an earlier job did not hold.
The book already links the two, so the rate is a count rather than an opinion.
Reading it per asset shows which machines keep coming back; reading it across
the window shows whether the team's fixes are getting better.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds, instants
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class CallbackRow:
    """One asset's record of jobs and return visits."""

    asset_id: str
    code: str
    name: str
    jobs: int
    callbacks: int

    @property
    def rate_bp(self) -> int:
        """Return visits as a share of the jobs on this machine, in basis points."""
        if self.jobs == 0:
            return 0
        return round(10000 * self.callbacks / self.jobs)


@dataclass(frozen=True)
class CustomerCallback:
    """One account, the jobs done on its equipment and how many came back."""

    code: str
    name: str
    jobs: int
    callbacks: int
    assets: int

    @property
    def rate_bp(self) -> int:
        """Return visits as a share of the jobs on this account, in basis points."""
        if self.jobs == 0:
            return 0
        return round(10000 * self.callbacks / self.jobs)


def callbacks_by_customer(
    store: Store, *, days: int = 90, until: date | None = None
) -> list[CustomerCallback]:
    """Return visits gathered under the account that paid for them.

    A callback is a fault the first visit did not settle. Counted per machine it
    is a maintenance note; counted per account it is the question a customer asks,
    which is whether the work they paid for held.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT c.code AS code, c.name AS name, count(*) AS jobs,"
        " sum(CASE WHEN w.follows_up_id IS NOT NULL THEN 1 ELSE 0 END) AS callbacks,"
        " count(DISTINCT w.asset_id) AS assets"
        " FROM work_orders w"
        " JOIN assets a ON a.id = w.asset_id"
        " JOIN sites s ON s.id = a.site_id"
        " JOIN customers c ON c.id = s.customer_id"
        " WHERE w.asset_id IS NOT NULL AND w.reported_at >= ? AND w.reported_at < ?"
        " GROUP BY c.id, c.code, c.name"
        " HAVING sum(CASE WHEN w.follows_up_id IS NOT NULL THEN 1 ELSE 0 END) > 0"
        " ORDER BY callbacks DESC, c.code",
        instants(store, start, end),
    )
    return [
        CustomerCallback(
            code=row.text("code"),
            name=row.text("name"),
            jobs=row.integer("jobs"),
            callbacks=row.integer("callbacks"),
            assets=row.integer("assets"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class CallbackReport:
    """Every asset with a return visit in the window, worst first."""

    since: str
    until: str
    rows: list[CallbackRow] = field(default_factory=list)

    @property
    def jobs(self) -> int:
        """Jobs recorded against equipment in the window."""
        return sum(row.jobs for row in self.rows)

    @property
    def callbacks(self) -> int:
        """Of those, the ones that were return visits."""
        return sum(row.callbacks for row in self.rows)

    @property
    def rate_bp(self) -> int:
        """Return visits as a share of every job in the window."""
        if self.jobs == 0:
            return 0
        return round(10000 * self.callbacks / self.jobs)


def callback_report(store: Store, *, days: int = 90, until: date | None = None) -> CallbackReport:
    """Return visits per asset inside the window."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT a.id AS asset_id, a.code AS code, a.name AS name,"
        " count(*) AS jobs,"
        " sum(CASE WHEN w.follows_up_id IS NOT NULL THEN 1 ELSE 0 END) AS callbacks"
        " FROM work_orders w JOIN assets a ON a.id = w.asset_id"
        " WHERE w.asset_id IS NOT NULL AND w.reported_at >= ? AND w.reported_at < ?"
        " GROUP BY a.id, a.code, a.name"
        " HAVING sum(CASE WHEN w.follows_up_id IS NOT NULL THEN 1 ELSE 0 END) > 0",
        instants(store, start, end),
    )
    report = CallbackReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            CallbackRow(
                asset_id=row.text("asset_id"),
                code=row.text("code"),
                name=row.text("name"),
                jobs=row.integer("jobs"),
                callbacks=row.integer("callbacks"),
            )
            for row in rows
        ],
    )
    report.rows.sort(key=lambda row: (-row.callbacks, row.code))
    return report


#: Where a band of return visits ends, as a share of the jobs on the machine.
CALLBACK_BANDS: tuple[tuple[int, str], ...] = (
    (999, "under a tenth"),
    (2499, "a tenth to a quarter"),
    (4999, "a quarter to a half"),
    (10_000, "half and over"),
)


def callback_band(rate_bp: int) -> str:
    """The band a machine's share of return visits falls in."""
    for edge, label in CALLBACK_BANDS:
        if rate_bp <= edge:
            return label
    return CALLBACK_BANDS[-1][1]


@dataclass(frozen=True)
class CallbackBandTotal:
    """One band of return visits, the machines in it and what it cost in jobs."""

    band: str
    machines: int
    jobs: int
    callbacks: int


def callbacks_by_band(report: CallbackReport) -> list[CallbackBandTotal]:
    """Gather the machines by how much of their work came back, worst first.

    The list is one line per machine, which is what an engineer works from. The
    bands answer the question a manager asks: how many machines came back on
    more than a quarter of their jobs. A single machine at half is a machine; a
    dozen at a tenth is a way of working. Every machine in the report lands in
    exactly one band, so the bands add up to the report they came from.
    """
    order = {label: rank for rank, (_, label) in enumerate(CALLBACK_BANDS)}
    gathered: dict[str, list[CallbackRow]] = {}
    for row in report.rows:
        gathered.setdefault(callback_band(row.rate_bp), []).append(row)
    bands = [
        CallbackBandTotal(
            band=band,
            machines=len(rows),
            jobs=sum(row.jobs for row in rows),
            callbacks=sum(row.callbacks for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (-order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class SiteCallbacks:
    """One site, the jobs done there and how many came back."""

    site_code: str
    site_name: str
    machines: int
    jobs: int
    callbacks: int


def callbacks_by_site(store: Store, report: CallbackReport) -> list[SiteCallbacks]:
    """Gather the return visits under the place they happened, worst first.

    Per machine it is an engineer's note and per account it is a letter. Per site
    it is a building with a problem: the same caretaker, the same plant room, the
    same walk back to the van. That is the visit worth arranging before the
    customer asks for it. Every machine on the report lands in exactly one site.
    """
    places = {
        row.text("id"): (row.text("code"), row.text("name"))
        for row in store.query_all("SELECT id, code, name FROM sites", ())
    }
    homes = {
        row.text("id"): row.text("site_id")
        for row in store.query_all("SELECT id, site_id FROM assets", ())
    }
    gathered: dict[str, list[CallbackRow]] = {}
    for row in report.rows:
        site_id = homes.get(row.asset_id, row.asset_id)
        gathered.setdefault(site_id, []).append(row)
    sites = [
        SiteCallbacks(
            site_code=places[site_id][0] if site_id in places else site_id,
            site_name=places[site_id][1] if site_id in places else site_id,
            machines=len(rows),
            jobs=sum(row.jobs for row in rows),
            callbacks=sum(row.callbacks for row in rows),
        )
        for site_id, rows in gathered.items()
    ]
    sites.sort(key=lambda row: (-row.callbacks, -row.jobs, row.site_code))
    return sites


@dataclass(frozen=True)
class MonthCallbacks:
    """One month of return visits: the jobs, the callbacks and the share that came back."""

    month: str
    jobs: int
    callbacks: int
    rate_bp: int


def callbacks_by_month(
    store: Store, *, days: int = 365, until: date | None = None
) -> list[MonthCallbacks]:
    """Gather the return visits under the month the job came in, newest month first.

    The machine view says which equipment to replace and the account view says
    who to talk to. The month says when the work stopped holding: a month where
    a fifth of the jobs came back is a month of bad parts or new people, and a
    steady trickle is the trade's own rate. Every job lands in exactly one month.
    """
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT w.reported_at AS reported_at,"
        " CASE WHEN w.follows_up_id IS NOT NULL THEN 1 ELSE 0 END AS callback"
        " FROM work_orders w WHERE w.reported_at >= ? AND w.reported_at < ?",
        instants(store, start, end),
    )
    gathered: dict[str, list[int]] = {}
    for row in rows:
        # The month is where the call came in: a job logged after midnight on the
        # first belongs to the month that has just started.
        reported_on = local_day(parse_instant(row.text("reported_at")), store.zone)
        counted = gathered.setdefault(reported_on.strftime("%Y-%m"), [0, 0])
        counted[0] += 1
        counted[1] += row.integer("callback")
    return [
        MonthCallbacks(
            month=month,
            jobs=counted[0],
            callbacks=counted[1],
            rate_bp=0 if counted[0] == 0 else divide_rounded(10_000 * counted[1], counted[0]),
        )
        for month, counted in sorted(gathered.items(), reverse=True)
    ]
