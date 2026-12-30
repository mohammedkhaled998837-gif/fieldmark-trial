"""Customers: the account that pays, and the terms it pays on."""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.clock import format_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.validation import (
    check_email,
    check_integer,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError
from fieldmark.ids import CUSTOMER

ENTITY = "customer"


@dataclass(frozen=True)
class Customer:
    """One paying account."""

    id: str
    code: str
    name: str
    billing_email: str | None
    payment_terms_days: int
    tax_exempt: bool
    notes: str | None
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Customer:
        return cls(
            id=row.text("id"),
            code=row.text("code"),
            name=row.text("name"),
            billing_email=row.optional_text("billing_email"),
            payment_terms_days=row.integer("payment_terms_days"),
            tax_exempt=row.flag("tax_exempt"),
            notes=row.optional_text("notes"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


class CustomerRepository:
    """Reads and writes customer records through the store."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def create(
        self,
        *,
        code: str,
        name: str,
        billing_email: str | None = None,
        payment_terms_days: int = 30,
        tax_exempt: bool = False,
        notes: str | None = None,
    ) -> Customer:
        """Open an account, refusing a code another account already uses."""
        normalised_code = normalise_code(code, minimum=2)
        clean_name = require_text(name, field="name", maximum=120)
        email = check_email(billing_email)
        terms = check_integer(
            payment_terms_days, field="payment_terms_days", minimum=0, maximum=180
        )
        clean_notes = optional_text(notes, field="notes", maximum=2000)
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            existing = self.find_by_code(normalised_code)
            if existing is not None:
                raise ConflictError(
                    f"customer code {normalised_code} is already used by {existing.id}",
                    field="code",
                    value=normalised_code,
                )
            customer_id = self._store.ids.new(CUSTOMER)
            self._store.execute(
                "INSERT INTO customers (id, code, name, billing_email, payment_terms_days,"
                " tax_exempt, notes, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    customer_id,
                    normalised_code,
                    clean_name,
                    email,
                    terms,
                    int(tax_exempt),
                    clean_notes,
                    now,
                    now,
                ),
            )
            self._store.audit(
                "customer.created",
                ENTITY,
                customer_id,
                {"code": normalised_code, "payment_terms_days": terms, "tax_exempt": tax_exempt},
            )
        return self.get(customer_id)

    def rename(self, customer_id: str, name: str) -> Customer:
        """Change the display name of an account."""
        clean_name = require_text(name, field="name", maximum=120)
        with self._store.write(ENTITY):
            current = self.get(customer_id)
            if current.name == clean_name:
                return current
            self._store.execute(
                "UPDATE customers SET name = ?, updated_at = ? WHERE id = ?",
                (clean_name, format_instant(self._store.clock.now()), customer_id),
            )
            self._store.audit(
                "customer.renamed", ENTITY, customer_id, {"from": current.name, "to": clean_name}
            )
        return self.get(customer_id)

    def set_payment_terms(self, customer_id: str, days: int) -> Customer:
        """Change how long the account has to pay an invoice."""
        terms = check_integer(days, field="payment_terms_days", minimum=0, maximum=180)
        with self._store.write(ENTITY):
            current = self.get(customer_id)
            if current.payment_terms_days == terms:
                return current
            self._store.execute(
                "UPDATE customers SET payment_terms_days = ?, updated_at = ? WHERE id = ?",
                (terms, format_instant(self._store.clock.now()), customer_id),
            )
            self._store.audit(
                "customer.terms_changed",
                ENTITY,
                customer_id,
                {"from": current.payment_terms_days, "to": terms},
            )
        return self.get(customer_id)

    def get(self, customer_id: str) -> Customer:
        row = self._store.query_one("SELECT * FROM customers WHERE id = ?", (customer_id,))
        if row is None:
            raise NotFoundError(f"no customer with id {customer_id}", entity=ENTITY, id=customer_id)
        return Customer.from_row(row)

    def find_by_code(self, code: str) -> Customer | None:
        row = self._store.query_one(
            "SELECT * FROM customers WHERE code = ?", (normalise_code(code, minimum=2),)
        )
        return None if row is None else Customer.from_row(row)

    def list_all(self) -> list[Customer]:
        rows = self._store.query_all("SELECT * FROM customers ORDER BY code")
        return [Customer.from_row(row) for row in rows]
