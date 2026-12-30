"""Certificates that run out, and the people who would be sent home with them.

A certificate is a permission to work, so the date on it is a deadline rather
than a note. This reads every certificate a technician holds and reports the
ones expiring inside the window, plus the ones already expired, because a lapsed
certificate found late is a job that cannot legally be given out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from fieldmark.clock import local_day
from fieldmark.db.store import Store


@dataclass(frozen=True)
class ExpiringCertificate:
    """One certificate and how long it has left."""

    technician_id: str
    technician_code: str
    technician_name: str
    name: str
    issuer: str | None
    expires_on: str
    days_left: int

    @property
    def expired(self) -> bool:
        """Whether the certificate has already run out."""
        return self.days_left < 0


@dataclass(frozen=True)
class MonthCertificates:
    """One month a certificate runs out in, and how many people it takes off the rota."""

    month: str
    certificates: int
    people: int
    expired: int


def certificates_by_month(listing: CertificateList) -> list[MonthCertificates]:
    """Gather the expiring certificates under the month they run out, soonest first.

    Read one by one the list is a reminder. By month it is the rota's problem:
    the month where four certificates end is the month the work cannot be given
    out, and that is a booking decision made weeks earlier.
    """
    gathered: dict[str, dict[str, int]] = {}
    holders: dict[str, set[str]] = {}
    for row in listing.rows:
        month = row.expires_on[:7]
        seen = gathered.setdefault(month, {"certificates": 0, "expired": 0})
        seen["certificates"] += 1
        seen["expired"] += 1 if row.expired else 0
        holders.setdefault(month, set()).add(row.technician_id)
    months = [
        MonthCertificates(
            month=month,
            certificates=counts["certificates"],
            people=len(holders[month]),
            expired=counts["expired"],
        )
        for month, counts in gathered.items()
    ]
    return sorted(months, key=lambda item: item.month)


@dataclass(frozen=True)
class TechnicianCertificates:
    """One technician's certificates inside the window, soonest expiry first."""

    technician_code: str
    technician_name: str
    certificates: int
    expired: int
    soonest_on: str
    soonest_days: int


def certificates_by_technician(report: CertificateList) -> list[TechnicianCertificates]:
    """Gather the expiring certificates under the person who holds them.

    A list of certificates answers what runs out; the same rows by technician
    answer whether one person is carrying the whole compliance risk, which is
    what a rota has to be built around.
    """
    gathered: dict[str, TechnicianCertificates] = {}
    for row in report.rows:
        seen = gathered.get(row.technician_code)
        expired = (0 if seen is None else seen.expired) + (1 if row.expired else 0)
        soonest_on = row.expires_on if seen is None else min(seen.soonest_on, row.expires_on)
        soonest_days = row.days_left if seen is None else min(seen.soonest_days, row.days_left)
        gathered[row.technician_code] = TechnicianCertificates(
            technician_code=row.technician_code,
            technician_name=row.technician_name,
            certificates=1 if seen is None else seen.certificates + 1,
            expired=expired,
            soonest_on=soonest_on,
            soonest_days=soonest_days,
        )
    return sorted(gathered.values(), key=lambda item: (item.soonest_days, item.technician_code))


@dataclass(frozen=True)
class CertificateList:
    """Every certificate inside the window, soonest first."""

    as_of: str
    window_days: int
    rows: list[ExpiringCertificate] = field(default_factory=list)

    @property
    def expired(self) -> int:
        """Certificates already past their expiry date."""
        return sum(1 for row in self.rows if row.expired)


def expiring_certificates(
    store: Store, *, days: int = 60, as_of: date | None = None
) -> CertificateList:
    """Certificates expiring within ``days``, including any already expired."""
    if days < 0:
        raise ValueError("the window cannot run backwards")
    today = as_of or local_day(store.clock.now(), store.zone)
    horizon = today + timedelta(days=days)
    rows = store.query_all(
        "SELECT t.id AS technician_id, t.code AS code, t.name AS name,"
        " c.name AS certificate, c.issuer AS issuer, c.expires_on AS expires_on"
        " FROM technician_certifications c JOIN technicians t ON t.id = c.technician_id"
        " WHERE c.expires_on <= ?"
        " ORDER BY c.expires_on, t.code",
        (horizon.isoformat(),),
    )
    certificates = [
        ExpiringCertificate(
            technician_id=row.text("technician_id"),
            technician_code=row.text("code"),
            technician_name=row.text("name"),
            name=row.text("certificate"),
            issuer=row.optional_text("issuer"),
            expires_on=row.text("expires_on"),
            days_left=(date.fromisoformat(row.text("expires_on")) - today).days,
        )
        for row in rows
    ]
    return CertificateList(as_of=today.isoformat(), window_days=days, rows=certificates)


#: Where a band of cover left ends, in days before the certificate runs out.
CERTIFICATE_BANDS: tuple[tuple[int, str], ...] = (
    (-1, "already out"),
    (30, "this month"),
    (90, "this quarter"),
    (100_000, "later"),
)


def certificate_band(days_left: int) -> str:
    """The band a certificate's remaining cover falls in."""
    for edge, label in CERTIFICATE_BANDS:
        if days_left <= edge:
            return label
    return CERTIFICATE_BANDS[-1][1]


@dataclass(frozen=True)
class BandCertificates:
    """One stretch of cover left, and the people it would take off the rota."""

    band: str
    certificates: int
    people: int
    soonest_days: int


def certificates_by_band(listing: CertificateList) -> list[BandCertificates]:
    """Gather the certificates by how much cover is left, tightest first.

    The month view says when the renewals are due; the bands say how much of the
    rota is at risk right now. A lapsed certificate is not a diary entry, it is a
    job that cannot legally be given out, and the people count in that band is
    the first thing a supervisor needs on a Monday. Every certificate in the list
    lands in exactly one band.
    """
    order = {label: rank for rank, (_, label) in enumerate(CERTIFICATE_BANDS)}
    gathered: dict[str, list[ExpiringCertificate]] = {}
    for row in listing.rows:
        gathered.setdefault(certificate_band(row.days_left), []).append(row)
    bands = [
        BandCertificates(
            band=band,
            certificates=len(rows),
            people=len({row.technician_id for row in rows}),
            soonest_days=min(row.days_left for row in rows),
        )
        for band, rows in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class NameCertificates:
    """One kind of certificate, and how many people hold one that is ending."""

    name: str
    certificates: int
    people: int
    soonest_days: int


def certificates_by_name(listing: CertificateList) -> list[NameCertificates]:
    """Gather the certificates by the permission they grant, tightest first.

    A person at a time is what a supervisor checks; a certificate at a time is
    what a training booking looks like. When every F-gas ticket in the team runs
    out in the same month, the answer is one course for six people, and the list
    ordered by technician hides that completely. Every certificate lands in
    exactly one kind.
    """
    gathered: dict[str, list[ExpiringCertificate]] = {}
    for row in listing.rows:
        gathered.setdefault(row.name, []).append(row)
    kinds = [
        NameCertificates(
            name=name,
            certificates=len(rows),
            people=len({row.technician_id for row in rows}),
            soonest_days=min(row.days_left for row in rows),
        )
        for name, rows in gathered.items()
    ]
    kinds.sort(key=lambda row: (row.soonest_days, -row.people, row.name))
    return kinds
