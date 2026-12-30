"""What a customer is worth: what they were billed, less what serving them cost.

A margin per contract answers a question about one agreement. The same question
asked across the book is how a manager decides where to spend the next hour,
and it has to be answered with the same arithmetic: the parts a job took at what
they cost, the labour at each technician's rate, and the credit notes taken off
the bill. ``measure_costs`` holds that arithmetic; ``margin`` and this report
both read it.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import LIVE_CREDIT_SQL, LIVE_INVOICE_SQL
from fieldmark.domain.reporting.window import Window
from fieldmark.domain.sql import fill
from fieldmark.money import divide_rounded

#: The day range a report is measured over, when it is measured over one. The
#: money side reads the day the invoice went out; the cost side reads the day
#: the job was reported, because that is when the parts and hours were spent.
INVOICE_WINDOW = " AND i.issued_on BETWEEN ? AND ?"
WORK_WINDOW = " AND w.reported_at >= ? AND w.reported_at < ?"


@dataclass(frozen=True)
class Scope:
    """The filters one measurement runs through, one per kind of query below."""

    invoice: str
    invoice_parameters: tuple[str, ...]
    work: str
    work_parameters: tuple[str, ...]
    invoice_window: str = ""
    invoice_window_parameters: tuple[str, ...] = ()
    work_window: str = ""
    work_window_parameters: tuple[str, ...] = ()


def contract_scope(contract_id: str, *, window: Window | None = None) -> Scope:
    """One contract's own jobs and the lines billed against it."""
    return _with_window(
        Scope(
            invoice="(l.contract_id = ? OR w.contract_id = ?)",
            invoice_parameters=(contract_id, contract_id),
            work="w.contract_id = ?",
            work_parameters=(contract_id,),
        ),
        window,
    )


def customer_scope(customer_id: str, *, window: Window | None = None) -> Scope:
    """Everything on a customer's account."""
    return _with_window(
        Scope(
            invoice="i.customer_id = ?",
            invoice_parameters=(customer_id,),
            work="w.customer_id = ?",
            work_parameters=(customer_id,),
        ),
        window,
    )


def _with_window(scope: Scope, span: Window | None) -> Scope:
    """Add the day range to a scope, on both the money and the cost side."""
    if span is None:
        return scope
    return replace(
        scope,
        invoice_window=INVOICE_WINDOW,
        invoice_window_parameters=(span.since, span.until),
        work_window=WORK_WINDOW,
        work_window_parameters=(span.opens_at, span.closes_before),
    )


@dataclass(frozen=True)
class Costs:
    """Billed, credited and spent, in the one shape every margin is built from."""

    billed_cents: int
    credited_cents: int
    parts_cost_cents: int
    labour_cost_cents: int
    labour_minutes: int
    jobs: int

    @property
    def net_billed_cents(self) -> int:
        """What was billed after the credit notes, never below zero."""
        return max(0, self.billed_cents - self.credited_cents)

    @property
    def cost_cents(self) -> int:
        return self.parts_cost_cents + self.labour_cost_cents

    @property
    def margin_cents(self) -> int:
        return self.net_billed_cents - self.cost_cents

    @property
    def margin_share(self) -> float:
        return 0.0 if self.net_billed_cents == 0 else self.margin_cents / self.net_billed_cents


