"""The life a contract moves through.

Draft, active, suspended, cancelled, expired. Each move is checked against the
table below rather than against ad-hoc conditions scattered through the code,
so a state that cannot be reached is a state that cannot be written.
"""

from __future__ import annotations

from datetime import date

from fieldmark.clock import format_instant, local_day
from fieldmark.db.store import Store
from fieldmark.domain.contract_terms import periods_between, uncovered
from fieldmark.domain.contracts import Contract, ContractRepository
from fieldmark.domain.validation import optional_text
from fieldmark.errors import ConflictError

ENTITY = "contract"
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "draft": ("active", "cancelled"),
    "active": ("suspended", "cancelled", "expired"),
    "suspended": ("active", "cancelled"),
    "cancelled": (),
    "expired": (),
}


class ContractLifecycle:
    """Moves a contract between states, refusing the moves it cannot make."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._contracts = ContractRepository(store)

    def covered_assets(self, contract_id: str) -> list[object]:
        """The equipment a contract covers, as identifiers."""
        rows = self._store.query_all(
            "SELECT asset_id FROM contract_assets WHERE contract_id = ?", (contract_id,)
        )
        return [row.text("asset_id") for row in rows]

    def activate(self, contract_id: str) -> Contract:
        """Put a draft contract into force."""
        return self._transition(contract_id, "active", requires_coverage=True)

    def suspend(self, contract_id: str, reason: str) -> Contract:
        """Stop attending while the contract still stands."""
        return self._transition(contract_id, "suspended", reason=reason)

    def resume(self, contract_id: str) -> Contract:
        """Put a suspended contract back into force."""
        return self._transition(contract_id, "active")

    def cancel(self, contract_id: str, reason: str) -> Contract:
        """End a contract early, on the record, once its earned fee is billed."""
        with self._store.transaction():
            # The bill the term has earned and the closing of the term are one
            # move: a bill landing between the check and the close would be a
            # period the book can never ask for.
            contract = self._contracts.get(contract_id)
            if contract.status == "active":
                today = local_day(self._store.clock.now(), self._zone_of(contract))
                unbilled = self._unbilled_until(contract, today)
                if unbilled is not None:
                    raise ConflictError(
                        "the contract has served a period that is not billed yet. "
                        f"Use report contract-unbilled and invoice contract {contract.code} "
                        f"from {unbilled} before contract cancel",
                        id=contract_id,
                        unbilled_from=unbilled.isoformat(),
                    )
            updated = self._transition(contract_id, "cancelled", reason=reason)
            if contract.status != "draft":
                last = local_day(self._store.clock.now(), self._zone_of(contract))
                self._store.execute(
                    "UPDATE service_contracts SET cancelled_on=? WHERE id=?",
                    (last.isoformat(), contract_id),
                )
            return updated

    def _unbilled_until(self, contract: Contract, today: date) -> date | None:
        """The first day of a period the contract served and no bill covers."""
        last = min(today, contract.end_date)
        if last < contract.start_date:
            return None
        billed = ContractRepository(self._store).billed_periods(contract.id)
        for start, end in periods_between(
            contract.start_date, contract.billing_cadence, contract.start_date, last
        ):
            if end <= today and (gaps := uncovered(start, end, billed)):
                return gaps[0][0]
        return None

    def _zone_of(self, contract: Contract) -> str:
        """The zone the term is read in: where the equipment it covers stands.

        A contract has no clock of its own, and the calendar that decides
        whether its last day has gone by is the one at the places it covers.
        With nothing covered yet the term is read in UTC.
        """
        rows = self._store.query_all(
            "SELECT s.timezone AS timezone FROM contract_assets ca"
            " JOIN assets a ON a.id = ca.asset_id JOIN sites s ON s.id = a.site_id"
            " WHERE ca.contract_id = ? ORDER BY ca.asset_id LIMIT 1",
            (contract.id,),
        )
        return rows[0].text("timezone") if rows else "UTC"

    def expire(self, contract_id: str) -> Contract:
        """Close a contract that has reached its end date."""
        with self._store.transaction():
            # The end date and the unbilled periods are read in the same
            # transaction that closes the term, for the reason cancel does.
            contract = self._contracts.get(contract_id)
            today = local_day(self._store.clock.now(), self._zone_of(contract))
            if contract.end_date > today:
                raise ConflictError(
                    "the contract has not reached its end date",
                    id=contract_id,
                    ends_on=contract.ends_on,
                )
            unbilled = self._unbilled_until(contract, contract.end_date)
            if unbilled is not None:
                # Expiring is the other way a term closes, and it closes billing
                # the same way: the fee for the cover the customer already had
                # would never be asked for.
                raise ConflictError(
                    "the contract served a period that is not billed yet",
                    id=contract_id,
                    unbilled_from=unbilled.isoformat(),
                )
            return self._transition(contract_id, "expired")

    def _transition(
        self,
        contract_id: str,
        target: str,
        *,
        reason: str | None = None,
        requires_coverage: bool = False,
    ) -> Contract:
        self._contracts.get(contract_id)
        detail: dict[str, object] = {"to": target}
        if reason is not None:
            detail["reason"] = optional_text(reason, field="reason", maximum=500)
        with self._store.mutate(f"contract.{target}", ENTITY, contract_id, detail):
            # The state table and the equipment are read inside the write: read
            # first, two moves from one reading each passed and a contract was
            # cancelled and put back into force at once.
            contract = self._contracts.get(contract_id)
            if target not in ALLOWED_TRANSITIONS[contract.status]:
                raise ConflictError(
                    f"a contract cannot move from {contract.status} to {target}",
                    id=contract_id,
                    status=contract.status,
                    target=target,
                )
            if requires_coverage and not self.covered_assets(contract_id):
                raise ConflictError(
                    "a contract cannot come into force before it covers any equipment",
                    id=contract_id,
                )
            self._store.execute(
                "UPDATE service_contracts SET status = ?, updated_at = ? WHERE id = ?",
                (target, format_instant(self._store.clock.now()), contract_id),
            )
        return self._contracts.get(contract_id)
