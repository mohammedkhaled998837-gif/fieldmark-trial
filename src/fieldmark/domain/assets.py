"""Assets: the equipment itself, and the state it is in."""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.clock import format_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    check_iso_date,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from fieldmark.ids import ASSET

ENTITY = "asset"
CRITICALITIES = ("low", "normal", "high", "critical")
STATUSES = ("in_service", "out_of_service", "retired")
_TERMINAL_STATUS = "retired"


@dataclass(frozen=True)
class Asset:
    """One piece of equipment at a site."""

    id: str
    site_id: str
    code: str
    name: str
    category: str
    manufacturer: str | None
    model: str | None
    serial_number: str | None
    installed_on: str | None
    warranty_until: str | None
    criticality: str
    status: str
    meter_reading: int
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Asset:
        return cls(
            id=row.text("id"),
            site_id=row.text("site_id"),
            code=row.text("code"),
            name=row.text("name"),
            category=row.text("category"),
            manufacturer=row.optional_text("manufacturer"),
            model=row.optional_text("model"),
            serial_number=row.optional_text("serial_number"),
            installed_on=row.optional_text("installed_on"),
            warranty_until=row.optional_text("warranty_until"),
            criticality=row.text("criticality"),
            status=row.text("status"),
            meter_reading=row.integer("meter_reading"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


class AssetRepository:
    """Reads and writes asset records through the store."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._sites = SiteRepository(store)

    def create(
        self,
        *,
        site_id: str,
        code: str,
        name: str,
        category: str,
        manufacturer: str | None = None,
        model: str | None = None,
        serial_number: str | None = None,
        installed_on: str | None = None,
        warranty_until: str | None = None,
        criticality: str = "normal",
    ) -> Asset:
        """Register equipment at a site."""
        self._sites.get(site_id)
        normalised_code = normalise_code(code)
        clean_name = require_text(name, field="name", maximum=120)
        clean_category = require_text(category, field="category", maximum=48).lower()
        maker = optional_text(manufacturer, field="manufacturer", maximum=80)
        model_name = optional_text(model, field="model", maximum=80)
        serial = optional_text(serial_number, field="serial_number", maximum=80)
        installed = check_iso_date(installed_on, field="installed_on")
        warranty = check_iso_date(warranty_until, field="warranty_until")
        if installed and warranty and warranty < installed:
            raise ValidationError(
                "warranty_until cannot be earlier than installed_on",
                field="warranty_until",
            )
        level = check_choice(criticality, field="criticality", allowed=CRITICALITIES)
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            if self.find_by_code(site_id, normalised_code) is not None:
                raise ConflictError(
                    f"asset code {normalised_code} already exists at this site",
                    field="code",
                    value=normalised_code,
                )
            if serial and maker and model_name:
                twin = self._store.query_one(
                    "SELECT id FROM assets"
                    " WHERE manufacturer = ? AND model = ? AND serial_number = ?",
                    (maker, model_name, serial),
                )
                if twin is not None:
                    raise ConflictError(
                        "another asset carries the same manufacturer, model and serial number",
                        field="serial_number",
                        existing_id=twin.text("id"),
                    )
            asset_id = self._store.ids.new(ASSET)
            self._store.execute(
                "INSERT INTO assets (id, site_id, code, name, category, manufacturer, model,"
                " serial_number, installed_on, warranty_until, criticality, status, meter_reading,"
                " created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'in_service', 0, ?, ?)",
                (
                    asset_id,
                    site_id,
                    normalised_code,
                    clean_name,
                    clean_category,
                    maker,
                    model_name,
                    serial,
                    installed,
                    warranty,
                    level,
                    now,
                    now,
                ),
            )
            self._store.audit(
                "asset.created",
                ENTITY,
                asset_id,
                {"site_id": site_id, "code": normalised_code, "criticality": level},
            )
        return self.get(asset_id)

    def record_meter_reading(self, asset_id: str, reading: int) -> Asset:
        """Record a meter that only ever counts up."""
        value = check_integer(reading, field="meter_reading", minimum=0)
        if self.get(asset_id).meter_reading == value:
            # Nothing to write, so nothing to record: a reading equal to the one
            # on file says the meter did not move.
            return self.get(asset_id)
        with self._store.mutate(
            "asset.meter_recorded",
            ENTITY,
            asset_id,
            {"to": value},
        ):
            # The last reading is read inside the write that replaces it: read
            # first, two readings taken from one reading of the row each passed
            # the "counts up" check, and the meter went backwards.
            current = self.get(asset_id)
            if value < current.meter_reading:
                raise ValidationError(
                    "a meter reading cannot be lower than the last recorded one",
                    field="meter_reading",
                    previous=current.meter_reading,
                    value=value,
                )
            self._store.execute(
                "UPDATE assets SET meter_reading = ?, updated_at = ? WHERE id = ?",
                (value, format_instant(self._store.clock.now()), asset_id),
            )
        return self.get(asset_id)

    def change_status(self, asset_id: str, status: str) -> Asset:
        """Move an asset between service states; retirement is final."""
        target = check_choice(status, field="status", allowed=STATUSES)
        if self.get(asset_id).status == target:
            # Already in that state: a change that changes nothing is not one.
            return self.get(asset_id)
        with self._store.mutate("asset.status_changed", ENTITY, asset_id, {"to": target}):
            # Retirement is final, so the state it is final about is read inside
            # the write: read first, two changes from one reading each passed and
            # a retired asset came back into service.
            current = self.get(asset_id)
            if current.status == _TERMINAL_STATUS:
                raise ConflictError(
                    "a retired asset cannot change status again",
                    id=asset_id,
                    status=current.status,
                )
            self._store.execute(
                "UPDATE assets SET status = ?, updated_at = ? WHERE id = ?",
                (target, format_instant(self._store.clock.now()), asset_id),
            )
        return self.get(asset_id)

    def for_site(self, site_id: str, asset_id: str) -> Asset:
        """The equipment, once it is known to stand there and still be in the book.

        A job names a place and a piece of equipment, and the two have to agree.
        Retirement is final, so a job opened against a retired asset is work on
        something the customer has taken out of service: the visit is planned,
        attended and billed against equipment that is not there.
        """
        asset = self.get(asset_id)
        if asset.site_id != site_id:
            raise ValidationError(
                "the equipment does not stand at that site",
                field="asset_id",
                site_id=site_id,
            )
        if asset.status == _TERMINAL_STATUS:
            raise ConflictError(
                "a retired asset cannot take new work", asset_id=asset_id, status=asset.status
            )
        return asset

    def get(self, asset_id: str) -> Asset:
        row = self._store.query_one("SELECT * FROM assets WHERE id = ?", (asset_id,))
        if row is None:
            raise NotFoundError(f"no asset with id {asset_id}", entity=ENTITY, id=asset_id)
        return Asset.from_row(row)

    def find_by_code(self, site_id: str, code: str) -> Asset | None:
        row = self._store.query_one(
            "SELECT * FROM assets WHERE site_id = ? AND code = ?",
            (site_id, normalise_code(code)),
        )
        return None if row is None else Asset.from_row(row)

    def list_all(self) -> list[Asset]:
        """Every asset in the book, by site and tag."""
        rows = self._store.query_all("SELECT * FROM assets ORDER BY site_id, code")
        return [Asset.from_row(row) for row in rows]

    def list_for_site(self, site_id: str) -> list[Asset]:
        rows = self._store.query_all(
            "SELECT * FROM assets WHERE site_id = ? ORDER BY code", (site_id,)
        )
        return [Asset.from_row(row) for row in rows]
