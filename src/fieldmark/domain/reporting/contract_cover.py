"""Which covered machines were actually visited, and which were only paid for.

A contract says the estate is looked after. Whether it was is a different fact:
the customer pays the same monthly fee for a machine nobody has opened in two
years, and the first anyone hears of it is the breakdown. `report uncovered`
reads the machines with no contract at all; this reads the other half, the
machines a live contract covers and the window's work never reached.

The visits are read off the closed jobs, because a job that is still open has
not been finished on the machine yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, day_of, instants
from fieldmark.domain.terms import in_force


@dataclass(frozen=True)
class CoveredAsset:
    """One machine under a live contract, and when it was last visited."""

    contract_code: str
    customer_code: str
    asset_code: str
    asset_name: str
    criticality: str
    last_visit_on: str | None
    visits: int


@dataclass(frozen=True)
class ContractCoverage:
    """One contract's estate, and how much of it the window's work reached."""

    contract_code: str
    customer_code: str
    assets: int
    visited: int
    critical: int
    critical_unvisited: int
    rows: list[CoveredAsset] = field(default_factory=list)

    @property
    def reached_bp(self) -> int:
        """The share of the covered estate the window's work touched."""
        if self.assets == 0:
            return 0
        return round(10_000 * self.visited / self.assets)

    @property
    def untouched(self) -> list[CoveredAsset]:
        """The machines the contract covers that nobody visited."""
        return [row for row in self.rows if row.visits == 0]


@dataclass(frozen=True)
class CoverageReport:
    """Every live contract, the estate it covers, and what was left unvisited."""

    since: str
    until: str
    contracts: list[ContractCoverage] = field(default_factory=list)

    @property
    def assets(self) -> int:
        """Machines under a live contract."""
        return sum(contract.assets for contract in self.contracts)

    @property
    def visited(self) -> int:
        """Machines the window's work reached at least once."""
        return sum(contract.visited for contract in self.contracts)

    @property
    def unvisited(self) -> int:
        """Machines that were paid for and never opened."""
        return self.assets - self.visited

    @property
    def reached_bp(self) -> int:
        """The share of the whole covered estate the work reached."""
        if self.assets == 0:
            return 0
        return round(10_000 * self.visited / self.assets)


def contract_coverage(store: Store, *, window: Window) -> CoverageReport:
    """Read every live contract against the machines it covers and the visits made.

    A contract with no machines on it is left out, because a contract that covers
    nothing is a contract to fix rather than a coverage figure to report; `check`
    already names it.
    """
    contracts = store.query_all(
        "SELECT c.status,c.starts_on,c.ends_on,c.id AS id, c.code AS code, cu.code AS "
        "customer_code FROM service_contracts c"
        " JOIN customers cu ON cu.id = c.customer_id"
        " WHERE c.starts_on<=? AND c.ends_on>=? ORDER BY c.code",
        (window.until, window.since),
    )
    visits = store.query_all(
        "SELECT o.asset_id AS asset_id, count(*) AS visits, max(o.completed_at) AS last_at"
        " FROM work_orders o"
        " WHERE o.asset_id IS NOT NULL AND o.completed_at IS NOT NULL"
        " AND o.completed_at >= ? AND o.completed_at < ?"
        " GROUP BY o.asset_id",
        instants(store, window.start, window.end),
    )
    seen = {
        row.text("asset_id"): (row.integer("visits"), row.optional_text("last_at"))
        for row in visits
    }
    found: list[ContractCoverage] = []
    for contract in contracts:
        if not in_force(
            store,
            contract.text("id"),
            min(window.end, date.fromisoformat(contract.text("ends_on"))),
            contract.text("status"),
            start=contract.text("starts_on"),
            end=contract.text("ends_on"),
        ):
            continue
        machines = store.query_all(
            "SELECT a.id AS id, a.code AS code, a.name AS name, a.criticality AS criticality"
            " FROM contract_assets ca JOIN assets a ON a.id = ca.asset_id"
            " WHERE ca.contract_id = ? ORDER BY a.code",
            (contract.text("id"),),
        )
        if not machines:
            continue
        rows = []
        for machine in machines:
            asset_id = machine.text("id")
            count, last_at = seen.get(asset_id, (0, None))
            rows.append(
                CoveredAsset(
                    contract_code=contract.text("code"),
                    customer_code=contract.text("customer_code"),
                    asset_code=machine.text("code"),
                    asset_name=machine.text("name"),
                    criticality=machine.text("criticality"),
                    last_visit_on=day_of(store, last_at),
                    visits=count,
                )
            )
        critical = [row for row in rows if row.criticality in {"high", "critical"}]
        found.append(
            ContractCoverage(
                contract_code=contract.text("code"),
                customer_code=contract.text("customer_code"),
                assets=len(rows),
                visited=sum(1 for row in rows if row.visits > 0),
                critical=len(critical),
                critical_unvisited=sum(1 for row in critical if row.visits == 0),
                rows=rows,
            )
        )
    found.sort(key=lambda contract: (contract.reached_bp, -contract.assets, contract.contract_code))
    return CoverageReport(since=window.since, until=window.until, contracts=found)


