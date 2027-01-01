"""Change the working record and post only the difference on a sent bill."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime

from fieldmark.clock import format_instant, parse_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import InvoiceReads
from fieldmark.domain.inventory import InventoryRepository, Reservation
from fieldmark.domain.validation import check_integer, require_text
from fieldmark.domain.workorder_labour import LabourEntry, WorkOrderLabour
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.ids import PART
from fieldmark.money import apply_basis_points

FIXED = "Fixed quote price unchanged. For extra work use workorder follow-up with the job code."


def history(
    store: Store, *, job: str | None = None, invoice_id: str | None = None
) -> list[dict[str, object]]:
    rows = store.query_all(
        "SELECT a.*,i.number,i.quote_id FROM corrections a LEFT JOIN invoices i "
        "ON i.id=a.invoice_id "
        "WHERE a.work_order_id=? OR a.invoice_id=? ORDER BY a.id",
        (job, invoice_id),
    )
    reads = InvoiceReads(store)
    balances = {
        bill: {"outstanding_cents": reads.outstanding_cents(bill), "held_cents": reads.excess(bill)}
        for bill in {row.optional_text("invoice_id") for row in rows}
        if bill
    }
    return [
        {
            **(
                {
                    "invoice": r.text("number"),
                    **({"notice": FIXED} if r.optional_text("quote_id") else {}),
                    **balances[r.text("invoice_id")],
                }
                if r.optional_text("number")
                else {}
            ),
            "day": r.text("issued_on"),
            "actor": r.text("actor"),
            "reason": r.text("reason"),
            "previous": json.loads(r.text("previous")),
            "replacement": json.loads(r.text("replacement")),
            "stock_move": r.optional_text("move_id"),
            "amount_cents": r.integer("amount_cents"),
            "tax_cents": r.integer("tax_cents"),
        }
        for r in rows
    ]


@dataclass(frozen=True)
class Change:
    kind: str
    previous: LabourEntry | Reservation
    replacement: LabourEntry | Reservation
    before: int
    after: int
    rate: int = 0
    quantity: int = 0
    move_id: str | None = None


class Corrections:
    def __init__(self, store: Store, job: str):
        self.store = store
        self.job = job
        self.hours = WorkOrderLabour(store)
        self.stock = InventoryRepository(store)

    def bill(self) -> Row | None:
        orders = WorkOrderRepository(self.store)
        job = orders.get(self.job)
        if job.status == "cancelled":
            raise ConflictError("Cancelled job. Use workorder show to check the job code")
        row = self.store.query_one(
            """SELECT i.* FROM invoices i JOIN invoice_lines l
            ON i.id=l.invoice_id WHERE l.work_order_id=? AND i.status!='void'""",
            (self.job,),
        )
        if row:
            orders.check_unbilled(job, excluding=row.text("id"))
        if row and row.text("status") == "draft":
            route = "from-quote" if row.optional_text("quote_id") else "workorder"
            raise ConflictError(
                f"Draft in the way. Run invoice void {row.text('number')} --reason 'correct "
                f"work', correct the entry and run invoice {route} again"
            )
        return row

    def correct_hours(
        self,
        entry: str,
        *,
        start: datetime | None,
        end: datetime | None,
        rate: int | None,
        billable: bool | None,
        reason: str,
    ) -> dict[str, object]:
        with self.store.transaction():
            bill = self.bill()
            old = next((e for e in self.hours.entries(self.job) if e.id == entry), None)
            if old is None:
                raise ConflictError(
                    f"Unknown hours. Use workorder entries {self.job} to find the id"
                )
            new = self.revise(old, start, end, rate, billable)
            before = self.hours.value_cents(self.job)
            self.store.execute(
                """UPDATE work_order_labour SET started_at=?,ended_at=?,
                minutes=?,rate_cents=?,billable=? WHERE id=?""",
                (
                    new.started_at,
                    new.ended_at,
                    new.minutes,
                    new.rate_cents,
                    int(new.billable),
                    entry,
                ),
            )
            after = self.hours.value_cents(self.job)
            tax = 0
            if bill and not bill.optional_text("quote_id"):
                covered, tax = self.labour_terms(bill)
                if covered:
                    before = after = 0
            return self.post(bill, Change("labour", old, new, before, after, tax), reason)

    def labour_terms(self, bill: Row) -> tuple[bool, int]:
        if bill.optional_text("labour_covered") is not None:
            return bill.flag("labour_covered"), bill.integer("labour_tax_bp")
        line = self.store.query_one(
            "SELECT * FROM invoice_lines WHERE invoice_id=? AND kind='labour'", (bill.text("id"),)
        )
        if line:
            return line.text("description").endswith("(covered)"), line.integer("tax_rate_bp")
        raise ConflictError(
            "No labour terms on this old bill. Check invoice show before adding labour"
        )

    def revise(
        self,
        old: LabourEntry,
        start: datetime | None,
        end: datetime | None,
        rate: int | None,
        billable: bool | None,
    ) -> LabourEntry:
        left = start or parse_instant(old.started_at)
        right = end or parse_instant(old.ended_at)
        site = WorkOrderRepository(self.store).get(self.job).site_id
        for moment in (left, right):
            self.hours.check_work_day(moment, site)
        minutes = int((right - left).total_seconds() // 60)
        if minutes < 1:
            raise ValidationError("Use --to after --from by at least one minute")
        if self.store.count(
            """SELECT count(*) FROM work_order_labour WHERE technician_id=?
             AND id!=? AND started_at<? AND ended_at>?""",
            (old.technician_id, old.id, format_instant(right), format_instant(left)),
        ):
            raise ConflictError(
                "Hours overlap. Check workorder entries and correct --from and --to"
            )
        charge = old.billable if billable is None else billable
        cents = check_integer(
            old.rate_cents if rate is None else rate, field="rate", minimum=int(charge)
        )
        return replace(
            old,
            started_at=format_instant(left),
            ended_at=format_instant(right),
            minutes=minutes,
            rate_cents=cents,
            billable=charge,
        )

    def correct_part(self, entry: str, quantity: int, reason: str) -> dict[str, object]:
        with self.store.transaction():
            bill = self.bill()
            old = next(
                (
                    e
                    for e in self.stock.reservations_for(self.job)
                    if e.id == entry and e.status == "issued"
                ),
                None,
            )
            if old is None:
                raise ConflictError(
                    f"Use workorder entries {self.job} to find an issued reservation"
                )
            check_integer(quantity, field="quantity", minimum=0)
            delta = quantity - old.quantity
            if delta > self.stock.available(old.part_id, old.location_id):
                raise ConflictError(
                    "Insufficient free stock. Check stock parts or use stock receive before "
                    "correct-part"
                )
            unit = tax = 0
            if bill and not bill.optional_text("quote_id"):
                unit, tax = self.part_terms(bill.text("id"), old)
            movement = self.move(old, delta, reason) if delta else None
            return self.post(
                bill,
                Change(
                    "parts",
                    old,
                    replace(old, quantity=quantity),
                    old.quantity * unit,
                    quantity * unit,
                    tax,
                    delta,
                    movement,
                ),
                reason,
            )

    def part_terms(self, invoice: str, old: Reservation) -> tuple[int, int]:
        sku = self.stock.get(old.part_id).sku
        row = self.store.query_one(
            """SELECT unit_price_cents,tax_rate_bp FROM invoice_lines
            WHERE invoice_id=? AND kind='parts' AND (reservation_id=? OR
            (reservation_id IS NULL AND instr(description,? || ' ')=1))""",
            (invoice, old.id, sku),
        )
        if row:
            return row.integer("unit_price_cents"), row.integer("tax_rate_bp")
        # An issued reservation corrected to zero before the bill had no line.
        # Keep using its original selling price and the stored contract terms.
        terms = self.store.query_one(
            """SELECT r.sale_cents,i.parts_covered,i.parts_markup_bp,i.labour_tax_bp
            FROM invoices i JOIN part_reservations r ON r.id=? WHERE i.id=?
            AND i.parts_covered IS NOT NULL AND r.sale_cents IS NOT NULL""",
            (old.id, invoice),
        )
        if not terms:
            raise ConflictError(
                "Missing original unit price. Check invoice show and workorder entries"
            )
        if terms.flag("parts_covered"):
            return 0, 0
        price = terms.integer("sale_cents")
        return price + apply_basis_points(price, terms.integer("parts_markup_bp")), terms.integer(
            "labour_tax_bp"
        )

    def move(self, old: Reservation, delta: int, reason: str) -> str:
        move_id = self.store.ids.new(PART)
        now = format_instant(self.store.clock.now())
        from fieldmark.domain.stock_cost import fit, share, shelf_cost, take_back

        if delta > 0:
            value = shelf_cost(self.store, old.part_id, old.location_id, delta, 0)
            fit(self.store, old.id, delta, value)
        else:
            value = -take_back(self.store, old.id, -delta)
        self.store.execute(
            "UPDATE part_reservations SET fitted=? WHERE id=?", (old.quantity + delta, old.id)
        )
        self.store.execute(
            """INSERT INTO stock_moves(id,part_id,location_id,kind,quantity,
            work_order_id,note,recorded_at,created_at,unit_cost_cents,extended_cents) VALUES
                (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                move_id,
                old.part_id,
                old.location_id,
                "issue" if delta > 0 else "return",
                -delta,
                self.job,
                reason,
                now,
                now,
                share(abs(value), abs(delta), 1),
                -value,
            ),
        )

        return move_id

    def post(self, bill: Row | None, change: Change, reason: str) -> dict[str, object]:
        clean = require_text(reason, field="reason", maximum=500)
        if change.previous == change.replacement:
            raise ConflictError(
                f"No change. Use workorder entries {self.job} to check the current value"
            )
        day = self.store.today()
        invoice = bill.text("id") if bill else None
        due = None
        if bill:
            terms = date.fromisoformat(bill.text("due_on")) - date.fromisoformat(
                bill.text("issued_on")
            )
            due = (day + terms).isoformat()
        fixed = bill and bill.optional_text("quote_id")
        amount = change.after - change.before if bill and not fixed else 0
        tax = apply_basis_points(change.after, change.rate) - apply_basis_points(
            change.before, change.rate
        )
        data: dict[str, object] = {
            "day": day.isoformat(),
            "entry": change.previous.id,
            "previous": asdict(change.previous),
            "replacement": asdict(change.replacement),
            "reason": clean,
            "actor": self.store.actor,
            "invoice": bill.text("number") if bill else None,
            "amount_cents": amount,
            "tax_cents": tax,
            "total_cents": amount + tax,
        }
        if fixed:
            data["notice"] = FIXED
        self.store.audit("work_order.corrected", "work_order", self.job, data)
        self.store.execute(
            """INSERT INTO corrections(work_order_id,invoice_id,entry_id,kind,
            previous,replacement,reason,actor,recorded_at,issued_on,amount_cents,tax_cents,
            tax_rate_bp,due_on,quantity,move_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                self.job,
                invoice,
                change.previous.id,
                change.kind,
                json.dumps(asdict(change.previous)),
                json.dumps(asdict(change.replacement)),
                clean,
                self.store.actor,
                format_instant(self.store.clock.now()),
                day.isoformat(),
                amount,
                tax,
                change.rate,
                due,
                change.quantity,
                change.move_id,
            ),
        )
        if invoice:
            reads = InvoiceReads(self.store)
            if reads.adjusted_total(invoice) < reads.credited_cents(invoice):
                commands = [
                    f"invoice reverse-credit {note.number} --reason TEXT"
                    for note in reads.credits(invoice)
                    if note.stands
                ]
                raise ConflictError(
                    "Existing credits exceed the corrected bill. Check standing credits and "
                    "reverse any entered in error with " + ", ".join(commands)
                )
            reads.sync_status(invoice)
            data.update(
                outstanding_cents=reads.outstanding_cents(invoice), held_cents=reads.excess(invoice)
            )
        return data
