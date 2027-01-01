"""What each contract billed, what the work under it cost, and what was left.

The job page says what one job earned and the technician page says whose work
pays for itself. Neither answers the question a service manager asks about an
agreement: is this contract worth keeping. The answer is three figures per
contract - what the customer was billed, what the hands cost, what the parts
cost - and the difference between them.

The bill is counted from the invoice lines the contract's jobs raised, so a
contract-fee line and a job line land on the same contract. Labour is costed at
the technician's own rate, not at what the customer was charged, because the
margin is what the business kept rather than what it asked for.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import _live
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class ContractMargin:
    """One contract's money over the window, and what the work cost."""

    code: str
    customer_code: str
    jobs: int
    billed_cents: int
    labour_cost_cents: int
    parts_cost_cents: int
    margin_cents: int = field(init=False)
    margin_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and its share as fields, so the JSON carries them."""
        margin = self.billed_cents - self.labour_cost_cents - self.parts_cost_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "margin_bp",
            0 if self.billed_cents == 0 else round(10_000 * margin / self.billed_cents),
        )


@dataclass(frozen=True)
class ContractMarginReport:
    """Every contract the window billed or cost, the worst margin first."""

    since: str
    until: str
    rows: list[ContractMargin] = field(default_factory=list)

    @property
    def billed_cents(self) -> int:
        """What the contracts billed."""
        return sum(row.billed_cents for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What the work under them cost."""
        return sum(row.labour_cost_cents + row.parts_cost_cents for row in self.rows)

    @property
    def margin_cents(self) -> int:
        """What was left of the bill."""
        return sum(row.margin_cents for row in self.rows)

    @property
    def margin_bp(self) -> int:
        """The book's margin on contract work, in basis points."""
        if self.billed_cents == 0:
            return 0
        return round(10_000 * self.margin_cents / self.billed_cents)


def contract_margins(store: Store, *, window: Window) -> ContractMarginReport:
    """Read each contract's bill and its cost over the window, worst margin first.

    A contract that billed nothing in the window but cost something is kept in
    the list with a zero bill, because that is the row worth seeing: the work was
    done and the customer has not been charged for it.
    """
    rows = store.query_all(
        _live(
            "WITH bill AS ("
            "  SELECT coalesce(l.contract_id, w.contract_id) AS contract_id,"
            "    coalesce(sum(l.amount_cents), 0) AS amount"
            "  FROM charge_lines l"
            "  JOIN invoices i ON i.id = l.invoice_id"
            "  LEFT JOIN work_orders w ON w.id = l.work_order_id"
            "  WHERE l.issued_on IS NOT NULL AND l.issued_on BETWEEN ? AND ?"
            " "
            "  GROUP BY coalesce(l.contract_id, w.contract_id)"
            "), credits AS ("
            " SELECT refs.contract_id,sum(c.amount_cents-c.tax_cents) AS amount"
            " FROM credit_events c JOIN ("
            " SELECT DISTINCT l.invoice_id,coalesce(l.contract_id,w.contract_id) AS contract_id"
            " FROM invoice_lines l LEFT JOIN work_orders w ON w.id=l.work_order_id"
            " ) refs ON refs.invoice_id=c.invoice_id WHERE c.issued_on BETWEEN ? AND ?"
            " GROUP BY refs.contract_id"
            "), hand_cost AS ("
            "  SELECT w.contract_id AS contract_id,"
            "    coalesce(sum(l.minutes * l.cost_rate_cents) / 60, 0) AS cost,"
            "    count(DISTINCT w.id) AS jobs"
            "  FROM labour_postings l"
            "  JOIN work_orders w ON w.id = l.work_order_id"
            "  JOIN technicians t ON t.id = l.technician_id"
            "  WHERE w.contract_id IS NOT NULL"
            "  AND l.started_at>=? AND l.started_at<?"
            "  GROUP BY w.contract_id"
            "), part_cost AS ("
            "  SELECT w.contract_id AS contract_id,"
            "    coalesce(sum((-m.quantity) * m.unit_cost_cents), 0) AS cost"
            "  FROM stock_moves m"
            "  JOIN parts p ON p.id = m.part_id"
            "  JOIN work_orders w ON w.id = m.work_order_id"
            "  WHERE w.contract_id IS NOT NULL AND m.kind IN ('issue','return')"
            "  AND m.recorded_at>=? AND m.recorded_at<?"
            "  GROUP BY w.contract_id"
            ") SELECT c.code AS code, cu.code AS customer_code,"
            " coalesce(lb.jobs, 0) AS jobs,"
            " coalesce(b.amount, 0)-coalesce(cr.amount,0) AS billed,"
            " coalesce(lb.cost, 0) AS labour_cost,"
            " coalesce(pt.cost, 0) AS parts_cost"
            " FROM service_contracts c"
            " JOIN customers cu ON cu.id = c.customer_id"
            " LEFT JOIN credits cr ON cr.contract_id=c.id"
            " LEFT JOIN bill b ON b.contract_id = c.id"
            " LEFT JOIN hand_cost lb ON lb.contract_id = c.id"
            " LEFT JOIN part_cost pt ON pt.contract_id = c.id"
            " WHERE cr.contract_id IS NOT NULL OR b.contract_id IS NOT NULL"
            " OR lb.contract_id IS NOT NULL"
            " OR pt.contract_id IS NOT NULL"
        ),
        (
            window.start.isoformat(),
            window.end.isoformat(),
            window.start.isoformat(),
            window.end.isoformat(),
            *instants(store, window.start, window.end),
            *instants(store, window.start, window.end),
        ),
    )
    found = [
        ContractMargin(
            code=row.text("code"),
            customer_code=row.text("customer_code"),
            jobs=row.integer("jobs"),
            billed_cents=row.integer("billed"),
            labour_cost_cents=row.integer("labour_cost"),
            parts_cost_cents=row.integer("parts_cost"),
        )
        for row in rows
    ]
    found.sort(key=lambda row: (row.margin_bp, row.code))
    return ContractMarginReport(
        since=window.start.isoformat(), until=window.end.isoformat(), rows=found
    )
