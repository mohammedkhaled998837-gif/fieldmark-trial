"""Whether the planned maintenance the contracts promised actually happened.

Every visit on the plan became a work order the day it was written. This reads
those orders back: how many fell due in the window, how many are closed, and how
many are now past their due date with nothing done. Adherence is the share of
due visits that are closed, in basis points so a month with three visits does
not round to a comforting hundred percent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import bounds


@dataclass(frozen=True)
class PlanRow:
    """One contract's preventive record over the window."""

    contract_id: str
    code: str
    due: int
    done: int
    open_jobs: int
    overdue: int

    @property
    def adherence_bp(self) -> int:
        """Share of due visits already closed, in basis points."""
        if self.due == 0:
            return 0
        return round(10000 * self.done / self.due)


@dataclass(frozen=True)
class BandTotal:
    """One band of adherence, how many contracts sit in it and what is late there."""

    band: str
    contracts: int
    due: int
    done: int
    overdue: int
    adherence_bp: int


BANDS = (
    ("missed", 0, 7499),
    ("slipping", 7500, 9499),
    ("kept", 9500, 10000),
)


def _band_of(adherence_bp: int) -> str:
    """The band a contract's adherence falls in, named the way a manager says it."""
    for name, low, high in BANDS:
        if low <= adherence_bp <= high:
            return name
    return "kept"


def plan_by_band(report: PlanReport) -> list[BandTotal]:
    """Gather the contracts by how well the planned visits were kept, worst first.

    Per-contract adherence is the row a planner works from. Counted by band it
    answers the question a manager asks first, which is how much of the plan is
    slipping rather than which contract is.
    """
    order = {name: index for index, (name, _, _) in enumerate(BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _band_of(row.adherence_bp)
        seen = gathered.setdefault(band, {"contracts": 0, "due": 0, "done": 0, "overdue": 0})
        seen["contracts"] += 1
        seen["due"] += row.due
        seen["done"] += row.done
        seen["overdue"] += row.overdue
    totals = [
        BandTotal(
            band=band,
            contracts=counts["contracts"],
            due=counts["due"],
            done=counts["done"],
            overdue=counts["overdue"],
            adherence_bp=round(10000 * counts["done"] / counts["due"]) if counts["due"] else 0,
        )
        for band, counts in gathered.items()
    ]
    return sorted(totals, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class PlanReport:
    """Every contract with planned visits in the window, worst adherence first."""

    since: str
    until: str
    rows: list[PlanRow] = field(default_factory=list)

    @property
    def due(self) -> int:
        """Planned visits that fell due in the window."""
        return sum(row.due for row in self.rows)

    @property
    def overdue(self) -> int:
        """Visits past their due date with nothing closed."""
        return sum(row.overdue for row in self.rows)

    @property
    def adherence_bp(self) -> int:
        """Closed visits as a share of every visit that fell due."""
        if self.due == 0:
            return 0
        return round(10000 * sum(row.done for row in self.rows) / self.due)


def plan_report(store: Store, *, days: int = 90, until: date | None = None) -> PlanReport:
    """Planned maintenance adherence per contract inside the window."""
    start, end = bounds(store, days=days, until=until)
    rows = store.query_all(
        "SELECT c.id AS contract_id, c.code AS code, count(*) AS due,"
        " sum(CASE WHEN w.status IN ('completed', 'invoiced') THEN 1 ELSE 0 END) AS done,"
        " sum(CASE WHEN w.status NOT IN ('completed', 'invoiced', 'cancelled')"
        " THEN 1 ELSE 0 END) AS open_jobs,"
        " sum(CASE WHEN v.due_on < ? AND w.status NOT IN"
        " ('completed', 'invoiced', 'cancelled') THEN 1 ELSE 0 END) AS overdue"
        " FROM maintenance_visits v"
        " JOIN service_contracts c ON c.id = v.contract_id"
        " JOIN work_orders w ON w.id = v.work_order_id"
        " WHERE v.due_on BETWEEN ? AND ?"
        " GROUP BY c.id, c.code",
        (end.isoformat(), start.isoformat(), end.isoformat()),
    )
    report = PlanReport(
        since=start.isoformat(),
        until=end.isoformat(),
        rows=[
            PlanRow(
                contract_id=row.text("contract_id"),
                code=row.text("code"),
                due=row.integer("due"),
                done=row.integer("done"),
                open_jobs=row.integer("open_jobs"),
                overdue=row.integer("overdue"),
            )
            for row in rows
        ],
    )
    report.rows.sort(key=lambda row: (-row.overdue, row.adherence_bp, row.code))
    return report


@dataclass(frozen=True)
class CustomerPlan:
    """One account's planned visits, and how many of them happened."""

    customer_code: str
    contracts: int
    due: int
    done: int
    overdue: int
    adherence_bp: int


def plan_by_customer(store: Store, report: PlanReport) -> list[CustomerPlan]:
    """Gather the planned visits under the account whose contract promised them.

    A contract at a time answers whether one promise was kept. Per account it
    answers whether a customer is being looked after across everything it signed:
    an account with four contracts, three of them kept and one missed every
    month, is a renewal at risk and no single contract row says so. The counts
    are the report's own, added up rather than read again.
    """
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.customers import CustomerRepository

    owners = {row.id: row.customer_id for row in ContractRepository(store).list_all()}
    codes = {row.id: row.code for row in CustomerRepository(store).list_all()}
    gathered: dict[str, list[PlanRow]] = {}
    for row in report.rows:
        customer_id = owners.get(row.contract_id)
        code = codes.get(customer_id, customer_id) if customer_id else "unknown"
        gathered.setdefault(code, []).append(row)
    accounts = [
        CustomerPlan(
            customer_code=code,
            contracts=len(rows),
            due=sum(row.due for row in rows),
            done=sum(row.done for row in rows),
            overdue=sum(row.overdue for row in rows),
            adherence_bp=(
                0
                if sum(row.due for row in rows) == 0
                else round(10_000 * sum(row.done for row in rows) / sum(row.due for row in rows))
            ),
        )
        for code, rows in gathered.items()
    ]
    accounts.sort(key=lambda row: (row.adherence_bp, -row.due, row.customer_code))
    return accounts
