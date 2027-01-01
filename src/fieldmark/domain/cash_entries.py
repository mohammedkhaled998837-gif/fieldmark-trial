"""Identify independent cash entries and counter incorrect ones on their own day."""

from dataclasses import asdict, dataclass

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import Invoice, InvoiceReads
from fieldmark.domain.validation import event_day, optional_text, require_text
from fieldmark.errors import ConflictError


def check_duplicate(
    store: Store,
    invoice: Invoice,
    kind: str,
    day: str,
    amount: int,
    method: str,
    reference: str | None,
    separate: bool,
) -> None:
    ref = optional_text(reference, field="reference", maximum=80)
    if separate:
        return
    rows = store.query_all(
        """SELECT i.number,e.day,e.reversed_on FROM cash_entries e JOIN invoices i
        ON i.id=e.invoice_id WHERE i.customer_id=? AND e.kind=? AND (
          (? IS NOT NULL AND e.reference=?) OR
          (e.invoice_id=? AND e.amount_cents=? AND e.day=? AND e.method=?
          AND (? IS NULL OR e.reversed_on IS NOT NULL)))
        ORDER BY e.day,i.number""",
        (invoice.customer_id, kind, ref, ref, invoice.id, amount, day, method, ref),
    )
    conflicts = []
    for row in rows:
        reversed_on = row.optional_text("reversed_on")
        if reversed_on and day >= reversed_on:
            continue
        detail = f"{row.text('number')} on {row.text('day')}"
        if reversed_on:
            detail += f" (reversed on {reversed_on}, re-enter on or after that day)"
        conflicts.append(detail)
    if conflicts:
        command = "pay" if kind == "payment" else "refund"
        raise ConflictError(
            f"Matching {kind} on "
            + ", ".join(conflicts)
            + f". Repeat invoice {command} {invoice.number} with --separate for a distinct {kind}."
            + (
                " Use --separate on the second bill when one bank transfer pays two bills."
                if command == "pay"
                else ""
            )
        )


def cash_floor(store: Store, invoice_id: str, day: str) -> int:
    """Lowest cash balance from the proposed day through all later movements."""
    return store.count(
        """WITH movements(day,amount) AS (
        SELECT received_on,amount_cents FROM payment_events WHERE invoice_id=?
        UNION ALL SELECT paid_on,-amount_cents FROM refund_events WHERE invoice_id=?
        UNION ALL SELECT ?,0), balances AS (
        SELECT day,sum(sum(amount)) OVER (ORDER BY day) AS cash FROM movements GROUP BY day)
        SELECT min(cash) FROM balances WHERE day>=?""",
        (invoice_id, invoice_id, day, day),
    )


@dataclass(frozen=True)
class CashReversal:
    invoice: str
    entry: str
    kind: str
    day: str
    reason: str
    actor: str
    amount_cents: int
    outstanding_cents: int
    held_cents: int


def reverse_cash(
    store: Store, invoice_id: str, entry: str, reason: str, on: str | None
) -> CashReversal:
    day = event_day(on, field="on", today=store.today())
    clean = require_text(reason, field="reason", maximum=200)
    reads = InvoiceReads(store)
    with store.transaction():
        invoice = reads.get(invoice_id)
        item = store.query_one(
            "SELECT * FROM cash_entries WHERE invoice_id=? AND id=?",
            (invoice_id, entry),
        )
        check = f"Use invoice show {invoice.number} to check the entry"
        if not item or invoice.status == "void":
            raise ConflictError(f"Choose an entry on a live bill. {check}")
        previous = item.optional_text("reversed_on")
        if previous:
            raise ConflictError(f"Already reversed on {previous}. {check}")
        first = item.text("day")
        if day < first:
            raise ConflictError(
                f"Entry dated {first}. Use invoice reverse {invoice.number} {entry} "
                f"--on {first} --reason TEXT or a later day"
            )
        payment = item.text("kind") == "payment"
        amount = item.integer("amount_cents")
        if payment and cash_floor(store, invoice_id, day) < amount:
            raise ConflictError(
                f"That would leave a refund without funds. {check}. "
                f"For a mistaken refund use invoice reverse {invoice.number} REFUND_ID "
                "--reason TEXT"
            )
        actor = (store.actor or "").strip()
        store.execute(
            """INSERT INTO cash_reversals(payment_id,refund_id,reversed_on,reason,actor,recorded_at)
            VALUES(?,?,?,?,?,?)""",
            (
                entry if payment else None,
                None if payment else entry,
                day,
                clean,
                actor,
                format_instant(store.clock.now()),
            ),
        )
        reads.sync_status(invoice_id)
        reversal = CashReversal(
            invoice=invoice.number,
            entry=entry,
            kind=item.text("kind"),
            day=day,
            reason=clean,
            actor=actor,
            amount_cents=-amount,
            outstanding_cents=reads.outstanding_cents(invoice_id),
            held_cents=reads.excess(invoice_id),
        )
        store.audit("invoice.cash_reversed", "invoice", invoice_id, asdict(reversal))
        return reversal
