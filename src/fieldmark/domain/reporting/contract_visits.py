"""What one visit under a contract is worth, and what it costs.

`report margin` says what a contract left over a year, and a contract with two
visits in it and one with forty look the same on that page once the hours are
added up. The number a renewal meeting argues about is smaller: what the fee
pays for each visit the customer actually got, against what attending it cost.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.profit import ContractProfit, profit_by_contract
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class VisitValue:
    """One contract's fee and cost, spread over the visits it was given."""

    code: str
    customer_code: str
    visits: int
    billed_cents: int
    cost_cents: int
    margin_cents: int
    fee_per_visit_cents: int
    cost_per_visit_cents: int


@dataclass(frozen=True)
class VisitReport:
    """Every contract that was visited or billed, thinnest fee per visit first."""

    since: str
    until: str
    rows: list[VisitValue] = field(default_factory=list)

    @property
    def visits(self) -> int:
        """Visits counted across the contracts listed."""
        return sum(row.visits for row in self.rows)


def visit_values(store: Store, *, window: Window | None = None) -> VisitReport:
    """The fee and the cost of a contract, divided by the visits it carried.

    A contract with no visit in the window is left out: dividing a fee by no
    visits is not a number a renewal can argue about, and the contract pages
    already name it. A visit is a job closed under the contract, so the same
    visit is counted once however many technicians attended it.
    """
    profits: list[ContractProfit] = profit_by_contract(store, window=window)
    visits = {
        row.text("code"): row.integer("visits")
        for row in store.query_all(
            "SELECT c.code AS code, count(*) AS visits FROM work_orders w"
            " JOIN service_contracts c ON c.id = w.contract_id"
            " WHERE w.completed_at IS NOT NULL AND w.contract_id IS NOT NULL"
            " AND (? IS NULL OR (w.completed_at >= ? AND w.completed_at < ?))"
            " GROUP BY c.code",
            (
                None if window is None else window.since,
                *(
                    instants(store, window.start, window.end)
                    if window is not None
                    else (None, None)
                ),
            ),
        )
    }
    found = []
    for profit in profits:
        counted = visits.get(profit.code, 0)
        if counted == 0:
            continue
        cost = profit.costs.parts_cost_cents + profit.costs.labour_cost_cents
        billed = profit.costs.net_billed_cents
        found.append(
            VisitValue(
                code=profit.code,
                customer_code=profit.customer_code,
                visits=counted,
                billed_cents=billed,
                cost_cents=cost,
                margin_cents=profit.margin_cents,
                fee_per_visit_cents=round(billed / counted),
                cost_per_visit_cents=round(cost / counted),
            )
        )
    found.sort(key=lambda row: (row.fee_per_visit_cents - row.cost_per_visit_cents, row.code))
    return VisitReport(
        since="" if window is None else window.since,
        until="" if window is None else window.until,
        rows=found,
    )
