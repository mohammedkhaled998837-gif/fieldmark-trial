"""Billing a contract period, and refusing to bill one twice.

A contract is billed for the period it served, at the price that stood for it.
The arithmetic is small; the promise is not, because a period billed twice is
money taken from a customer that the book cannot give back quietly. The rule
that refuses it lives next to the bill it guards.
"""

# The declarations below say what this mixin calls on the billing service; they
# are not bodies, so their arguments go unused.
# pylint: disable=unused-argument

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import not_void_sql
from fieldmark.domain.contract_terms import (
    billing_window,
    days_between,
    overlap_days,
    prorate_slice,
)
from fieldmark.domain.sql import fill
from fieldmark.domain.terms import price_on
from fieldmark.domain.validation import check_iso_date
from fieldmark.errors import ConflictError
from fieldmark.ids import INVOICE_PERIOD

if TYPE_CHECKING:
    from fieldmark.domain.billing_reads import Invoice, InvoiceLine
    from fieldmark.domain.contracts import ContractRepository


class ContractBilling:
    """The bill a contract raises for the periods it has served."""

    _store: Store
    lines: Callable[[str], list[InvoiceLine]]
    _contracts: ContractRepository

    if TYPE_CHECKING:

        def _draft(
            self,
            *,
            number: str,
            customer_id: str,
            lines: list[tuple[str, str, int, int, int, int]],
            contract_id: str | None = None,
            quote_id: str | None = None,
        ) -> Invoice: ...

    def _check_last_day(self, subject: str, code: str, last: str) -> None:
        row = self._store.query_one(
            "SELECT cancelled_on FROM service_contracts WHERE id=?", (subject,)
        )
        day = row.optional_text("cancelled_on") if row else None
        if not day:
            raise ConflictError(
                "only a contract that has been in force can be billed",
                id=subject,
                status="cancelled",
            )
        if (check_iso_date(last, field="to") or "") > day:
            raise ConflictError(
                f"{code} ended on {day}. Use invoice contract {code} with --to {day} or earlier"
            )

    def invoice_contract_period(
        self, contract_id: str, *, number: str, first: str, last: str
    ) -> Invoice:
        """Bill the fee of every period that falls in a range, prorated at the edges."""
        with self._store.transaction():
            # The contract, its price and the periods it has are read inside
            # the transaction that bills them: a reprice or a void landing
            # between the read and the write billed a fee the agreement no
            # longer carried, or one that had already been taken off the book.
            contract = self._contracts.get(contract_id)
            if contract.status == "cancelled":
                self._check_last_day(contract_id, contract.code, last)
            elif contract.status not in {"active", "suspended", "expired"}:
                raise ConflictError(
                    "only a contract that has been in force can be billed",
                    id=contract_id,
                    status=contract.status,
                )
            window = billing_window(
                first=first, last=last, end_date=contract.end_date, contract_id=contract_id
            )
            lines: list[tuple[str, str, int, int, int, int]] = []
            billed: list[tuple[date, date]] = []
            for period_start, period_end in self._contracts.billing_periods(
                contract_id, first=first, last=last
            ):
                days = (period_end - period_start).days
                charged_from = max(period_start, window[0])
                charged_to = min(period_end, window[1])
                used = days_between(charged_from, charged_to)
                if used == 0:
                    continue
                # The fee is measured from the period's own first day, so the days
                # this range leaves out stay billable and the days it takes are
                # charged exactly once: a period billed in weeks still comes to its
                # fee, and a range that starts mid-period charges the part it covers.
                amount = prorate_slice(
                    price_on(self._store, contract_id, "fee", period_start, contract.price_cents),
                    before=days_between(period_start, charged_from),
                    taken=used,
                    total=days,
                )
                if amount == 0:
                    continue
                label = f"{contract.code} {charged_from.isoformat()} to {charged_to.isoformat()}"
                lines.append(("contract_fee", label, 1, amount, amount, contract.tax_rate_bp))
                billed.append((charged_from, charged_to))
            if not lines:
                raise ConflictError("no billable period falls inside that range", id=contract_id)
            with self._store.transaction():
                self._refuse_double_billing(contract_id, billed)
                invoice = self._draft(  # pylint: disable=assignment-from-no-return
                    number=number,
                    customer_id=contract.customer_id,
                    lines=lines,
                    contract_id=contract_id,
                )
                now = format_instant(self._store.clock.now())
                fee_lines = [line for line in self.lines(invoice.id) if line.kind == "contract_fee"]
                for line, (charged_from, charged_to) in zip(fee_lines, billed, strict=False):
                    self._store.execute(
                        "UPDATE invoice_lines SET covers_from = ?, covers_to = ? WHERE id = ?",
                        (charged_from.isoformat(), charged_to.isoformat(), line.id),
                    )
                for period_start, period_end in billed:
                    self._store.execute(
                        "INSERT INTO invoice_periods"
                        " (id, invoice_id, contract_id, period_start, period_end, created_at)"
                        " VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            self._store.ids.new(INVOICE_PERIOD),
                            invoice.id,
                            contract_id,
                            period_start.isoformat(),
                            period_end.isoformat(),
                            now,
                        ),
                    )
            return invoice

    def _refuse_double_billing(self, contract_id: str, wanted: list[tuple[date, date]]) -> None:
        """Stop a period that is already on a live invoice from being billed again.

        A void invoice does not count: voiding is how a wrong bill is taken out
        of the book, and the period has to be billable again afterwards.
        """
        rows = self._store.query_all(
            fill(
                "SELECT p.period_start, p.period_end, i.number FROM invoice_periods p"
                " JOIN invoices i ON i.id = p.invoice_id"
                " WHERE p.contract_id = ? AND {not_void}",
                not_void=not_void_sql(),
            ),
            (contract_id,),
        )
        conflicts: dict[str, date] = {}
        for row in rows:
            taken = (
                date.fromisoformat(row.text("period_start")),
                date.fromisoformat(row.text("period_end")),
            )
            for period in wanted:
                if overlap_days(period, taken) > 0:
                    conflicts.setdefault(row.text("number"), period[0])
        if conflicts:
            numbers = sorted(conflicts, key=lambda number: (conflicts[number], number))
            steps = ", ".join(f"invoice show {number}" for number in numbers)
            raise ConflictError(
                f"that period is already on an invoice. Use {steps} to check the covered dates",
                id=contract_id,
                number=numbers[0],
                period_start=conflicts[numbers[0]].isoformat(),
            )
