"""The numbers a service manager asks for, kept next to the thing they measure."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import (
    LIVE_CREDIT_SQL,
    LIVE_INVOICE_AS_OF_SQL,
    LIVE_INVOICE_SQL,
    balance_sql,
)
from fieldmark.domain.reporting.profit import contract_scope, measure_costs
from fieldmark.domain.reporting.window import Window, instants
from fieldmark.domain.sql import fill

#: Minutes that could be billed: marked billable, and on a job that still stands.
#: Hours on a cancelled job used the day but earned nothing.
BILLABLE_MINUTES_SQL = (
    "sum(CASE WHEN l.billable = 1 AND w.status <> 'cancelled' THEN l.minutes ELSE 0 END)"
)

#: What labour was worth: minutes at an hourly rate, divided by the hour.
#: A rate is money per hour, so a query that multiplies minutes by it and stops
#: there reads sixty times the money, which is how the crew report read.
LABOUR_VALUE_SQL = "sum(l.minutes * l.rate_cents) / 60"


def _live(statement: str) -> str:
    """Fill a query's ``{live}`` marker with the one rule for money owed.

    ``{live_credit}`` is the rule for a credit note, so a query that counts
    credits passes through here too and a reversed note stays out of it.
    """
    return fill(
        statement,
        live=LIVE_INVOICE_SQL,
        live_as_of=LIVE_INVOICE_AS_OF_SQL,
        live_credit=LIVE_CREDIT_SQL,
    )


@dataclass(frozen=True)
class Utilisation:
    """How much of a technician's working capacity the book actually used."""

    technician_id: str
    code: str
    days: int
    capacity_minutes: int
    booked_minutes: int
    billable_minutes: int
    jobs: int

    @property
    def booked_share(self) -> float:
        return 0.0 if self.capacity_minutes == 0 else self.booked_minutes / self.capacity_minutes

    @property
    def billable_share(self) -> float:
        return 0.0 if self.booked_minutes == 0 else self.billable_minutes / self.booked_minutes


def utilisation(
    store: Store,
    technician_id: str,
    *,
    days: int,
    customer_id: str | None = None,
    until: date | None = None,
) -> Utilisation:
    """Time booked against a technician's capacity over the last ``days`` days.

    Capacity is the technician's own daily figure times the days asked for, so a
    part-timer is measured against the day they actually work. Hours spent on a
    job that was cancelled still used the day, so they count as booked; they do
    not count as billable, because nothing can be billed for them.
    """
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).get(technician_id)
    end = until or store.today()
    since = end - timedelta(days=days - 1)
    rows = store.query_all(
        fill(
            "SELECT coalesce(sum(l.minutes), 0) AS booked,"
            " coalesce({billable}, 0) AS billable,"
            " count(DISTINCT l.work_order_id) AS jobs"
            " FROM work_order_labour l"
            " JOIN work_orders w ON w.id = l.work_order_id"
            " WHERE l.technician_id = ?"
            " AND l.started_at >= ? AND l.started_at < ? AND (? IS NULL OR w.customer_id=?)",
            billable=BILLABLE_MINUTES_SQL,
        ),
        (technician_id, *instants(store, since, end), customer_id, customer_id),
    )
    row = rows[0]
    return Utilisation(
        technician_id=technician.id,
        code=technician.code,
        days=days,
        capacity_minutes=technician.daily_capacity_minutes * days,
        booked_minutes=row.integer("booked"),
        billable_minutes=row.integer("billable"),
        jobs=row.integer("jobs"),
    )


@dataclass(frozen=True)
class Margin:
    """What a contract billed, what it cost, and what was left."""

    contract_id: str
    billed_cents: int
    parts_cost_cents: int
    labour_cost_cents: int
    labour_minutes: int
    jobs: int

    @property
    def cost_cents(self) -> int:
        return self.parts_cost_cents + self.labour_cost_cents

    @property
    def margin_cents(self) -> int:
        return self.billed_cents - self.cost_cents

    @property
    def margin_share(self) -> float:
        return 0.0 if self.billed_cents == 0 else self.margin_cents / self.billed_cents


