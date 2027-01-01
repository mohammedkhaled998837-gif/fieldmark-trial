"""Service contracts: what is covered, for how long, and on what terms."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

from fieldmark.clock import format_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.contract_edits import CLOSED_STATUSES, ENTITY, ContractEdits
from fieldmark.domain.contract_terms import (
    CADENCES,
    add_months,
    days_inclusive,
)
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.sql import fill
from fieldmark.domain.terms import price_on
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    check_iso_date,
    normalise_code,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from fieldmark.ids import CONTRACT

COVERAGE = ("labour_only", "parts_and_labour", "comprehensive")
STATUSES = ("draft", "active", "suspended", "cancelled", "expired")
DEFAULT_SLA_MINUTES: dict[str, tuple[int, int]] = {
    "low": (480, 2880),
    "normal": (240, 1440),
    "high": (60, 480),
    "critical": (30, 240),
}
MINIMUM_TERM_DAYS = 28


@dataclass(frozen=True)
class Contract:
    """One agreement covering equipment for a period at a price."""

    id: str
    customer_id: str
    code: str
    name: str
    coverage: str
    billing_cadence: str
    price_cents: int
    tax_rate_bp: int
    labour_rate_cents: int
    parts_markup_bp: int
    starts_on: str
    ends_on: str
    auto_renew: bool
    notice_days: int
    pm_interval_days: int
    status: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Contract:
        return cls(
            id=row.text("id"),
            customer_id=row.text("customer_id"),
            code=row.text("code"),
            name=row.text("name"),
            coverage=row.text("coverage"),
            billing_cadence=row.text("billing_cadence"),
            price_cents=row.integer("price_cents"),
            tax_rate_bp=row.integer("tax_rate_bp"),
            labour_rate_cents=row.integer("labour_rate_cents"),
            parts_markup_bp=row.integer("parts_markup_bp"),
            starts_on=row.text("starts_on"),
            ends_on=row.text("ends_on"),
            auto_renew=row.flag("auto_renew"),
            notice_days=row.integer("notice_days"),
            pm_interval_days=row.integer("pm_interval_days"),
            status=row.text("status"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )

    @property
    def start_date(self) -> date:
        return date.fromisoformat(self.starts_on)

    @property
    def end_date(self) -> date:
        return date.fromisoformat(self.ends_on)

    @property
    def term_days(self) -> int:
        return days_inclusive(self.start_date, self.end_date)


@dataclass(frozen=True)
class SlaTerm:
    """How fast a contract promises to respond, per priority."""

    priority: str
    response_minutes: int
    resolution_minutes: int


@dataclass(frozen=True)
class ContractTerms:
    """A contract's terms, checked and ready to store."""

    code: str
    name: str
    coverage: str
    billing_cadence: str
    price_cents: int
    labour_rate_cents: int
    tax_rate_bp: int
    parts_markup_bp: int
    notice_days: int
    starts_on: str
    ends_on: str


def checked_terms(
    *,
    code: str,
    name: str,
    coverage: str,
    billing_cadence: str,
    price_cents: int,
    labour_rate_cents: int,
    tax_rate_bp: int,
    parts_markup_bp: int,
    notice_days: int,
    starts_on: str,
    ends_on: str,
) -> ContractTerms:
    """Every term of a contract, checked, with the dates it has to run between.

    A contract is a promise with a price and a term, and both halves have rules:
    the codes and names have a shape, the money is whole cents, and the term has
    to be long enough to be a term. They are checked here so drafting a contract
    and renewing one cannot check them differently.
    """
    clean_code = normalise_code(code)
    clean_name = require_text(name, field="name", maximum=120)
    chosen_coverage = check_choice(coverage, field="coverage", allowed=COVERAGE)
    cadence = check_choice(billing_cadence, field="billing_cadence", allowed=CADENCES)
    price = check_integer(price_cents, field="price_cents", minimum=0)
    labour = check_integer(labour_rate_cents, field="labour_rate_cents", minimum=0)
    tax = check_integer(tax_rate_bp, field="tax_rate_bp", minimum=0, maximum=10_000)
    markup = check_integer(parts_markup_bp, field="parts_markup_bp", minimum=0, maximum=10_000)
    notice = check_integer(notice_days, field="notice_days", minimum=0, maximum=365)
    start = check_iso_date(starts_on, field="starts_on")
    end = check_iso_date(ends_on, field="ends_on")
    if start is None or end is None:
        raise ValidationError("a contract needs a start and an end date", field="starts_on")
    if end <= start:
        raise ValidationError("a contract must end after it starts", field="ends_on")
    if date.fromisoformat(end) < add_months(date.fromisoformat(start), 1):
        raise ValidationError(
            f"a contract must run for at least {MINIMUM_TERM_DAYS} days",
            field="ends_on",
        )
    return ContractTerms(
        code=clean_code,
        name=clean_name,
        coverage=chosen_coverage,
        billing_cadence=cadence,
        price_cents=price,
        labour_rate_cents=labour,
        tax_rate_bp=tax,
        parts_markup_bp=markup,
        notice_days=notice,
        starts_on=start,
        ends_on=end,
    )


