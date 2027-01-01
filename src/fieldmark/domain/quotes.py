"""Quoting work before it is done.

A quote is a price offered for a described job, with a date it stops being
good. Accepting one is the customer saying yes, and that is the moment a draft
work order appears, so the trade that quoted the job can see it on the board.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from fieldmark.clock import format_instant, local_day
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.listing import Listing, listed
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    check_iso_date,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError

ENTITY = "quote"
STATUSES = ("draft", "sent", "accepted", "declined")

QUOTE_LISTING = Listing(
    everything="SELECT * FROM quotes ORDER BY number",
    in_status="SELECT * FROM quotes WHERE status = ? ORDER BY number",
    allowed=STATUSES,
)
KINDS = ("labour", "parts")


@dataclass(frozen=True)
class QuoteLine:
    """One priced part or hour on a quote."""

    id: str
    kind: str
    description: str
    quantity: int
    unit_price_cents: int
    amount_cents: int


@dataclass(frozen=True)
class Quote:
    """A price offered for a job, and where it stands."""

    id: str
    number: str
    customer_id: str
    site_id: str
    status: str
    valid_until: str | None
    note: str | None
    work_order_id: str | None
    supersedes_id: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Quote:
        return cls(
            id=row.text("id"),
            number=row.text("number"),
            customer_id=row.text("customer_id"),
            site_id=row.text("site_id"),
            status=row.text("status"),
            valid_until=row.optional_text("valid_until"),
            note=row.optional_text("note"),
            work_order_id=row.optional_text("work_order_id"),
            supersedes_id=row.optional_text("supersedes_id"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


class Quotes:
    """Raising, sending, accepting and declining quotes."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def raise_quote(
        self,
        *,
        number: str,
        customer_id: str,
        site_id: str,
        lines: list[tuple[str, str, int, int]],
        valid_until: str | None = None,
        note: str | None = None,
    ) -> Quote:
        """Raise a draft quote from (kind, description, quantity, unit price)."""
        CustomerRepository(self._store).get(customer_id)
        SiteRepository(self._store).for_customer(customer_id, site_id)
        clean_number = normalise_code(number)
        if self.find(clean_number) is not None:
            raise ConflictError(
                f"quote {clean_number} already exists", field="number", value=clean_number
            )
        if not lines:
            raise ValidationError("a quote needs at least one line", field="lines")
        expiry = check_iso_date(valid_until, field="valid_until")
        prepared: list[tuple[str, str, int, int, int]] = []
        for kind, description, quantity, unit_price_cents in lines:
            chosen = check_choice(kind, field="kind", allowed=KINDS)
            text = require_text(description, field="description", maximum=200)
            count = check_integer(quantity, field="quantity", minimum=1)
            # A line priced at nothing is not a price. Quoting it lets a free
            # giveaway be counted as a won quote worth nothing, and the job it
            # opens bills zero hours and zero parts with no record of why.
            price = check_integer(unit_price_cents, field="unit_price_cents", minimum=1)
            prepared.append((chosen, text, count, price, count * price))
        quote_id = self._store.ids.new("quo")
        now = format_instant(self._store.clock.now())
        with self._store.mutate("quote.raised", ENTITY, quote_id, {"number": clean_number}):
            self._store.execute(
                "INSERT INTO quotes (id, number, customer_id, site_id, status, valid_until,"
                " note, work_order_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'draft', ?, ?, NULL, ?, ?)",
                (
                    quote_id,
                    clean_number,
                    customer_id,
                    site_id,
                    expiry,
                    optional_text(note, field="note", maximum=2000),
                    now,
                    now,
                ),
            )
            for position, (kind, description, count, price, amount) in enumerate(prepared, start=1):
                self._store.execute(
                    "INSERT INTO quote_lines (id, quote_id, kind, description, quantity,"
                    " unit_price_cents, amount_cents, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        self._store.ids.new("qln"),
                        quote_id,
                        kind,
                        description,
                        count,
                        price,
                        amount,
                        position,
                    ),
                )
        return self.get(quote_id)

    def revise(self, quote_id: str, *, number: str, valid_until: str | None = None) -> Quote:
        """Raise a new draft that carries the same lines as an earlier quote.

        A revision is a new quote, not an edit: the customer was given the old
        one, so the old one has to stay as it was sent. The link between them is
        recorded, which is how a report can tell a revision from a fresh price.
        """
        earlier = self.get(quote_id)
        if earlier.status == "accepted":
            raise ConflictError(
                "an accepted quote is already work; raise a fresh quote instead",
                id=quote_id,
                status=earlier.status,
            )
        clean_number = normalise_code(number)
        if self.find(clean_number) is not None:
            raise ConflictError(
                f"quote {clean_number} already exists", field="number", value=clean_number
            )
        expiry = check_iso_date(valid_until, field="valid_until")
        today = local_day(
            self._store.clock.now(), SiteRepository(self._store).get(earlier.site_id).timezone
        )
        if expiry is not None and date.fromisoformat(expiry) < today:
            # A revision is a new price, and a price that stopped standing on the
            # day it was written cannot be sent or accepted: the customer would
            # be handed a quote that is already lapsed.
            raise ValidationError(
                "a revision cannot be dated before the day it is written",
                field="valid_until",
                value=expiry,
            )
        lines = self.lines(quote_id)
        if not lines:
            raise ValidationError("a quote needs at least one line", field="lines")
        quote_id_new = self._store.ids.new("quo")
        now = format_instant(self._store.clock.now())
        with self._store.mutate(
            "quote.revised",
            ENTITY,
            quote_id_new,
            {"number": clean_number, "revises": earlier.number},
        ):
            self._store.execute(
                "INSERT INTO quotes (id, number, customer_id, site_id, status, valid_until,"
                " note, work_order_id, supersedes_id, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'draft', ?, NULL, NULL, ?, ?, ?)",
                (
                    quote_id_new,
                    clean_number,
                    earlier.customer_id,
                    earlier.site_id,
                    expiry if expiry is not None else earlier.valid_until,
                    earlier.id,
                    now,
                    now,
                ),
            )
            for position, line in enumerate(lines, start=1):
                self._store.execute(
                    "INSERT INTO quote_lines (id, quote_id, kind, description, quantity,"
                    " unit_price_cents, amount_cents, position) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        self._store.ids.new("qln"),
                        quote_id_new,
                        line.kind,
                        line.description,
                        line.quantity,
                        line.unit_price_cents,
                        line.amount_cents,
                        position,
                    ),
                )
        return self.get(quote_id_new)

    def get(self, quote_id: str) -> Quote:
        """One quote by id."""
        row = self._store.query_one("SELECT * FROM quotes WHERE id = ?", (quote_id,))
        if row is None:
            raise NotFoundError(f"no quote with id {quote_id}", entity="quote", id=quote_id)
        return Quote.from_row(row)

    def find(self, number: str) -> Quote | None:
        """One quote by its number, or nothing."""
        row = self._store.query_one(
            "SELECT * FROM quotes WHERE number = ?", (normalise_code(number),)
        )
        return None if row is None else Quote.from_row(row)

    def listing(self, *, status: str | None = None) -> list[Quote]:
        """Quotes, oldest number first, optionally only those in one state."""
        return listed(
            self._store,
            queries=QUOTE_LISTING,
            status=status,
            field="status",
            build=Quote.from_row,
        )

    def lines(self, quote_id: str) -> list[QuoteLine]:
        """The priced lines of one quote."""
        rows = self._store.query_all(
            "SELECT * FROM quote_lines WHERE quote_id = ? ORDER BY position", (quote_id,)
        )
        return [
            QuoteLine(
                id=row.text("id"),
                kind=row.text("kind"),
                description=row.text("description"),
                quantity=row.integer("quantity"),
                unit_price_cents=row.integer("unit_price_cents"),
                amount_cents=row.integer("amount_cents"),
            )
            for row in rows
        ]

    def total_cents(self, quote_id: str) -> int:
        """What the quote comes to."""
        return sum(line.amount_cents for line in self.lines(quote_id))

    def send(self, quote_id: str) -> Quote:
        """Mark the quote as given to the customer, while its price still stands."""
        quote = self.get(quote_id)
        self._refuse_a_lapsed_price(quote)
        if not self.lines(quote_id):
            # A quote with nothing on it asks for nothing: it goes out, sits in
            # the pipeline as undecided, and the win rate counts a decision
            # nobody could make.
            raise ConflictError("a quote with no lines cannot be sent", id=quote_id)
        return self._move(quote_id, "sent", ("draft",))

    def withdraw(self, quote_id: str) -> Quote:
        """Close a quote whose price lapsed, so the pipeline stops counting it.

        A quote that was never answered and never revised sits open for ever: the
        quote-age page keeps it in the pipeline, the win rate treats it as
        undecided, and the follow-up list keeps asking for a call nobody will
        make. Withdrawing records that the price stopped standing, which is what
        happened. A quote whose price still stands is declined instead, because
        that is a decision the customer made rather than a price that lapsed.
        """
        quote = self.get(quote_id)
        self._refuse_a_settled_quote(quote)
        if not self._price_has_lapsed(quote):
            raise ConflictError(
                "that quote's price still stands: decline it instead",
                id=quote_id,
                valid_until=quote.valid_until,
            )
        return self._move(quote_id, "declined", ("draft", "sent"), note="the price lapsed")

    def decline(self, quote_id: str, *, reason: str) -> Quote:
        """Record that the customer said no."""
        clean = require_text(reason, field="reason", maximum=200)
        quote = self._move(quote_id, "declined", ("draft", "sent"), note=clean)
        return quote

    def accept(self, quote_id: str, *, code: str) -> tuple[Quote, WorkOrder]:
        """Record a yes, and open the draft work order it authorises."""
        with self._store.transaction():
            # The order the yes authorises and the yes itself are one move: a
            # quote marked accepted with no order behind it is work the book
            # believes was sold and nobody was sent to, and an order with the
            # quote still open can be accepted again and opened twice.
            quote = self.get(quote_id)
            self._refuse_a_settled_quote(quote)
            self._refuse_a_lapsed_price(quote)
            total = self.total_cents(quote_id)
            order = WorkOrderRepository(self._store).create(
                code=code,
                customer_id=quote.customer_id,
                site_id=quote.site_id,
                kind="corrective",
                priority="normal",
                summary=f"Work quoted as {quote.number}",
                description=f"Accepted quote {quote.number}, quoted at {total} cents.",
            )
            accepted = self._move(
                quote_id, "accepted", ("draft", "sent"), work_order_id=order.id, note=None
            )
        return accepted, order

    def _price_has_lapsed(self, quote: Quote) -> bool:
        """Whether the day the price stops holding has gone by.

        Sending, accepting and withdrawing all ask this one question, and two of
        them used to answer it with their own date arithmetic: a quote with no
        expiry stands for ever, and anything else lapses the day after its last
        day, not on it.

        Today is the day where the customer is, not the UTC day: a quote that
        stopped standing at midnight in Athens is still inside its last day for
        the two hours the clock in London is behind it.
        """
        if quote.valid_until is None:
            return False
        zone = SiteRepository(self._store).get(quote.site_id).timezone
        today = local_day(self._store.clock.now(), zone)
        return date.fromisoformat(quote.valid_until) < today

    def _refuse_a_settled_quote(self, quote: Quote) -> None:
        """Refuse a move on a quote the customer has already answered."""
        if quote.status not in {"draft", "sent"}:
            raise ConflictError("this quote is already settled", id=quote.id, status=quote.status)

    def _refuse_a_lapsed_price(self, quote: Quote) -> None:
        """Refuse a yes for a quote whose price has stopped standing.

        A quote carries the day its price stops holding, and the customer's yes
        after that day is a yes to a price the business no longer offered. The
        quote has to be revised first, so the new price is the one recorded, and
        the books never show work sold at a figure nobody stands behind.
        """
        if self._price_has_lapsed(quote):
            raise ConflictError(
                "that quote's price stopped standing; revise it before taking a yes",
                id=quote.id,
                valid_until=quote.valid_until,
            )

    def _move(
        self,
        quote_id: str,
        status: str,
        allowed: tuple[str, ...],
        *,
        work_order_id: str | None = None,
        note: str | None = None,
    ) -> Quote:
        """Move a quote to a new state, refusing a move that does not fit."""
        quote = self.get(quote_id)
        if quote.status not in allowed:
            raise ConflictError(
                f"a quote that is {quote.status} cannot become {status}",
                id=quote_id,
                status=quote.status,
            )
        with self._store.mutate(f"quote.{status}", ENTITY, quote_id, {"status": status}):
            self._store.execute(
                "UPDATE quotes SET status = ?, work_order_id = coalesce(?, work_order_id),"
                " note = coalesce(?, note), updated_at = ? WHERE id = ?",
                (status, work_order_id, note, format_instant(self._store.clock.now()), quote_id),
            )
        return self.get(quote_id)
