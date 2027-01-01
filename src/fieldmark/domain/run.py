"""The monthly invoice run: bill every contract that has a period in the month.

A service business bills the same way every month. Doing it one contract at a
time is how a period gets forgotten, so this module walks every contract in
force, bills the periods that fall inside the month, and reports what it did.

A contract that has already been billed for that month is skipped rather than
billed twice: the run is safe to repeat. One cancelled during the month is billed
for the days it served.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.db.store import Store
from fieldmark.domain.billing import BillingService
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.fee_end import last_day_served, unbilled_days
from fieldmark.domain.terms import in_force
from fieldmark.errors import FieldmarkError, ValidationError


@dataclass(frozen=True)
class RunLine:
    """What happened to one contract during the run."""

    contract_code: str
    status: str
    invoice_number: str | None
    total_cents: int
    note: str


@dataclass(frozen=True)
class RunReport:
    """The whole run, in the order the contracts were read."""

    month: str
    lines: tuple[RunLine, ...]

    @property
    def billed(self) -> int:
        return sum(1 for line in self.lines if line.status == "billed")

    @property
    def skipped(self) -> int:
        return sum(1 for line in self.lines if line.status == "skipped")

    @property
    def failed(self) -> int:
        return sum(1 for line in self.lines if line.status == "failed")

    @property
    def total_cents(self) -> int:
        return sum(line.total_cents for line in self.lines if line.status == "billed")


def month_bounds(month: str) -> tuple[date, date]:
    """The first and last day of ``YYYY-MM``, refusing anything else."""
    if len(month) != 7 or month[4] != "-" or not month.replace("-", "").isdigit():
        raise ValidationError("a month reads YYYY-MM", field="month", value=month)
    year, number = int(month[:4]), int(month[5:])
    if not 1 <= number <= 12:
        raise ValidationError("a month is between 01 and 12", field="month", value=month)
    first = date(year, number, 1)
    following = date(year + (number == 12), (number % 12) + 1, 1)
    return first, following - timedelta(days=1)


class InvoiceRun:
    """Bills every contract in force for one month, once."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._contracts = ContractRepository(store)
        self._billing = BillingService(store)

    def _number(self, contract_id: str, code: str, first: date, last: date) -> tuple[str, bool]:
        """Codes belong to an account. A number belongs to the entire book."""
        suffix = 1
        while True:
            tail = first.strftime("-%Y%m") + (f"-{suffix}" if suffix > 1 else "")
            number = code[: 24 - len(tail)] + tail
            invoice = self._billing.find_by_number(number)
            if invoice is None:
                return number, False
            if invoice.status != "void" and self._store.count(
                """SELECT count(*) FROM invoice_periods WHERE invoice_id=? AND contract_id=?
                AND period_start<=? AND period_end>?""",
                (invoice.id, contract_id, last.isoformat(), first.isoformat()),
            ):
                return number, True
            suffix += 1

    def run(self, *, month: str, customer_id: str | None = None) -> RunReport:
        """Bill the month for every contract in force, reporting each outcome."""
        first, last = month_bounds(month)
        contracts = [
            contract
            for contract in self._contracts.list_all()
            if (customer_id is None or contract.customer_id == customer_id)
            and (
                (contract.status == "active" and contract.start_date > last)
                or (
                    in_force(
                        self._store,
                        contract.id,
                        min(last, contract.end_date),
                        contract.status,
                        start=contract.starts_on,
                        end=contract.ends_on,
                    )
                    and contract.end_date >= first
                )
                or self._served(contract, first, last)
            )
        ]
        lines: list[RunLine] = []
        for contract in contracts:
            if contract.status != "cancelled":
                lines.append(self._bill(contract, first, last, "drafted for review"))
                continue
            left = unbilled_days(self._store, contract, first, last)
            if not left:
                lines.append(RunLine(contract.code, "skipped", None, 0, "nothing left to bill"))
            for start, end in left:
                lines.append(self._bill(contract, start, end, f"cancelled, billed to {end}"))
        return RunReport(month=month, lines=tuple(lines))

    def _served(self, contract: Contract, first: date, last: date) -> bool:
        """Whether a contract cancelled since then was still running in the month."""
        stopped = last_day_served(self._store, contract)
        return stopped is not None and contract.start_date <= last and stopped >= first

    def _bill(self, contract: Contract, first: date, last: date, note: str) -> RunLine:
        number, billed = self._number(contract.id, contract.code, first, last)
        if billed:
            return RunLine(contract.code, "skipped", number, 0, "already billed for this month")
        try:
            invoice = self._billing.invoice_contract_period(
                contract.id, number=number, first=first.isoformat(), last=last.isoformat()
            )
        except FieldmarkError as refused:
            return RunLine(contract.code, "failed", None, 0, refused.message)
        if invoice.total_cents == 0:
            return RunLine(contract.code, "skipped", number, 0, "nothing fell due")
        return RunLine(contract.code, "billed", invoice.number, invoice.total_cents, note)
