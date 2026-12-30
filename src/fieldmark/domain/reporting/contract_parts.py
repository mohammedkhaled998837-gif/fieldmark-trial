"""What the parts under each contract cost, what they were billed at, and the gap.

A contract carries a parts markup, and the margin page folds parts into one cost
figure. The question a service manager asks next is narrower: on this agreement,
did the parts earn their markup or were they handed over at cost. Two figures per
contract answer it - what the parts cost the shelf, and what the customer was
charged for them - and the difference is what the markup actually kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import _live
from fieldmark.domain.reporting.window import Window, instants


@dataclass(frozen=True)
class ContractParts:
    """One contract's parts over the window: cost, charge, and what was kept."""

    code: str
    customer_code: str
    units: int
    cost_cents: int
    charged_cents: int
    markup_cents: int = field(init=False)
    markup_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the markup as fields, so the JSON carries them."""
        kept = self.charged_cents - self.cost_cents
        object.__setattr__(self, "markup_cents", kept)
        object.__setattr__(
            self,
            "markup_bp",
            0 if self.cost_cents == 0 else round(10_000 * kept / self.cost_cents),
        )


@dataclass(frozen=True)
class ContractPartsReport:
    """Every contract the window fitted parts under, the worst markup first."""

    since: str
    until: str
    rows: list[ContractParts] = field(default_factory=list)

    @property
    def cost_cents(self) -> int:
        """What the parts cost the shelf."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def charged_cents(self) -> int:
        """What the customers were charged for them."""
        return sum(row.charged_cents for row in self.rows)

    @property
    def markup_cents(self) -> int:
        """What the markup kept."""
        return sum(row.markup_cents for row in self.rows)

    @property
    def markup_bp(self) -> int:
        """The markup as a share of cost, in basis points."""
        if self.cost_cents == 0:
            return 0
        return round(10_000 * self.markup_cents / self.cost_cents)


def contract_parts(store: Store, *, window: Window) -> ContractPartsReport:
    """Read each contract's parts cost against what it billed for them.

    Parts are counted where they were fitted: a stock move of kind issue against
    a job under the contract, at the catalogue cost. The charge is the parts line
    the invoice raised for the same job, so a contract that fits parts and never
    bills them shows a negative markup rather than a quiet zero.
    """
    rows = store.query_all(
        _live(
            "WITH fitted AS ("
            "  SELECT w.contract_id AS contract_id, sum(abs(m.quantity)) AS units,"
            "    sum(abs(m.quantity) * p.unit_cost_cents) AS cost"
            "  FROM stock_moves m"
            "  JOIN parts p ON p.id = m.part_id"
            "  JOIN work_orders w ON w.id = m.work_order_id"
            "  WHERE w.contract_id IS NOT NULL AND m.kind = 'issue'"
            "  AND m.recorded_at >= ? AND m.recorded_at < ?"
            "  GROUP BY w.contract_id"
            "), charged AS ("
            "  SELECT coalesce(l.contract_id, w.contract_id) AS contract_id,"
            "    sum(l.amount_cents) AS amount"
            "  FROM invoice_lines l"
            "  JOIN invoices i ON i.id = l.invoice_id"
            "  LEFT JOIN work_orders w ON w.id = l.work_order_id"
            "  WHERE l.kind = 'parts' AND i.issued_on IS NOT NULL"
            "  AND i.issued_on BETWEEN ? AND ? AND {live}"
            "  GROUP BY coalesce(l.contract_id, w.contract_id)"
            ") SELECT c.code AS code, cu.code AS customer_code,"
            " coalesce(f.units, 0) AS units, coalesce(f.cost, 0) AS cost,"
            " coalesce(ch.amount, 0) AS charged"
            " FROM service_contracts c"
            " JOIN customers cu ON cu.id = c.customer_id"
            " LEFT JOIN fitted f ON f.contract_id = c.id"
            " LEFT JOIN charged ch ON ch.contract_id = c.id"
            " WHERE f.contract_id IS NOT NULL OR ch.contract_id IS NOT NULL"
        ),
        (
            *instants(store, window.start, window.end),
            window.start.isoformat(),
            window.end.isoformat(),
        ),
    )
    found = [
        ContractParts(
            code=row.text("code"),
            customer_code=row.text("customer_code"),
            units=row.integer("units"),
            cost_cents=row.integer("cost"),
            charged_cents=row.integer("charged"),
        )
        for row in rows
    ]
    found.sort(key=lambda row: (row.markup_bp, row.code))
    return ContractPartsReport(
        since=window.start.isoformat(), until=window.end.isoformat(), rows=found
    )