@dataclass(frozen=True)
class CustomerCoverage:
    """One account, the estate its contracts cover and what the work reached."""

    customer_code: str
    contracts: int
    assets: int
    visited: int
    critical_unvisited: int
    reached_bp: int


def coverage_by_customer(report: CoverageReport) -> list[CustomerCoverage]:
    """The same contracts, gathered under the account that bought them.

    One contract at a time answers whether a promise was kept; per account it
    answers whether a customer is getting what it pays for across everything it
    bought. An account with four contracts and one visited machine is the call
    to make, and no single contract row says that. The machines and the visits
    are the report's own figures, added up rather than read again, so the
    accounts always add back to the whole.
    """
    gathered: dict[str, list[ContractCoverage]] = {}
    for contract in report.contracts:
        gathered.setdefault(contract.customer_code, []).append(contract)
    rows = []
    for customer_code, contracts in gathered.items():
        assets = sum(contract.assets for contract in contracts)
        visited = sum(contract.visited for contract in contracts)
        rows.append(
            CustomerCoverage(
                customer_code=customer_code,
                contracts=len(contracts),
                assets=assets,
                visited=visited,
                critical_unvisited=sum(contract.critical_unvisited for contract in contracts),
                reached_bp=0 if assets == 0 else round(10_000 * visited / assets),
            )
        )
    rows.sort(key=lambda row: (row.reached_bp, -row.assets, row.customer_code))
    return rows


#: Where a band of reach ends, in basis points of the covered estate.
REACH_BANDS: tuple[tuple[int, str], ...] = (
    (0, "nothing reached"),
    (4999, "under half"),
    (7999, "half to four fifths"),
    (10_000, "four fifths and over"),
)


def reach_band(reached_bp: int) -> str:
    """The band a contract's reach falls in."""
    for edge, label in REACH_BANDS:
        if reached_bp <= edge:
            return label
    return REACH_BANDS[-1][1]


@dataclass(frozen=True)
class ReachBand:
    """One band of reach, the contracts in it and the machines behind them."""

    band: str
    contracts: int
    assets: int
    visited: int
    critical_unvisited: int


def coverage_by_band(report: CoverageReport) -> list[ReachBand]:
    """Gather the contracts by how much of their estate the work reached.

    A contract at a time says whether a promise was kept. The bands say what kind
    of book this is: one that touches most of what it covers, or one that bills
    for estates nobody has walked round in months. The second is a renewal
    conversation, and the per-contract list cannot say how much of it there is.
    """
    order = {label: rank for rank, (_, label) in enumerate(REACH_BANDS)}
    gathered: dict[str, list[ContractCoverage]] = {}
    for contract in report.contracts:
        gathered.setdefault(reach_band(contract.reached_bp), []).append(contract)
    bands = [
        ReachBand(
            band=band,
            contracts=len(contracts),
            assets=sum(contract.assets for contract in contracts),
            visited=sum(contract.visited for contract in contracts),
            critical_unvisited=sum(contract.critical_unvisited for contract in contracts),
        )
        for band, contracts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class MonthCoverage:
    """One month of visits: the jobs closed, the machines reached and what they carried."""

    month: str
    visits: int
    machines: int
    critical_visits: int


def coverage_by_month(store: Store, *, window: Window) -> list[MonthCoverage]:
    """Gather the visits under the month the work was closed, newest month first.

    The contract view says which estate was reached and the band view how much
    of it. The month says whether the visits are spread through the agreement:
    a year's visits all closed in one month is a contract swept at renewal, and
    a machine that stands for eleven months of it is a machine nobody is
    looking after. Every closed job lands in exactly one month.
    """
    rows = store.query_all(
        "SELECT o.completed_at AS completed_at, o.asset_id AS asset_id,"
        " CASE WHEN a.criticality IN ('high', 'critical') THEN 1 ELSE 0 END AS critical"
        " FROM work_orders o LEFT JOIN assets a ON a.id = o.asset_id"
        " WHERE o.completed_at IS NOT NULL"
        " AND o.completed_at >= ? AND o.completed_at < ?",
        instants(store, window.start, window.end),
    )
    totals: dict[str, list[int]] = {}
    machines: dict[str, set[str]] = {}
    for row in rows:
        # The month is where the machine stands: a visit closed just after
        # midnight on the first belongs to the month that has just started.
        closed_on = local_day(parse_instant(row.text("completed_at")), store.zone)
        month = closed_on.strftime("%Y-%m")
        counted = totals.setdefault(month, [0, 0])
        counted[0] += 1
        counted[1] += row.integer("critical")
        asset_id = row.optional_text("asset_id")
        if asset_id is not None:
            machines.setdefault(month, set()).add(asset_id)
    return [
        MonthCoverage(
            month=month,
            visits=counted[0],
            machines=len(machines.get(month, set())),
            critical_visits=counted[1],
        )
        for month, counted in sorted(totals.items(), reverse=True)
    ]