class ContractRepository(ContractEdits):
    """Drafting, reading and pricing a contract."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._customers = CustomerRepository(store)

    def create(
        self,
        *,
        customer_id: str,
        code: str,
        name: str,
        coverage: str,
        billing_cadence: str,
        price_cents: int,
        labour_rate_cents: int,
        starts_on: str,
        ends_on: str,
        tax_rate_bp: int = 0,
        parts_markup_bp: int = 0,
        auto_renew: bool = False,
        notice_days: int = 30,
    ) -> Contract:
        """Draft a contract, with a default promise for each priority."""
        self._customers.get(customer_id)
        terms = checked_terms(
            code=code,
            name=name,
            coverage=coverage,
            billing_cadence=billing_cadence,
            price_cents=price_cents,
            labour_rate_cents=labour_rate_cents,
            tax_rate_bp=tax_rate_bp,
            parts_markup_bp=parts_markup_bp,
            notice_days=notice_days,
            starts_on=starts_on,
            ends_on=ends_on,
        )
        clean_code = terms.code
        chosen_coverage = terms.coverage
        price = terms.price_cents
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            if self.find_by_code(customer_id, clean_code) is not None:
                raise ConflictError(
                    f"contract code {clean_code} already exists for this customer",
                    field="code",
                    value=clean_code,
                )
            contract_id = self._store.ids.new(CONTRACT)
            self._insert(
                contract_id=contract_id,
                customer_id=customer_id,
                terms=terms,
                auto_renew=auto_renew,
                now=now,
            )
            for priority, (response, resolution) in DEFAULT_SLA_MINUTES.items():
                self._store.execute(
                    "INSERT INTO contract_sla_terms (contract_id, priority, response_minutes,"
                    " resolution_minutes) VALUES (?, ?, ?, ?)",
                    (contract_id, priority, response, resolution),
                )
            self._store.audit(
                "contract.created",
                ENTITY,
                contract_id,
                {"code": clean_code, "coverage": chosen_coverage, "price_cents": price},
            )
        return self.get(contract_id)

    def _insert(
        self,
        *,
        contract_id: str,
        customer_id: str,
        terms: ContractTerms,
        auto_renew: bool,
        now: str,
    ) -> None:
        """Write the contract row, and the promise it makes for each priority."""
        self._store.execute(
            "INSERT INTO service_contracts (id, customer_id, code, name, coverage,"
            " billing_cadence, price_cents, tax_rate_bp, labour_rate_cents, parts_markup_bp,"
            " starts_on, ends_on, auto_renew, notice_days, status, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
            (
                contract_id,
                customer_id,
                terms.code,
                terms.name,
                terms.coverage,
                terms.billing_cadence,
                terms.price_cents,
                terms.tax_rate_bp,
                terms.labour_rate_cents,
                terms.parts_markup_bp,
                terms.starts_on,
                terms.ends_on,
                int(auto_renew),
                terms.notice_days,
                now,
                now,
            ),
        )

    def renew(self, contract_id: str, *, code: str, starts_on: str | None = None) -> Contract:
        """Draft the next term of a contract, on the same terms.

        The new term starts the day after the old one ends unless a start is
        given, and runs for the same number of days. It is a draft: the caller
        decides which equipment to cover before putting it into force.
        """
        previous = self.get(contract_id)
        if previous.status not in {"active", "expired"}:
            raise ConflictError(
                "only a contract in force, or one that has run out, can be renewed",
                id=contract_id,
                status=previous.status,
            )
        if self.find_by_code(previous.customer_id, normalise_code(code)) is not None:
            raise ConflictError(f"contract {code} already exists", field="code", value=code)
        given = check_iso_date(starts_on, field="starts_on")
        start = date.fromisoformat(given) if given else previous.end_date + timedelta(days=1)
        end = start + timedelta(days=previous.term_days - 1)
        renewed = self.create(
            customer_id=previous.customer_id,
            code=code,
            name=previous.name,
            coverage=previous.coverage,
            billing_cadence=previous.billing_cadence,
            price_cents=previous.price_cents,
            labour_rate_cents=previous.labour_rate_cents,
            starts_on=start.isoformat(),
            ends_on=end.isoformat(),
            tax_rate_bp=previous.tax_rate_bp,
            parts_markup_bp=previous.parts_markup_bp,
            auto_renew=previous.auto_renew,
            notice_days=previous.notice_days,
        )
        self.set_maintenance_cadence(renewed.id, days=previous.pm_interval_days)
        for term in self.sla_terms(contract_id):
            self.set_sla_term(
                renewed.id,
                priority=term.priority,
                response_minutes=term.response_minutes,
                resolution_minutes=term.resolution_minutes,
            )
        return self.get(renewed.id)

    def require_open(self, contract_id: str, action: str) -> Contract:
        """The contract, once it is one the book may still change.

        A cancelled or expired contract is cover the customer no longer holds,
        so nothing about it moves: its promises, its price, its cadence and the
        equipment it names are all read off this one record. Each of those paths
        used to answer the question for itself, which is how the promise path
        came to accept a change the price path refused.
        """
        contract = self.get(contract_id)
        if contract.status in CLOSED_STATUSES:
            raise ConflictError(
                f"a closed contract cannot {action}",
                id=contract_id,
                status=contract.status,
            )
        return contract

    def set_maintenance_cadence(self, contract_id: str, *, days: int) -> Contract:
        """State how often the contract promises a preventive visit, 0 for none."""
        self.get(contract_id)
        cadence = check_integer(days, field="days", minimum=0, maximum=730)
        if 0 < cadence < 7:
            raise ValidationError(
                "a preventive cadence under a week is a standing visit, not a schedule",
                field="days",
                value=cadence,
            )
        with self._store.mutate(
            "contract.cadence_changed", ENTITY, contract_id, {"pm_interval_days": cadence}
        ):
            # Asked inside the write: read first, a contract closed in between
            # still took a new cadence, which is a promise the book says ended.
            self.require_open(contract_id, "take a new cadence")
            self._store.execute(
                "UPDATE service_contracts SET pm_interval_days = ?, updated_at = ? WHERE id = ?",
                (cadence, format_instant(self._store.clock.now()), contract_id),
            )
        return self.get(contract_id)

    def issued_periods(self, contract_id: str, day: date) -> list[tuple[date, date]]:
        rows = self._store.query_all(
            """SELECT p.period_start,p.period_end FROM invoice_periods p
            JOIN invoices i ON i.id=p.invoice_id WHERE p.contract_id=? AND i.issued_on<=?
            AND i.status!='draft'
            AND (i.voided_at IS NULL OR desk_day(i.voided_at)>?)""",
            (contract_id, day.isoformat(), day.isoformat()),
        )
        return [
            (date.fromisoformat(r.text("period_start")), date.fromisoformat(r.text("period_end")))
            for r in rows
        ]

    def billed_periods(self, contract_id: str) -> list[tuple[date, date]]:
        """Every period a bill that still stands covers, both ends."""
        rows = self._store.query_all(
            fill(
                "SELECT p.period_start AS period_start, p.period_end AS period_end"
                " FROM invoice_periods p JOIN invoices i ON i.id = p.invoice_id"
                " WHERE p.contract_id = ? AND {not_void}",
                not_void=not_void_sql("i"),
            ),
            (contract_id,),
        )
        return [
            (
                date.fromisoformat(row.text("period_start")),
                date.fromisoformat(row.text("period_end")),
            )
            for row in rows
        ]

    def _current(self, row: Row) -> Contract:
        item = Contract.from_row(row)
        return replace(
            item,
            price_cents=price_on(
                self._store, item.id, "fee", self._store.today(), item.price_cents
            ),
        )

    def get(self, contract_id: str) -> Contract:
        row = self._store.query_one("SELECT * FROM service_contracts WHERE id = ?", (contract_id,))
        if row is None:
            raise NotFoundError(f"no contract with id {contract_id}", entity=ENTITY, id=contract_id)
        return self._current(row)

    def find_by_code(self, customer_id: str, code: str) -> Contract | None:
        row = self._store.query_one(
            "SELECT * FROM service_contracts WHERE customer_id = ? AND code = ?",
            (customer_id, normalise_code(code)),
        )
        return None if row is None else self._current(row)

    def list_for_customer(self, customer_id: str) -> list[Contract]:
        rows = self._store.query_all(
            "SELECT * FROM service_contracts WHERE customer_id = ? ORDER BY code", (customer_id,)
        )
        return [self._current(row) for row in rows]

    def list_all(self) -> list[Contract]:
        """Every contract in the book, soonest to end first."""
        rows = self._store.query_all("SELECT * FROM service_contracts ORDER BY ends_on, code")
        return [self._current(row) for row in rows]

    def list_by_status(self, status: str) -> list[Contract]:
        chosen = check_choice(status, field="status", allowed=STATUSES)
        rows = self._store.query_all(
            "SELECT * FROM service_contracts WHERE status = ? ORDER BY ends_on", (chosen,)
        )
        return [self._current(row) for row in rows]
