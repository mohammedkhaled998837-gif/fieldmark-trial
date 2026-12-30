"""Sites: the places equipment stands and work is carried out.

A site owns the local timezone and the hours during which a technician may
attend, which is what response-time promises are later measured against.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from zoneinfo import ZoneInfo

from fieldmark.clock import format_instant, local_day, parse_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.validation import (
    check_clock_time,
    check_timezone,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from fieldmark.ids import SITE

ENTITY = "site"


@dataclass(frozen=True)
class Site:
    """One serviced location belonging to a customer."""

    id: str
    customer_id: str
    code: str
    name: str
    timezone: str
    address_line1: str | None
    address_line2: str | None
    city: str | None
    region: str | None
    postal_code: str | None
    country: str
    service_window_start: str
    service_window_end: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Site:
        return cls(
            id=row.text("id"),
            customer_id=row.text("customer_id"),
            code=row.text("code"),
            name=row.text("name"),
            timezone=row.text("timezone"),
            address_line1=row.optional_text("address_line1"),
            address_line2=row.optional_text("address_line2"),
            city=row.optional_text("city"),
            region=row.optional_text("region"),
            postal_code=row.optional_text("postal_code"),
            country=row.text("country"),
            service_window_start=row.text("service_window_start"),
            service_window_end=row.text("service_window_end"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


def _window_is_open(start: str, end: str) -> bool:
    return start < end


class SiteRepository:
    """Reads and writes sites through the store."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._customers = CustomerRepository(store)

    def create(
        self,
        *,
        customer_id: str,
        code: str,
        name: str,
        timezone: str,
        address_line1: str | None = None,
        address_line2: str | None = None,
        city: str | None = None,
        region: str | None = None,
        postal_code: str | None = None,
        country: str = "",
        service_window_start: str = "08:00",
        service_window_end: str = "18:00",
    ) -> Site:
        """Add a location to an existing account."""
        self._customers.get(customer_id)
        normalised_code = normalise_code(code)
        clean_name = require_text(name, field="name", maximum=120)
        zone = check_timezone(timezone)
        start = check_clock_time(service_window_start, field="service_window_start")
        end = check_clock_time(service_window_end, field="service_window_end")
        if not _window_is_open(start, end):
            raise ValidationError(
                "the service window must start before it ends",
                field="service_window_end",
                start=start,
                end=end,
            )
        country_code = (country or "").strip().upper()
        if country_code and len(country_code) != 2:
            raise ValidationError("country must be a two-letter code", field="country")
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            if self.find_by_code(customer_id, normalised_code) is not None:
                raise ConflictError(
                    f"site code {normalised_code} already exists for this customer",
                    field="code",
                    value=normalised_code,
                )
            site_id = self._store.ids.new(SITE)
            self._store.execute(
                "INSERT INTO sites (id, customer_id, code, name, timezone, address_line1,"
                " address_line2, city, region, postal_code, country, service_window_start,"
                " service_window_end, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    site_id,
                    customer_id,
                    normalised_code,
                    clean_name,
                    zone,
                    optional_text(address_line1, field="address_line1", maximum=120),
                    optional_text(address_line2, field="address_line2", maximum=120),
                    optional_text(city, field="city", maximum=80),
                    optional_text(region, field="region", maximum=80),
                    optional_text(postal_code, field="postal_code", maximum=20),
                    country_code,
                    start,
                    end,
                    now,
                    now,
                ),
            )
            self._store.audit(
                "site.created",
                ENTITY,
                site_id,
                {"customer_id": customer_id, "code": normalised_code, "timezone": zone},
            )
        return self.get(site_id)

    def set_service_window(self, site_id: str, *, start: str, end: str) -> Site:
        """Change the hours a technician may attend the site."""
        current = self.get(site_id)
        clean_start = check_clock_time(start, field="service_window_start")
        clean_end = check_clock_time(end, field="service_window_end")
        if not _window_is_open(clean_start, clean_end):
            raise ValidationError(
                "the service window must start before it ends",
                field="service_window_end",
                start=clean_start,
                end=clean_end,
            )
        if (current.service_window_start, current.service_window_end) == (clean_start, clean_end):
            return current
        self._refuse_a_window_that_shuts_out_a_visit(current, clean_start, clean_end)
        with self._store.mutate(
            "site.window_changed",
            ENTITY,
            site_id,
            {
                "from": [current.service_window_start, current.service_window_end],
                "to": [clean_start, clean_end],
            },
        ):
            self._store.execute(
                "UPDATE sites SET service_window_start = ?, service_window_end = ?, updated_at = ?"
                " WHERE id = ?",
                (clean_start, clean_end, format_instant(self._store.clock.now()), site_id),
            )
        return self.get(site_id)

    def _refuse_a_window_that_shuts_out_a_visit(self, site: Site, opens: str, closes: str) -> None:
        """A window cannot be narrowed past a visit already booked inside it.

        The rota refuses a visit outside the attended hours when it is booked,
        and it asked that question against the window as it stood then. A window
        changed afterwards leaves the visits it no longer covers in the plan: the
        technician is booked to stand in front of a customer at an hour the site
        says nobody is there, and the promise against the job runs on regardless.
        """
        zone = ZoneInfo(site.timezone)
        today = local_day(self._store.clock.now(), site.timezone)
        rows = self._store.query_all(
            "SELECT r.starts_at AS starts_at, r.ends_at AS ends_at, w.code AS code"
            " FROM rota_assignments r JOIN work_orders w ON w.id = r.work_order_id"
            " WHERE w.site_id = ? ORDER BY r.starts_at",
            (site.id,),
        )
        for row in rows:
            start = parse_instant(row.text("starts_at")).astimezone(zone)
            end = parse_instant(row.text("ends_at")).astimezone(zone)
            if start.date() < today:
                continue
            outside = (
                start.time() < time.fromisoformat(opens)
                or end.time() > time.fromisoformat(closes)
                or end.date() != start.date()
            )
            if outside:
                raise ConflictError(
                    "a visit is already booked outside those hours",
                    site_id=site.id,
                    work_order=row.text("code"),
                    starts_at=start.isoformat(),
                    ends_at=end.isoformat(),
                    opens=opens,
                    closes=closes,
                )

    def get(self, site_id: str) -> Site:
        row = self._store.query_one("SELECT * FROM sites WHERE id = ?", (site_id,))
        if row is None:
            raise NotFoundError(f"no site with id {site_id}", entity=ENTITY, id=site_id)
        return Site.from_row(row)

    def for_customer(self, customer_id: str, site_id: str) -> Site:
        """The site, once it is known to belong to that customer.

        A quote and a job both name a place and an account, and both used to
        compare the two themselves. The comparison lives here now, so the next
        path that reads a site for an account inherits it rather than copying it.
        """
        site = self.get(site_id)
        if site.customer_id != customer_id:
            raise ValidationError(
                "the site belongs to a different customer",
                field="site_id",
                customer_id=customer_id,
            )
        return site

    def find_by_code(self, customer_id: str, code: str) -> Site | None:
        row = self._store.query_one(
            "SELECT * FROM sites WHERE customer_id = ? AND code = ?",
            (customer_id, normalise_code(code)),
        )
        return None if row is None else Site.from_row(row)

    def list_for_customer(self, customer_id: str) -> list[Site]:
        rows = self._store.query_all(
            "SELECT * FROM sites WHERE customer_id = ? ORDER BY code", (customer_id,)
        )
        return [Site.from_row(row) for row in rows]

    def count_for_customer(self, customer_id: str) -> int:
        """How many sites an account has, without loading them."""
        return self._store.count("SELECT count(*) FROM sites WHERE customer_id = ?", (customer_id,))