def measure_costs(store: Store, scope: Scope) -> Costs:
    """Billed, credited, parts and labour for whatever the scope selects.

    Only invoices that went out count as billed, so a draft is not revenue and a
    void is not a sale. A credit is counted once per invoice, never once per
    line. Labour is costed at each technician's own rate, and a technician with
    no rate recorded contributes nothing rather than an invented figure.
    """
    billed = store.query_one(
        fill(
            "SELECT coalesce(sum(l.amount_cents), 0) AS billed FROM invoice_lines l"
            " JOIN invoices i ON i.id = l.invoice_id"
            " LEFT JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE {live} AND {invoice}{window}",
            live=LIVE_INVOICE_SQL,
            invoice=scope.invoice,
            window=scope.invoice_window,
        ),
        scope.invoice_parameters + scope.invoice_window_parameters,
    )
    credited = store.query_one(
        fill(
            "SELECT coalesce(sum(c.amount_cents), 0) AS credited FROM credit_notes c"
            " WHERE c.invoice_id IN ("
            " SELECT i.id FROM invoices i JOIN invoice_lines l ON l.invoice_id = i.id"
            " LEFT JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE {live} AND {invoice}{window}) AND {live_credit}",
            live=LIVE_INVOICE_SQL,
            live_credit=LIVE_CREDIT_SQL,
            invoice=scope.invoice,
            window=scope.invoice_window,
        ),
        scope.invoice_parameters + scope.invoice_window_parameters,
    )
    parts = store.query_one(
        fill(
            "SELECT coalesce(sum(abs(m.quantity) * p.unit_cost_cents), 0) AS cost"
            " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
            " JOIN work_orders w ON w.id = m.work_order_id"
            " WHERE m.kind = 'issue' AND {work}{window}",
            work=scope.work,
            window=scope.work_window,
        ),
        scope.work_parameters + scope.work_window_parameters,
    )
    labour = store.query_one(
        fill(
            "SELECT coalesce(sum(l.minutes * t.cost_rate_cents) / 60, 0) AS cost,"
            " coalesce(sum(l.minutes), 0) AS minutes,"
            " count(DISTINCT l.work_order_id) AS jobs"
            " FROM work_order_labour l JOIN technicians t ON t.id = l.technician_id"
            " JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE {work}{window}",
            work=scope.work,
            window=scope.work_window,
        ),
        scope.work_parameters + scope.work_window_parameters,
    )
    return Costs(
        billed_cents=_value(billed, "billed"),
        credited_cents=_value(credited, "credited"),
        parts_cost_cents=_value(parts, "cost"),
        labour_cost_cents=_value(labour, "cost"),
        labour_minutes=_value(labour, "minutes"),
        jobs=_value(labour, "jobs"),
    )


def _value(row: object, column: str) -> int:
    return 0 if row is None else row.integer(column)  # type: ignore[attr-defined]


@dataclass(frozen=True)
class CustomerProfit:
    """One customer's account, measured the way a contract's margin is."""

    customer_id: str
    code: str
    name: str
    costs: Costs

    @property
    def margin_cents(self) -> int:
        return self.costs.margin_cents

    @property
    def margin_share(self) -> float:
        return self.costs.margin_share


@dataclass(frozen=True)
class MarginBand:
    """One band of margin, the accounts in it and the money they carried."""

    band: str
    accounts: int
    billed_cents: int
    margin_cents: int
    share_bp: int


MARGIN_BANDS = (
    ("losing", -100_000, -1),
    ("thin", 0, 999),
    ("fair", 1000, 2499),
    ("healthy", 2500, 100_000),
)


def _margin_band(share_bp: int) -> str:
    """Which band a margin share falls in."""
    for name, low, high in MARGIN_BANDS:
        if low <= share_bp <= high:
            return name
    return "healthy"


