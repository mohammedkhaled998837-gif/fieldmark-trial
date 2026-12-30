"""What the quotes that became work actually left.

The win-rate page counts the quotes that came back signed and the revisions page
says what the second round did to the price; neither says whether the price was
any good. This follows each accepted quote into the job it opened and sets the
price that was agreed against the parts and the hours the job turned out to
take, so a price that looked fine and cost the trade money reads as a line.

The cost comes from ``job_cost``, the same reading the job page uses, so a
quote's figure and its job's figure cannot disagree. A quote that never opened a
job is left out: there is nothing to measure it against yet.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost
from fieldmark.domain.reporting.window import Window, instants
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class QuoteMargin:
    """One accepted quote, its price, and what the job it opened cost."""

    number: str
    customer_code: str
    work_order_code: str
    quoted_cents: int
    cost_cents: int
    margin_cents: int = field(init=False)
    margin_bp: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin and its share as fields, so the JSON carries them."""
        margin = self.quoted_cents - self.cost_cents
        object.__setattr__(self, "margin_cents", margin)
        object.__setattr__(
            self,
            "margin_bp",
            0 if self.quoted_cents == 0 else divide_rounded(10_000 * margin, self.quoted_cents),
        )


@dataclass(frozen=True)
class QuoteMarginReport:
    """Every accepted quote that opened a job in the window, thinnest first."""

    since: str
    until: str
    rows: list[QuoteMargin] = field(default_factory=list)

    @property
    def quoted_cents(self) -> int:
        """What the quotes listed were priced at."""
        return sum(row.quoted_cents for row in self.rows)

    @property
    def cost_cents(self) -> int:
        """What the work they opened cost."""
        return sum(row.cost_cents for row in self.rows)

    @property
    def margin_cents(self) -> int:
        """What the prices left between them."""
        return sum(row.margin_cents for row in self.rows)


def quote_margins(store: Store, *, window: Window | None = None) -> QuoteMarginReport:
    """Read the accepted quotes that became work and price them against it."""
    rows = store.query_all(
        "SELECT q.number AS number, c.code AS customer_code,"
        " q.work_order_id AS work_order_id,"
        " coalesce(sum(l.amount_cents), 0) AS quoted"
        " FROM quotes q JOIN quote_lines l ON l.quote_id = q.id"
        " JOIN customers c ON c.id = q.customer_id"
        " WHERE q.work_order_id IS NOT NULL"
        " AND (? IS NULL OR (q.created_at >= ? AND q.created_at < ?))"
        " GROUP BY q.id, q.number, c.code, q.work_order_id",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    found = []
    for row in rows:
        cost = job_cost(store, row.text("work_order_id"))
        found.append(
            QuoteMargin(
                number=row.text("number"),
                customer_code=row.text("customer_code"),
                work_order_code=orders.get(row.text("work_order_id")).code,
                quoted_cents=row.integer("quoted"),
                cost_cents=cost.parts_cost_cents + cost.labour_value_cents,
            )
        )
    found.sort(key=lambda row: (row.margin_bp, row.number))
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return QuoteMarginReport(since=since, until=until, rows=found)
