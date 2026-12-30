"""Changing what a contract promises and what it costs.

# The declarations below say what this mixin calls on the contract repository;
# they are not bodies, so their arguments go unused.
# pylint: disable=unused-argument

A contract is drafted once and then argued with: the SLA on a priority moves, the
price is re-based from a day, and the periods that follow have to be the ones the
new price covers. Those edits live here, next to the read that says what the
contract already carries.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.contract_terms import PRIORITIES, periods_between
from fieldmark.domain.validation import check_choice, check_integer, check_iso_date
from fieldmark.errors import ConflictError, NotFoundError, ValidationError

ENTITY = "contract"
CLOSED_STATUSES = frozenset({"cancelled", "expired"})

if TYPE_CHECKING:
    from fieldmark.domain.contracts import Contract, SlaTerm


def _sla_term(*, priority: str, response_minutes: int, resolution_minutes: int) -> SlaTerm:
    """One promise, built where the contract's own type lives."""
    from fieldmark.domain.contracts import SlaTerm as Term

    return Term(
        priority=priority, response_minutes=response_minutes, resolution_minutes=resolution_minutes
    )


class ContractEdits:
    """The changes a live contract takes: its promises, its price, its periods."""

    _store: Store

    if TYPE_CHECKING:

        def get(self, contract_id: str) -> Contract: ...  # pylint: disable=unused-argument

        def require_open(  # pylint: disable=unused-argument
            self, contract_id: str, action: str
        ) -> Contract: ...

        def billed_periods(self, contract_id: str) -> list[tuple[date, date]]: ...  # pylint: disable=unused-argument

    def set_sla_term(
        self, contract_id: str, *, priority: str, response_minutes: int, resolution_minutes: int
    ) -> SlaTerm:
        """Change one promise, refusing a resolution sooner than its response."""
        # A promise is what the customer holds while the contract runs. A closed
        # contract that takes a new one is cover the book says has ended,
        # changed behind the customer's back.
        self.get(contract_id)  # pylint: disable=assignment-from-no-return
        chosen = check_choice(priority, field="priority", allowed=PRIORITIES)
        response = check_integer(response_minutes, field="response_minutes", minimum=1)
        resolution = check_integer(resolution_minutes, field="resolution_minutes", minimum=1)
        if resolution < response:
            raise ValidationError(
                "resolution cannot be promised sooner than response",
                field="resolution_minutes",
                response=response,
                resolution=resolution,
            )
        with self._store.mutate(
            "contract.sla_changed",
            ENTITY,
            contract_id,
            {
                "priority": chosen,
                "response_minutes": response,
                "resolution_minutes": resolution,
            },
        ):
            # Asked inside the write, beside the row it protects: read first, a
            # contract cancelled in between still took a new promise.
            self.require_open(contract_id, "take a new promise")
            self._store.execute(
                "INSERT INTO contract_sla_terms (contract_id, priority, response_minutes,"
                " resolution_minutes) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (contract_id, priority) DO UPDATE SET"
                " response_minutes = excluded.response_minutes,"
                " resolution_minutes = excluded.resolution_minutes",
                (contract_id, chosen, response, resolution),
            )
        return _sla_term(priority=chosen, response_minutes=response, resolution_minutes=resolution)

    def sla_terms(self, contract_id: str) -> list[SlaTerm]:
        self.get(contract_id)
        rows = self._store.query_all(
            "SELECT priority, response_minutes, resolution_minutes FROM contract_sla_terms"
            " WHERE contract_id = ? ORDER BY CASE priority"
            " WHEN 'low' THEN 1 WHEN 'normal' THEN 2 WHEN 'high' THEN 3 ELSE 4 END",
            (contract_id,),
        )
        return [
            _sla_term(
                priority=row.text("priority"),
                response_minutes=row.integer("response_minutes"),
                resolution_minutes=row.integer("resolution_minutes"),
            )
            for row in rows
        ]

    def term_for(self, contract_id: str, priority: str) -> SlaTerm:
        """The promise this contract makes for one priority."""
        chosen = check_choice(priority, field="priority", allowed=PRIORITIES)
        for term in self.sla_terms(contract_id):
            if term.priority == chosen:
                return term
        raise NotFoundError(
            f"contract {contract_id} makes no promise for {chosen} work",
            entity=ENTITY,
            priority=chosen,
        )

    def billing_periods(
        self, contract_id: str, *, first: str, last: str
    ) -> list[tuple[date, date]]:
        """The billing periods that overlap a date range, inside the contract's term.

        A contract stops billing when it ends, whatever range is asked for, so a
        period after the end date is never offered for invoicing.
        """
        contract = self.get(contract_id)  # pylint: disable=assignment-from-no-return
        start = check_iso_date(first, field="from")
        end = check_iso_date(last, field="to")
        if start is None or end is None:
            raise ValidationError("a date range needs both ends", field="from")
        first_day = max(date.fromisoformat(start), contract.start_date)
        last_day = min(date.fromisoformat(last), contract.end_date)
        if last_day < first_day:
            return []
        return periods_between(
            contract.start_date,
            contract.billing_cadence,
            first_day,
            last_day,
        )

    def reprice(self, contract_id: str, *, price_cents: int, from_day: str) -> Contract:
        """Change the fee from a day, once the book has been billed up to it.

        The fee is read off the contract each time a period is billed, so a
        change today would quietly reprice every period still unbilled behind
        it as well as the ones ahead. A period already billed cannot be touched
        either. The change is therefore allowed only from the day the book has
        been billed up to: everything before it is on a bill, everything from it
        is not.
        """
        with self._store.transaction():
            # The contract, the periods already billed and the change itself
            # are one transaction: the check that the contract is still open
            # has to be asked beside the row it protects, and the bill it has
            # to be read beside the price it re-bases.
            self.require_open(contract_id, "take a new price")
            contract = self.get(contract_id)  # pylint: disable=assignment-from-no-return
            price = check_integer(price_cents, field="price_cents", minimum=1)
            start = check_iso_date(from_day, field="from")
            if start is None:
                raise ValidationError("a price change needs the day it starts", field="from")
            first = date.fromisoformat(start)
            if first < contract.start_date:
                raise ValidationError(
                    "a price change cannot start before the contract does",
                    field="from",
                    starts_on=contract.starts_on,
                )
            if first > contract.end_date:
                raise ValidationError(
                    "a price change cannot start after the contract ends",
                    field="from",
                    ends_on=contract.ends_on,
                )
            holding = next(
                (
                    period
                    for period in periods_between(
                        contract.start_date, contract.billing_cadence, contract.start_date, first
                    )
                    if period[0] <= first < period[1]
                ),
                None,
            )
            if holding is None or holding[0] != first:
                # The fee is charged for a whole period, so a change in the middle of
                # one would reprice the days before it as well. It has to start on a
                # period's own first day.
                raise ValidationError(
                    "a price change has to start on a billing period",
                    field="from",
                    period_starts=holding[0].isoformat() if holding is not None else None,
                )
            billed = self.billed_periods(contract_id)  # pylint: disable=assignment-from-no-return
            ahead = [end for _start, end in billed if end > first]
            if ahead:
                raise ConflictError(
                    "a period from that day has already been billed",
                    id=contract_id,
                    billed_to=max(ahead).isoformat(),
                )
            behind = [
                period
                for period in periods_between(
                    contract.start_date, contract.billing_cadence, contract.start_date, first
                )
                if period[1] <= first and period not in billed
            ]
            if behind:
                raise ConflictError(
                    "a period before that day is still unbilled: bill it first",
                    id=contract_id,
                    unbilled_from=behind[0][0].isoformat(),
                )
            with self._store.mutate(
                "contract.repriced", ENTITY, contract_id, {"from": start, "price": price}
            ):
                # Asked inside the write, for the reason the cadence is.
                self.require_open(contract_id, "take a new price")
                self._store.execute(
                    "UPDATE service_contracts SET price_cents = ?, updated_at = ? WHERE id = ?",
                    (price, format_instant(self._store.clock.now()), contract_id),
                )
            return self.get(contract_id)
