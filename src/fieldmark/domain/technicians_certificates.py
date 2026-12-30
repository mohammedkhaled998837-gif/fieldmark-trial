"""The certificates a technician holds, and the day each one runs out.

A certificate is not a skill: a skill says someone has done the work, a
certificate says an outside body says they may. The two rules that keep the
record honest live here: a certificate cannot expire before it is issued, and a
renewal cannot run out sooner than the one already on file.
"""

# The declarations below say what this mixin calls on the repository it joins;
# they are not bodies, so pylint reads them as returning nothing.
# pylint: disable=unused-argument,assignment-from-no-return

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from fieldmark.clock import format_instant
from fieldmark.db.store import Store
from fieldmark.domain.validation import check_iso_date, optional_text, require_text
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.ids import TECHNICIAN

ENTITY = "technician"

if TYPE_CHECKING:
    from fieldmark.domain.technicians import Technician


@dataclass(frozen=True)
class Certification:
    """What an outside body allows a technician to work on, until a date."""

    id: str
    name: str
    issuer: str | None
    issued_on: str
    expires_on: str

    def is_valid_on(self, moment: date) -> bool:
        return date.fromisoformat(self.issued_on) <= moment < date.fromisoformat(self.expires_on)


class TechnicianCertificates:
    """Records the certificates a technician holds, and reads them back."""

    _store: Store

    if TYPE_CHECKING:

        def get(self, technician_id: str) -> Technician: ...  # pylint: disable=unused-argument

    def add_certification(
        self,
        technician_id: str,
        *,
        name: str,
        issued_on: str,
        expires_on: str,
        issuer: str | None = None,
    ) -> Certification:
        """Record a certificate, refusing one that expires before it is issued."""
        self.get(technician_id)
        clean_name = require_text(name, field="name", maximum=80)
        clean_issuer = optional_text(issuer, field="issuer", maximum=80)
        issued = check_iso_date(issued_on, field="issued_on")
        expires = check_iso_date(expires_on, field="expires_on")
        if issued is None or expires is None:
            raise ValidationError(
                "a certificate needs an issue and an expiry date", field="issued_on"
            )
        if expires <= issued:
            raise ValidationError(
                "a certificate must expire after it is issued", field="expires_on"
            )
        current = self._store.query_one(
            "SELECT coalesce(max(expires_on), '') AS latest FROM technician_certifications"
            " WHERE technician_id = ? AND lower(trim(name)) = ?",
            (technician_id, clean_name.lower()),
        )
        latest = current.text("latest") if current is not None else ""
        # A renewal that expires before the certificate already on file is not
        # a renewal: the technician would read as lapsed on the day the longer
        # certificate still covers them, and the expiry page would send somebody
        # to book a course they do not need yet.
        if latest and expires < latest:
            raise ValidationError(
                "that certificate already runs longer than this one",
                field="expires_on",
                latest=latest,
            )
        certificate_id = self._store.ids.new(TECHNICIAN)
        now = format_instant(self._store.clock.now())
        with self._store.mutate(
            "technician.certified",
            ENTITY,
            technician_id,
            {"name": clean_name, "issued_on": issued, "expires_on": expires},
        ):
            duplicate = self._store.query_one(
                "SELECT id FROM technician_certifications"
                " WHERE technician_id = ? AND name = ? AND issued_on = ?",
                (technician_id, clean_name, issued),
            )
            if duplicate is not None:
                raise ConflictError(
                    "that certificate is already recorded", field="name", value=clean_name
                )
            self._store.execute(
                "INSERT INTO technician_certifications (id, technician_id, name, issuer,"
                " issued_on, expires_on, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (certificate_id, technician_id, clean_name, clean_issuer, issued, expires, now),
            )
        return Certification(
            id=certificate_id,
            name=clean_name,
            issuer=clean_issuer,
            issued_on=issued,
            expires_on=expires,
        )

    def certifications(self, technician_id: str) -> list[Certification]:
        self.get(technician_id)
        rows = self._store.query_all(
            "SELECT id, name, issuer, issued_on, expires_on FROM technician_certifications"
            " WHERE technician_id = ? ORDER BY expires_on",
            (technician_id,),
        )
        return [
            Certification(
                id=row.text("id"),
                name=row.text("name"),
                issuer=row.optional_text("issuer"),
                issued_on=row.text("issued_on"),
                expires_on=row.text("expires_on"),
            )
            for row in rows
        ]

    def holds_valid(self, technician_id: str, name: str, *, on: str) -> bool:
        """Whether a named certificate is valid on a given day."""
        self.get(technician_id)
        clean_name = require_text(name, field="name", maximum=80)
        moment = check_iso_date(on, field="on")
        if moment is None:
            raise ValidationError("a date is required", field="on")
        day = date.fromisoformat(moment)
        return any(
            certificate.name == clean_name and certificate.is_valid_on(day)
            for certificate in self.certifications(technician_id)
        )