def margins_by_band(rows: Sequence[CustomerProfit | ContractProfit]) -> list[MarginBand]:
    """Gather the accounts by the margin they left, the losing ones first.

    A ranked list says which customer to look at. The bands say how much of the
    book is losing money, which is the difference between one bad account and a
    price list that stopped covering the work.
    """
    order = {name: index for index, (name, _, _) in enumerate(MARGIN_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in rows:
        share_bp = round(row.margin_share * 10_000)
        band = _margin_band(share_bp)
        seen = gathered.setdefault(band, {"accounts": 0, "billed": 0, "margin": 0})
        seen["accounts"] += 1
        seen["billed"] += row.costs.net_billed_cents
        seen["margin"] += row.margin_cents
    bands = [
        MarginBand(
            band=name,
            accounts=counts["accounts"],
            billed_cents=counts["billed"],
            margin_cents=counts["margin"],
            share_bp=0
            if counts["billed"] == 0
            else round(10_000 * counts["margin"] / counts["billed"]),
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class ContractProfit:
    """One contract's account, measured the way its margin report measures it."""

    contract_id: str
    code: str
    customer_code: str
    costs: Costs

    @property
    def margin_cents(self) -> int:
        return self.costs.margin_cents

    @property
    def margin_share(self) -> float:
        return self.costs.margin_share


def _ranked(
    store: Store, *, query: str, scope_of: Callable[[str], Scope]
) -> list[tuple[Row, Costs]]:
    """Measure whatever a query lists, keep the ones with something to rank.

    Both rankings below are the same question about a different subject, so the
    measuring, the dropping of empty subjects and the ordering live here once.
    """
    measured = [
        (row, measure_costs(store, scope_of(row.text("subject")))) for row in store.query_all(query)
    ]
    kept = [(row, costs) for row, costs in measured if costs.billed_cents or costs.cost_cents]
    return sorted(kept, key=lambda pair: (-pair[1].margin_cents, pair[0].text("code")))


def profit_by_customer(store: Store, *, window: Window | None = None) -> list[CustomerProfit]:
    """Every customer with money on the book, the best margin first.

    The figures come from the same measurement a contract margin uses, run once
    per customer, so the two reports can never disagree about a customer's own
    jobs. A customer with nothing billed and nothing spent is left out: there is
    no margin to rank. A window measures money by the day the invoice went out
    and cost by the day the job was reported.
    """
    ranked = _ranked(
        store,
        query=(
            "SELECT c.id AS subject, c.code AS code, c.name AS name FROM customers c"
            " WHERE EXISTS (SELECT 1 FROM invoices i WHERE i.customer_id = c.id)"
            " OR EXISTS (SELECT 1 FROM work_orders w WHERE w.customer_id = c.id)"
            " ORDER BY c.code"
        ),
        scope_of=lambda subject: customer_scope(subject, window=window),
    )
    return [
        CustomerProfit(
            customer_id=row.text("subject"),
            code=row.text("code"),
            name=row.text("name"),
            costs=costs,
        )
        for row, costs in ranked
    ]


def profit_by_contract(store: Store, *, window: Window | None = None) -> list[ContractProfit]:
    """Every contract with money or cost against it, the best margin first.

    The same measurement, asked one contract at a time, so a contract's place in
    this list matches what ``report margin`` says about it.
    """
    ranked = _ranked(
        store,
        query=(
            "SELECT s.id AS subject, s.code AS code, c.code AS customer FROM service_contracts s"
            " JOIN customers c ON c.id = s.customer_id ORDER BY s.code"
        ),
        scope_of=lambda subject: contract_scope(subject, window=window),
    )
    return [
        ContractProfit(
            contract_id=row.text("subject"),
            code=row.text("code"),
            customer_code=row.text("customer"),
            costs=costs,
        )
        for row, costs in ranked
    ]


@dataclass(frozen=True)
class CustomerMargin:
    """One account's contracts added up, measured the way the margin report measures them."""

    customer_code: str
    contracts: int
    billed_cents: int
    credited_cents: int
    parts_cost_cents: int
    labour_cost_cents: int
    margin_cents: int
    margin_bp: int


def margins_by_customer(rows: Sequence[ContractProfit]) -> list[CustomerMargin]:
    """Gather the contracts under the account that holds them, thinnest margin first.

    One row per contract is what a renewal meeting works from. The same rows by
    account answer the question the account manager asks: three contracts that
    each look fine and together lose money are an account to reprice, and the
    contract list cannot show it. Every contract lands in exactly one account.
    """
    gathered: dict[str, list[ContractProfit]] = {}
    for row in rows:
        gathered.setdefault(row.customer_code, []).append(row)
    accounts = []
    for code, contracts in gathered.items():
        billed = sum(item.costs.net_billed_cents for item in contracts)
        margin = sum(item.margin_cents for item in contracts)
        accounts.append(
            CustomerMargin(
                customer_code=code,
                contracts=len(contracts),
                billed_cents=billed,
                credited_cents=sum(item.costs.credited_cents for item in contracts),
                parts_cost_cents=sum(item.costs.parts_cost_cents for item in contracts),
                labour_cost_cents=sum(item.costs.labour_cost_cents for item in contracts),
                margin_cents=margin,
                margin_bp=0 if billed == 0 else divide_rounded(10_000 * margin, billed),
            )
        )
    accounts.sort(key=lambda item: (item.margin_bp, item.customer_code))
    return accounts
