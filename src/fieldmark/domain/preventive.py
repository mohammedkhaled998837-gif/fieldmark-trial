"""Turning a contract's cadence into the visits it has already promised.

A contract that covers equipment for a year and states a visit every ninety
days has promised four visits per asset. This module writes those visits as
work orders ahead of time, so the rota can see them.

Running it twice is safe. Every visit is keyed by the contract, the equipment
and the due date, so a second run finds the visit already recorded and leaves
it alone. Pressing the button again never duplicates a visit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.clock import format_instant, local_day
from fieldmark.db.store import Store
from fieldmark.domain.assets import Asset
from fieldmark.domain.contract_coverage import ContractCoverage
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError

ENTITY = "maintenance"
MAXIMUM_PLAN_DAYS = 730
PRIORITY_BY_CRITICALITY = {
    "critical": "critical",
    "high": "high",
    "normal": "normal",
    "low": "low",
}


@dataclass(frozen=True)
class Visit:
    """One preventive visit the contract promised."""

    id: str
    contract_id: str
    asset_code: str
    due_on: str
    code: str
    work_order_id: str
    created: bool


class PreventivePlanner:
    """Writes the preventive visits a contract promised, up to a date."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._contracts = ContractRepository(store)
        self._coverage = ContractCoverage(store)
        self._orders = WorkOrderRepository(store)

    def due_dates(self, contract: Contract, *, until: date) -> list[date]:
        """Every visit date the cadence produces, from the start up to ``until``."""
        if contract.pm_interval_days <= 0:
            raise ValidationError(
                "this contract states no preventive cadence",
                field="pm_interval_days",
                contract_id=contract.id,
            )
        horizon = min(until, contract.end_date)
        if horizon < contract.start_date:
            return []
        step = timedelta(days=contract.pm_interval_days)
        dates: list[date] = []
        moment = contract.start_date + step
        while moment <= horizon:
            dates.append(moment)
            moment += step
        return dates

    def visit_code(self, contract: Contract, asset: Asset, due: date) -> str:
        """A code that names the visit, so the trade can read it on a board."""
        return f"PM-{contract.code}-{asset.code}-{due.strftime('%y%m%d')}"

    def existing(self, contract_id: str, asset_id: str, due: date) -> Visit | None:
        """The visit already recorded for that equipment on that date, if any."""
        row = self._store.query_one(
            "SELECT id, work_order_id FROM maintenance_visits"
            " WHERE contract_id = ? AND asset_id = ? AND due_on = ?",
            (contract_id, asset_id, due.isoformat()),
        )
        if row is None:
            return None
        return Visit(
            id=row.text("id"),
            contract_id=contract_id,
            asset_code="",
            due_on=due.isoformat(),
            code="",
            work_order_id=row.text("work_order_id"),
            created=False,
        )

    def run(self, contract_id: str, *, until: date) -> list[Visit]:
        """Create the visits that are missing and report the ones already there."""
        contract = self._contracts.get(contract_id)
        if contract.status != "active":
            raise ConflictError(
                "only a contract in force has visits to plan",
                id=contract_id,
                status=contract.status,
            )
        if (until - contract.start_date).days > MAXIMUM_PLAN_DAYS:
            raise ValidationError(
                f"visits can be planned at most {MAXIMUM_PLAN_DAYS} days ahead",
                field="until",
                value=until.isoformat(),
            )
        assets = [
            asset
            for asset in self._coverage.covered_assets(contract_id)
            if asset.status != "retired"
        ]
        if not assets:
            raise ConflictError(
                "the contract covers no equipment that is still in service", id=contract_id
            )
        dates = self.due_dates(contract, until=until)
        return [self._ensure_visit(contract, asset, due) for asset in assets for due in dates]

    def _ensure_visit(self, contract: Contract, asset: Asset, due: date) -> Visit:
        """Write one visit, with its work order, unless it is already planned."""
        already = self.existing(contract.id, asset.id, due)
        if already is not None:
            return self._visit_from(contract, asset, due, already)
        code = self.visit_code(contract, asset, due)
        with self._store.write(ENTITY):
            # The look for a visit already planned is taken again inside the
            # write: the one above is what keeps a repeated run cheap, and this
            # one is what keeps two runs at once from planning the same day
            # twice, which no key on the table stops on its own.
            planned = self.existing(contract.id, asset.id, due)
            if planned is not None:
                return self._visit_from(contract, asset, due, planned)
            order = self._orders.create(
                code=code,
                customer_id=contract.customer_id,
                site_id=asset.site_id,
                asset_id=asset.id,
                contract_id=contract.id,
                kind="preventive",
                priority=PRIORITY_BY_CRITICALITY.get(asset.criticality, "normal"),
                summary=f"Preventive visit for {asset.code}",
                description=(
                    f"Planned from contract {contract.code}, a visit every "
                    f"{contract.pm_interval_days} days."
                ),
                reported_at=self._store.clock.now(),
            )
            visit_id = self._store.ids.new("visit")
            self._store.execute(
                "INSERT INTO maintenance_visits"
                " (id, contract_id, asset_id, work_order_id, due_on, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    visit_id,
                    contract.id,
                    asset.id,
                    order.id,
                    due.isoformat(),
                    format_instant(self._store.clock.now()),
                ),
            )
            self._store.audit(
                "maintenance.visit_planned",
                ENTITY,
                visit_id,
                {"contract_id": contract.id, "due_on": due.isoformat(), "code": code},
            )
        return Visit(
            id=visit_id,
            contract_id=contract.id,
            asset_code=asset.code,
            due_on=due.isoformat(),
            code=code,
            work_order_id=order.id,
            created=True,
        )

    def _visit_from(self, contract: Contract, asset: Asset, due: date, visit: Visit) -> Visit:
        """The visit already on file, named the way the caller reads it."""
        return Visit(
            id=visit.id,
            contract_id=contract.id,
            asset_code=asset.code,
            due_on=due.isoformat(),
            code=self._order_code(visit.work_order_id),
            work_order_id=visit.work_order_id,
            created=False,
        )

    def _zone_of(self, contract_id: str) -> str:
        """The zone the visits are read in: where the equipment they cover stands."""
        rows = self._store.query_all(
            "SELECT s.timezone AS timezone FROM contract_assets ca"
            " JOIN assets a ON a.id = ca.asset_id JOIN sites s ON s.id = a.site_id"
            " WHERE ca.contract_id = ? ORDER BY ca.asset_id LIMIT 1",
            (contract_id,),
        )
        return rows[0].text("timezone") if rows else "UTC"

    def _order_code(self, work_order_id: str) -> str:
        row = self._store.query_one("SELECT code FROM work_orders WHERE id = ?", (work_order_id,))
        return row.text("code") if row is not None else ""

    def calendar(self, contract_id: str, *, within_days: int) -> list[Visit]:
        """The planned visits falling due between today and ``within_days`` from now."""
        self._contracts.get(contract_id)
        # Today is the day where the equipment stands: a visit falling due at
        # midnight in Athens is still tomorrow for the two hours London is behind,
        # and the page that says what is coming left it out.
        today = local_day(self._store.clock.now(), self._zone_of(contract_id))
        horizon = today + timedelta(days=within_days)
        rows = self._store.query_all(
            "SELECT v.id, v.due_on, v.work_order_id, a.code AS asset_code, w.code AS order_code"
            " FROM maintenance_visits v"
            " JOIN assets a ON a.id = v.asset_id"
            " JOIN work_orders w ON w.id = v.work_order_id"
            " WHERE v.contract_id = ? AND v.due_on BETWEEN ? AND ?"
            " ORDER BY v.due_on, a.code",
            (contract_id, today.isoformat(), horizon.isoformat()),
        )
        return [
            Visit(
                id=row.text("id"),
                contract_id=contract_id,
                asset_code=row.text("asset_code"),
                due_on=row.text("due_on"),
                code=row.text("order_code"),
                work_order_id=row.text("work_order_id"),
                created=False,
            )
            for row in rows
        ]


def summarise(visits: list[Visit]) -> dict[str, int]:
    """How many visits were written and how many were already planned."""
    written = sum(1 for visit in visits if visit.created)
    return {"planned": written, "existing": len(visits) - written}