def margin(store: Store, contract_id: str, *, window: Window | None = None) -> Margin:
    """Billed against cost for one contract, counting only invoices that went out.

    A draft invoice is not money owed, so it is left out. Parts are costed at
    what they cost, labour at each technician's cost rate; a technician with no
    rate recorded contributes nothing and the report says so by leaving the
    labour figure low rather than inventing a rate. The measurement itself lives
    in :func:`fieldmark.domain.reporting.profit.measure_costs`, so the customer
    report answers with the same arithmetic.

    ``window`` measures one run of days instead of the whole agreement, on the
    same two sides as every other margin: the day the invoice went out for the
    money, and the day the job was reported for the parts and the hours. Work
    outside the window is another period's margin, not this one's.
    """
    measured = measure_costs(store, contract_scope(contract_id, window=window))
    return Margin(
        contract_id=contract_id,
        billed_cents=measured.net_billed_cents,
        parts_cost_cents=measured.parts_cost_cents,
        labour_cost_cents=measured.labour_cost_cents,
        labour_minutes=measured.labour_minutes,
        jobs=measured.jobs,
    )


@dataclass(frozen=True)
class Overdue:
    """One invoice that should have been paid by now."""

    number: str
    customer_id: str
    due_on: str
    days_late: int
    total_cents: int
    paid_cents: int
    outstanding_cents: int


def debt_items(store: Store, today: date, customer_id: str | None = None) -> list[Overdue]:
    """Keep the bill's due day on the original debt and age additions separately.

    The balance is measured once. Settled money pays the oldest debt first,
    leaving the newest portions outstanding.
    """
    day = today.isoformat()
    close = instants(store, today, today)[1]
    rows = store.query_all(
        balance_sql(
            _live(
                "SELECT i.id,i.customer_id,i.number,i.due_on,i.total_cents,{balance} AS owed"
                " FROM invoices i WHERE {live_as_of} AND i.issued_on<=? AND i.due_on IS NOT NULL"
                " AND (? IS NULL OR i.customer_id=?)"
            ),
            as_of=day,
        ),
        (day, day, day, close, day, close, day, customer_id, customer_id),
    )
    found = []
    for row in rows:
        owed = row.integer("owed")
        if owed <= 0:
            continue
        additions = store.query_all(
            """SELECT due_on,sum(amount_cents+tax_cents) AS gross
            FROM corrections WHERE invoice_id=? AND issued_on<=? GROUP BY due_on ORDER BY due_on
                DESC""",
            (row.text("id"), day),
        )
        reduced = 0
        for part in additions:
            gross = part.integer("gross") + reduced
            reduced = min(0, gross)
            if gross > 0 and owed:
                taken = min(owed, gross)
                found.append(_debt(row, today, part.text("due_on"), gross, taken))
                owed -= taken
        if owed:
            found.append(
                _debt(row, today, row.text("due_on"), row.integer("total_cents") + reduced, owed)
            )
    return found


def _debt(row: Row, today: date, due: str, total: int, owed: int) -> Overdue:
    return Overdue(
        number=row.text("number"),
        customer_id=row.text("customer_id"),
        due_on=due,
        days_late=(today - date.fromisoformat(due)).days,
        total_cents=total,
        paid_cents=total - owed,
        outstanding_cents=owed,
    )


def overdue_invoices(store: Store, customer_id: str, *, as_of: date | None = None) -> list[Overdue]:
    """Invoices past their due date with money still owed, oldest first.

    ``as_of`` reads the book as it stood that day, with the same dated balance
    rule the account report uses: a payment made since does not clear a debt
    that was already late then.
    """
    today = as_of or local_day(store.clock.now(), store.zone)
    found = [item for item in debt_items(store, today, customer_id) if item.days_late > 0]
    return sorted(found, key=lambda item: item.due_on)


@dataclass(frozen=True)
class Consumed:
    """One part, and how much of it a contract's jobs used."""

    sku: str
    name: str
    quantity: int
    cost_cents: int


def parts_consumed(store: Store, contract_id: str) -> list[Consumed]:
    """What a contract's jobs have taken off the shelves, most costly first."""
    rows = store.query_all(
        "SELECT p.sku, p.name, sum((-m.quantity)) AS quantity,"
        " sum((-m.quantity) * m.unit_cost_cents) AS cost"
        " FROM stock_moves m"
        " JOIN parts p ON p.id = m.part_id"
        " JOIN work_orders w ON w.id = m.work_order_id"
        " WHERE w.contract_id = ? AND m.kind IN ('issue','return')"
        " GROUP BY p.id ORDER BY cost DESC, p.sku",
        (contract_id,),
    )
    return [
        Consumed(
            sku=row.text("sku"),
            name=row.text("name"),
            quantity=row.integer("quantity"),
            cost_cents=row.integer("cost"),
        )
        for row in rows
    ]


