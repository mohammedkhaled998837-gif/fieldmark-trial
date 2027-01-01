"""Which equipment a contract covers.

Coverage is a rule about two records at once: the contract names a customer, and
only equipment standing at that customer's sites may be covered. Keeping the
rule here means the contract itself stays a plain record.
"""

from __future__ import annotations

from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.assets import Asset, AssetRepository
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.validation import check_iso_date
from fieldmark.errors import ConflictError, NotFoundError, ValidationError

ENTITY = "contract"


class ContractCoverage:
    """Adds equipment to a contract and takes it off again."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._contracts = ContractRepository(store)
        self._assets = AssetRepository(store)

    def cover_asset(
        self, contract_id: str, asset_id: str, *, covered_from: str | None = None
    ) -> None:
        """Add equipment to the contract, if it belongs to the same customer."""
        contract = self._contracts.get(contract_id)
        asset = self._assets.get(asset_id)
        if asset.status == "retired":
            # A contract promises service on the equipment it names, and a
            # retired asset is one the customer has taken out of service: the
            # cover would bill for visits nobody will make on a machine that is
            # gone. The same rule keeps a job off it, in AssetRepository.for_site.
            raise ConflictError(
                "a retired asset cannot be taken under cover",
                contract_id=contract_id,
                asset_id=asset_id,
            )
        site_owner = self._store.query_one(
            "SELECT customer_id FROM sites WHERE id = ?", (asset.site_id,)
        )
        if site_owner is None or site_owner.text("customer_id") != contract.customer_id:
            raise ValidationError(
                "the equipment belongs to a different customer than the contract",
                field="asset_id",
                contract_customer=contract.customer_id,
            )
        clean_start = check_iso_date(covered_from or contract.starts_on, field="covered_from")
        if clean_start is None:
            raise ValidationError("covered_from is required", field="covered_from")
        if clean_start < contract.starts_on:
            raise ValidationError(
                "coverage cannot begin before the contract does",
                field="covered_from",
                contract_starts_on=contract.starts_on,
            )
        with self._store.mutate(
            "contract.asset_covered",
            ENTITY,
            contract_id,
            {"asset_id": asset_id, "covered_from": clean_start},
        ):
            # Asked inside the write, beside the row it protects: read first, a
            # contract cancelled in between still took new equipment under
            # cover the book says has ended.
            self._contracts.require_open(contract_id, "take new equipment")
            existing = self._store.query_one(
                "SELECT 1 FROM contract_assets WHERE contract_id = ? AND asset_id = ?",
                (contract_id, asset_id),
            )
            if existing is not None:
                raise ConflictError(
                    "this equipment is already covered by this contract", field="asset_id"
                )
            self._store.execute(
                "INSERT INTO contract_assets (contract_id, asset_id, covered_from)"
                " VALUES (?, ?, ?)",
                (contract_id, asset_id, clean_start),
            )

    def uncover_asset(self, contract_id: str, asset_id: str) -> None:
        """Remove equipment from a contract that is still open."""
        with self._store.mutate(
            "contract.asset_uncovered", ENTITY, contract_id, {"asset_id": asset_id}
        ):
            self._contracts.require_open(contract_id, "change its coverage")
            existing = self._store.query_one(
                "SELECT 1 FROM contract_assets WHERE contract_id = ? AND asset_id = ?",
                (contract_id, asset_id),
            )
            if existing is None:
                raise NotFoundError(
                    "that equipment is not covered by this contract",
                    entity=ENTITY,
                    asset_id=asset_id,
                )
            open_jobs = self._store.count(
                "SELECT count(*) FROM work_orders WHERE contract_id = ? AND asset_id = ?"
                " AND status NOT IN ('completed', 'cancelled', 'invoiced')",
                (contract_id, asset_id),
            )
            if open_jobs:
                # The visit is attended and billed under this contract, and the
                # equipment it was opened for would no longer be covered: the
                # job would fall outside the promise it was booked against.
                raise ConflictError(
                    "that equipment still has open work under this contract",
                    contract_id=contract_id,
                    asset_id=asset_id,
                    open_jobs=open_jobs,
                )
            self._store.execute(
                "DELETE FROM contract_assets WHERE contract_id = ? AND asset_id = ?",
                (contract_id, asset_id),
            )

    def coverage_on(self, contract_id: str, asset_id: str, day: date) -> str | None:
        """What the agreement covered on the local day of the call.

        A job done inside the term stays covered when it is billed after the
        term has run out, so an expired agreement is read by its dates.
        """
        from fieldmark.domain.terms import in_force

        contract = self._contracts.get(contract_id)
        if not in_force(
            self._store,
            contract.id,
            day,
            contract.status,
            start=contract.starts_on,
            end=contract.ends_on,
        ):
            return None
        row = self._store.query_one(
            "SELECT c.coverage FROM service_contracts c"
            " JOIN contract_assets a ON a.contract_id = c.id"
            " WHERE c.id = ? AND a.asset_id = ?"
            " AND ? BETWEEN c.starts_on AND c.ends_on AND a.covered_from <= ?",
            (contract_id, asset_id, day.isoformat(), day.isoformat()),
        )
        if row:
            return row.text("coverage")
        old = self._store.query_one(
            """SELECT action,json_extract(detail,'$.covered_from') AS start FROM audit_log
            WHERE entity_id=? AND action IN ('contract.asset_covered','contract.asset_uncovered')
            AND json_extract(detail,'$.asset_id')=? AND desk_day(recorded_at)<=?
            ORDER BY id DESC LIMIT 1""",
            (contract_id, asset_id, day.isoformat()),
        )
        if (
            old
            and old.text("action") == "contract.asset_covered"
            and old.text("start") <= day.isoformat()
        ):
            return contract.coverage
        return None

    def covered_assets(self, contract_id: str) -> list[Asset]:
        """Every asset the contract covers."""
        rows = self._store.query_all(
            "SELECT asset_id FROM contract_assets WHERE contract_id = ?", (contract_id,)
        )
        return [self._assets.get(row.text("asset_id")) for row in rows]
