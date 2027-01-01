"""Looking over the book for records that cannot be right.

Nothing here is a policy: each rule is a fact the data can contradict. A closed
job with no labour on it, an invoice with no lines, an active contract covering
nothing, an active technician with no skill recorded, or a part under its
reorder point with nobody to buy it from. The list is short on purpose, and each
finding names the record so the person reading can go straight to it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import (
    ADJUSTMENT_SQL,
    CREDITED_CENTS_SQL,
    PAID_CENTS_SQL,
    REFUNDED_CENTS_SQL,
    SETTLED_CENTS_SQL,
    cash_sql,
    not_void_sql,
)
from fieldmark.domain.sql import fill


@dataclass(frozen=True)
class Finding:
    """One record that contradicts one rule."""

    rule: str
    reference: str
    detail: str


@dataclass(frozen=True)
class CheckReport:
    """Everything the rules found, grouped by rule."""

    findings: list[Finding] = field(default_factory=list)

    @property
    def rules(self) -> dict[str, int]:
        """How many findings each rule produced."""
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.rule] = counts.get(finding.rule, 0) + 1
        return counts


# The statements are written out in full, so nothing is assembled at runtime.
RULES: tuple[tuple[str, str], ...] = (
    (
        "closed job with no labour",
        "SELECT code AS reference, status AS detail FROM work_orders w"
        " WHERE w.status IN ('completed', 'invoiced')"
        " AND NOT EXISTS (SELECT 1 FROM work_order_labour l WHERE l.work_order_id = w.id)"
        " ORDER BY code",
    ),
    (
        "invoice with no lines",
        fill(
            "SELECT number AS reference, status AS detail FROM invoices i"
            " WHERE {not_void}"
            " AND NOT EXISTS (SELECT 1 FROM invoice_lines l WHERE l.invoice_id = i.id)"
            " ORDER BY number",
            not_void=not_void_sql(),
        ),
    ),
    (
        "active contract covering nothing",
        "SELECT code AS reference, ends_on AS detail FROM service_contracts c"
        " WHERE c.status = 'active'"
        " AND NOT EXISTS (SELECT 1 FROM contract_assets a WHERE a.contract_id = c.id)"
        " ORDER BY code",
    ),
    (
        "active technician with no skill",
        "SELECT code AS reference, name AS detail FROM technicians t"
        " WHERE t.status = 'active'"
        " AND NOT EXISTS (SELECT 1 FROM technician_skills s WHERE s.technician_id = t.id)"
        " ORDER BY code",
    ),
    (
        "invoice settled above its total",
        fill(
            "SELECT i.number AS reference,"
            " cast({settled} - i.total_cents - {change} AS TEXT) || ' cents over' AS detail"
            " FROM invoices i WHERE {not_void} AND {settled} > i.total_cents"
            " + (SELECT coalesce(sum(max(0,a.amount_cents+a.tax_cents)),0)"
            " FROM corrections a WHERE a.invoice_id=i.id)"
            " + (SELECT coalesce(sum(c.amount_cents),0) FROM credit_notes c"
            " WHERE c.invoice_id=i.id AND c.reversed_at IS NULL AND c.issued_on>="
            " (SELECT max(p.received_on) FROM payment_events p WHERE p.invoice_id=i.id))"
            " ORDER BY i.number",
            not_void=not_void_sql(),
            settled=SETTLED_CENTS_SQL,
            change=ADJUSTMENT_SQL,
        ),
    ),
    (
        "contract period billed twice",
        fill(
            "SELECT p.contract_id AS reference,"
            " p.period_start || ' to ' || p.period_end AS detail"
            " FROM invoice_periods p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} AND EXISTS ("
            " SELECT 1 FROM invoice_periods o JOIN invoices j ON j.id = o.invoice_id"
            " WHERE o.contract_id = p.contract_id AND o.id <> p.id AND {not_void_other}"
            " AND o.period_start < p.period_end AND p.period_start < o.period_end)"
            " ORDER BY p.period_start",
            not_void=not_void_sql(),
            not_void_other=not_void_sql("j"),
        ),
    ),
    (
        "credit notes above what was billed",
        fill(
            "SELECT i.number AS reference,"
            " cast({credited} - i.total_cents - {change} AS TEXT) || ' cents over' AS detail"
            " FROM invoices i WHERE {not_void} AND {credited} > i.total_cents + {change}"
            " ORDER BY i.number",
            credited=CREDITED_CENTS_SQL,
            change=ADJUSTMENT_SQL,
            not_void=not_void_sql(),
        ),
    ),
    (
        "refund dated before its invoice",
        fill(
            "SELECT i.number AS reference, r.paid_on || ' before ' || i.issued_on AS detail"
            " FROM refund_events r JOIN invoices i ON i.id = r.invoice_id"
            " WHERE {not_void} AND i.issued_on IS NOT NULL AND r.paid_on < i.issued_on"
            " ORDER BY i.number",
            not_void=not_void_sql(),
        ),
    ),
    (
        "payment on a void invoice",
        fill(
            "SELECT i.number AS reference, p.received_on AS detail FROM payment_events p"
            " JOIN invoices i ON i.id = p.invoice_id WHERE NOT {cash}"
            " ORDER BY i.number",
            cash=cash_sql(),
        ),
    ),
    (
        "refund above the money received",
        fill(
            "SELECT i.number AS reference, cast({refunded} - {paid} AS TEXT) || ' cents over'"
            " AS detail FROM invoices i WHERE {not_void} AND {refunded} > {paid}"
            " ORDER BY i.number",
            paid=PAID_CENTS_SQL,
            refunded=REFUNDED_CENTS_SQL,
            not_void=not_void_sql(),
        ),
    ),
    (
        "payment dated before its invoice",
        fill(
            "SELECT i.number AS reference, p.received_on || ' before ' || i.issued_on AS detail"
            " FROM payment_events p JOIN invoices i ON i.id = p.invoice_id"
            " WHERE {not_void} AND i.issued_on IS NOT NULL AND p.received_on < i.issued_on"
            " ORDER BY i.number",
            not_void=not_void_sql(),
        ),
    ),
    (
        "credit note dated before its invoice",
        fill(
            "SELECT i.number AS reference, c.issued_on || ' before ' || i.issued_on AS detail"
            " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
            " WHERE {not_void} AND i.issued_on IS NOT NULL AND c.issued_on < i.issued_on"
            " ORDER BY i.number",
            not_void=not_void_sql(),
        ),
    ),
    (
        "refund on a void invoice",
        fill(
            "SELECT i.number AS reference, r.paid_on AS detail FROM refund_events r"
            " JOIN invoices i ON i.id = r.invoice_id WHERE NOT {cash}"
            " ORDER BY i.number",
            cash=cash_sql(),
        ),
    ),
    (
        "closed job with nothing billed",
        fill(
            "SELECT w.code AS reference, w.completed_at AS detail FROM work_orders w"
            " WHERE w.status IN ('completed', 'invoiced') AND w.completed_at IS NOT NULL"
            " AND NOT EXISTS (SELECT 1 FROM invoice_lines l JOIN invoices i ON i.id = l.invoice_id"
            " WHERE l.work_order_id = w.id AND i.issued_on IS NOT NULL AND {not_void})"
            " ORDER BY w.completed_at",
            not_void=not_void_sql(),
        ),
    ),
    (
        "invoice over thirty days old with nothing collected",
        fill(
            "SELECT i.number AS reference,"
            " i.issued_on || ', ' || cast(cast(julianday(?1) - julianday(i.issued_on)"
            " AS INTEGER) AS TEXT) || ' days, ' || cast(i.total_cents + {change} AS TEXT)"
            " || ' cents owed' AS detail"
            " FROM invoices i WHERE {not_void} AND i.status = 'issued'"
            " AND i.issued_on IS NOT NULL AND i.total_cents + {change} > 0"
            " AND {settled} = 0"
            " AND julianday(?1) - julianday(i.issued_on) > 30"
            " ORDER BY i.issued_on",
            not_void=not_void_sql(),
            settled=SETTLED_CENTS_SQL,
            change=ADJUSTMENT_SQL,
        ),
    ),
    (
        "technician booked twice at once",
        "SELECT t.code AS reference,"
        " a.started_at || ' and ' || b.started_at AS detail"
        " FROM work_order_labour a"
        " JOIN work_order_labour b ON b.technician_id = a.technician_id AND b.id > a.id"
        " AND b.started_at < a.ended_at AND a.started_at < b.ended_at"
        " JOIN technicians t ON t.id = a.technician_id"
        " ORDER BY a.started_at",
    ),
    (
        "invoice due before it was issued",
        fill(
            "SELECT i.number AS reference, i.due_on || ' before ' || i.issued_on AS detail"
            " FROM invoices i WHERE {not_void} AND i.issued_on IS NOT NULL"
            " AND i.due_on < i.issued_on ORDER BY i.number",
            not_void=not_void_sql(),
        ),
    ),
    (
        "parts fitted to a cancelled job",
        "SELECT w.code AS reference, m.recorded_at AS detail FROM stock_moves m"
        " JOIN work_orders w ON w.id = m.work_order_id"
        " WHERE m.kind = 'issue' AND w.status = 'cancelled' ORDER BY w.code",
    ),
    (
        "machine under two live contracts",
        "SELECT a.code AS reference, count(*) || ' live contracts' AS detail"
        " FROM contract_assets ca JOIN service_contracts c ON c.id = ca.contract_id"
        " JOIN assets a ON a.id = ca.asset_id"
        " WHERE c.status = 'active' GROUP BY a.id, a.code HAVING count(*) > 1"
        " ORDER BY a.code",
    ),
    (
        "contract still active after its end date",
        "SELECT c.code AS reference, c.ends_on AS detail FROM service_contracts c"
        " WHERE c.status = 'active' AND c.ends_on < ? ORDER BY c.code",
    ),
    (
        "accepted quote with no job behind it",
        "SELECT q.number AS reference, q.updated_at AS detail FROM quotes q"
        " WHERE q.status = 'accepted' AND q.work_order_id IS NULL ORDER BY q.number",
    ),
    (
        "part below its reorder point with no supplier",
        "SELECT p.sku AS reference, p.name AS detail FROM parts p"
        " WHERE p.active = 1 AND p.supplier_id IS NULL AND p.reorder_point > 0"
        " AND coalesce((SELECT sum(m.quantity) FROM stock_ledger m WHERE m.part_id = p.id), 0)"
        " <= p.reorder_point"
        " ORDER BY p.sku",
    ),
)


def rule_names() -> tuple[str, ...]:
    """Every rule the check knows, in the order it runs them."""
    return tuple(rule for rule, _ in RULES)


def run_checks(store: Store, *, limit: int = 200, rule: str | None = None) -> CheckReport:
    """Run every rule, or the one named, and collect what it found.

    One rule at a time is what a person does when they have just fixed
    something: they want to know whether that rule is quiet now, not to read
    every other finding again.
    """
    if limit <= 0:
        raise ValueError("the limit has to be at least one")
    chosen = RULES if rule is None else tuple(item for item in RULES if item[0] == rule)
    if rule is not None and not chosen:
        raise ValueError(f"no rule called {rule}; the rules are: {', '.join(rule_names())}")
    findings: list[Finding] = []
    for rule, statement in chosen:
        for row in store.query_all(
            statement, (store.today().isoformat(),) if "?" in statement else ()
        ):
            findings.append(
                Finding(
                    rule=rule,
                    reference=row.text("reference"),
                    detail=row.text("detail"),
                )
            )
            if len(findings) >= limit:
                return CheckReport(findings=findings)
    return CheckReport(findings=findings)