@dataclass(frozen=True)
class JobCost:
    """What one job earned, what it cost, and what was left on it."""

    code: str
    billed_cents: int
    labour_value_cents: int
    parts_cost_cents: int
    parts_charged_cents: int

    @property
    def cost_cents(self) -> int:
        return self.parts_cost_cents

    @property
    def margin_cents(self) -> int:
        return self.billed_cents - self.cost_cents

    @property
    def margin_share(self) -> float:
        return 0.0 if self.billed_cents == 0 else self.margin_cents / self.billed_cents


def job_cost(store: Store, work_order_id: str) -> JobCost:
    """Billed against parts cost for one job, with the labour it carried.

    Only invoices that went out are counted; a draft is not money owed. Parts
    are costed at what they cost, so the margin is the real one rather than the
    marked-up figure the customer sees.
    """
    from fieldmark.domain.workorders import WorkOrderRepository

    order = WorkOrderRepository(store).get(work_order_id)
    billed = store.query_one(
        _live(
            "SELECT coalesce(sum(l.amount_cents), 0) AS billed FROM charge_lines l"
            " JOIN invoices i ON i.id = l.invoice_id"
            " WHERE l.work_order_id = ? AND {live}"
        ),
        (work_order_id,),
    )
    parts = store.query_one(
        "SELECT coalesce(sum((-m.quantity) * m.unit_cost_cents), 0) AS cost"
        " FROM stock_moves m JOIN parts p ON p.id = m.part_id"
        " WHERE m.work_order_id = ? AND m.kind IN ('issue','return')",
        (work_order_id,),
    )
    charged = store.query_one(
        _live(
            "SELECT coalesce(sum(l.amount_cents), 0) AS charged FROM charge_lines l"
            " JOIN invoices i ON i.id = l.invoice_id"
            " WHERE l.work_order_id = ? AND l.kind = 'parts'"
            " AND {live}"
        ),
        (work_order_id,),
    )
    labour = store.query_one(
        fill(
            "SELECT coalesce({labour_value}, 0) AS value FROM work_order_labour l"
            " WHERE l.work_order_id = ? AND l.billable = 1",
            labour_value=LABOUR_VALUE_SQL,
        ),
        (work_order_id,),
    )
    credited = store.query_one(
        _live(
            "SELECT coalesce(sum(c.amount_cents-c.tax_cents), 0) AS credited FROM credit_notes c"
            " WHERE c.invoice_id IN ("
            " SELECT i.id FROM invoices i JOIN invoice_lines l ON l.invoice_id = i.id"
            " WHERE l.work_order_id = ? AND {live}) AND {live_credit}"
        ),
        (work_order_id,),
    )
    gross = billed.integer("billed") if billed is not None else 0
    return JobCost(
        code=order.code,
        billed_cents=max(0, gross - (credited.integer("credited") if credited else 0)),
        labour_value_cents=labour.integer("value") if labour is not None else 0,
        parts_cost_cents=parts.integer("cost") if parts is not None else 0,
        parts_charged_cents=charged.integer("charged") if charged is not None else 0,
    )


BUCKETS: tuple[tuple[int | None, int | None], ...] = (
    (None, 0),
    (1, 30),
    (31, 60),
    (61, 90),
    (91, None),
)


def aged_debt(
    store: Store, *, customer_id: str | None = None, as_of: date | None = None
) -> dict[str, int]:
    """Money owed, split into how late it is.

    The buckets are the ones a bookkeeper asks for: current, then 30, 60 and 90
    days past due. Anything later than 90 days sits in the last bucket. ``as_of``
    reads the book as it stood that day: only money received, and credits
    issued, by then count against an invoice.
    """
    today = as_of or local_day(store.clock.now(), store.zone)
    totals = {_bucket_label(bucket): 0 for bucket in BUCKETS}
    for item in debt_items(store, today, customer_id):
        label = _bucket_label(_bucket_for(item.days_late))
        totals[label] += item.outstanding_cents
    return totals


def bucket_labels() -> tuple[str, ...]:
    """The age bands a debt is split into, in the order a person reads them."""
    return tuple(_bucket_label(bucket) for bucket in BUCKETS)


def _bucket_for(days_late: int) -> tuple[int | None, int | None]:
    """Which bucket a lateness belongs to; money not yet due has its own."""
    if days_late <= 0:
        return BUCKETS[0]
    for bucket in BUCKETS[1:]:
        low, high = bucket
        if low is not None and days_late >= low and (high is None or days_late <= high):
            return bucket
    return BUCKETS[-1]


def _bucket_label(bucket: tuple[int | None, int | None]) -> str:
    low, high = bucket
    if low is None:
        return "not due"
    if high is None:
        return f"{low}+ days late"
    return f"{low}-{high} days late"
