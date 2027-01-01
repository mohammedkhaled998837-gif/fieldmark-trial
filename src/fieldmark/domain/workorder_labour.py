"""Hours booked against a work order.

Two rules live here and nowhere else: a technician cannot be in two places at
once, and a job that is closed takes no more hours. Both are checked inside the
same transaction as the insert, so a second command cannot slip between the
check and the write.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fieldmark.clock import format_instant, local_day, to_utc
from fieldmark.db.store import Store
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.validation import check_integer, optional_text
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.ids import WORK_ORDER

ENTITY = "work_order"
CLOSED_STATUSES = ("completed", "invoiced", "cancelled")


@dataclass(frozen=True)
class LabourEntry:
    """Time a technician spent on the job, and what it is worth."""

    id: str
    work_order_id: str
    technician_id: str
    started_at: str
    ended_at: str
    minutes: int
    rate_cents: int
    billable: bool
    note: str | None


class WorkOrderLabour:
    """Records and prices the hours spent on a job."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._orders = WorkOrderRepository(store)
        self._technicians = TechnicianRepository(store)
        self._sites = SiteRepository(store)

    def check_work_day(self, start: datetime, site_id: str) -> None:
        """Hours on a job are what was spent, and a day to come has not been spent.

        Planning lives on the rota, which carries a promise of time and is read
        as one. An entry written for a future day would be counted as work done:
        it would fill the utilisation page, cost the job in the margin, and be
        paid as hours somebody has not stood up for yet. The whole day is
        allowed, so an entry written the morning of the work still lands.

        Both days are the day where the work is: the clock reads UTC, and an
        hour booked at half past midnight in Athens is written down as the day
        before, so the comparison used to refuse the evening's own hours.
        """
        zone = self._sites.get(site_id).timezone
        today = local_day(self._store.clock.now(), zone)
        if local_day(start, zone) > today:
            raise ValidationError(
                "hours cannot be booked for a day that has not happened",
                field="started_at",
                latest=today.isoformat(),
            )

    def add(
        self,
        work_order_id: str,
        *,
        technician_id: str,
        started_at: datetime,
        ended_at: datetime,
        rate_cents: int,
        billable: bool = True,
        note: str | None = None,
    ) -> LabourEntry:
        """Record hours on the job, refusing a technician booked twice over."""
        work_order = self._orders.get(work_order_id)
        if work_order.status in CLOSED_STATUSES:
            raise ConflictError(
                "hours cannot be added to a job that is closed. Use workorder entries "
                f"{work_order.code} "
                f"then workorder correct-hours {work_order.code} ENTRY --to ISO --reason TEXT",
                id=work_order_id,
                status=work_order.status,
            )
        self._technicians.require_active(technician_id)
        start = to_utc(started_at)
        end = to_utc(ended_at)
        self.check_work_day(start, work_order.site_id)
        self.check_work_day(end, work_order.site_id)
        minutes = int((end - start).total_seconds() // 60)
        if minutes <= 0:
            raise ValidationError("the end must come after the start", field="ended_at")
        # A billable hour at nothing is a typo, not a price: the job then
        # bills no labour and costs none, so the margin page reads a job that
        # was worked for free as a job that took no time at all. Work given
        # away on purpose is booked unbillable, which says so on the record.
        floor = 1 if billable else 0
        rate = check_integer(rate_cents, field="rate_cents", minimum=floor)
        clean_note = optional_text(note, field="note", maximum=500)
        with self._store.mutate(
            "work_order.labour_added",
            ENTITY,
            work_order_id,
            {"technician_id": technician_id, "minutes": minutes, "billable": billable},
        ):
            overlap = self._store.query_one(
                "SELECT work_order_id FROM work_order_labour"
                " WHERE technician_id = ? AND started_at < ? AND ended_at > ?",
                (technician_id, format_instant(end), format_instant(start)),
            )
            if overlap is not None:
                raise ConflictError(
                    "that technician is already booked during those hours",
                    technician_id=technician_id,
                    work_order_id=overlap.text("work_order_id"),
                )
            entry_id = self._store.ids.new(WORK_ORDER)
            self._store.execute(
                "INSERT INTO work_order_labour (id, work_order_id, technician_id, started_at,"
                " ended_at, minutes, rate_cents, billable, note, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entry_id,
                    work_order_id,
                    technician_id,
                    format_instant(start),
                    format_instant(end),
                    minutes,
                    rate,
                    int(billable),
                    clean_note,
                    format_instant(self._store.clock.now()),
                ),
            )
        return LabourEntry(
            id=entry_id,
            work_order_id=work_order_id,
            technician_id=technician_id,
            started_at=format_instant(start),
            ended_at=format_instant(end),
            minutes=minutes,
            rate_cents=rate,
            billable=billable,
            note=clean_note,
        )

    def entries(self, work_order_id: str) -> list[LabourEntry]:
        """Every recorded hour on the job, oldest first."""
        self._orders.get(work_order_id)
        rows = self._store.query_all(
            "SELECT id, work_order_id, technician_id, started_at, ended_at, minutes,"
            " rate_cents, billable, note FROM work_order_labour"
            " WHERE work_order_id = ? ORDER BY started_at",
            (work_order_id,),
        )
        return [
            LabourEntry(
                id=row.text("id"),
                work_order_id=row.text("work_order_id"),
                technician_id=row.text("technician_id"),
                started_at=row.text("started_at"),
                ended_at=row.text("ended_at"),
                minutes=row.integer("minutes"),
                rate_cents=row.integer("rate_cents"),
                billable=row.flag("billable"),
                note=row.optional_text("note"),
            )
            for row in rows
        ]

    def value_cents(self, work_order_id: str) -> int:
        """What the billable hours on this job come to, in cents.

        The minutes are added up first and the total is rounded once: rounding
        each stint and adding the results loses the cents a run of short stints
        holds. Three stints of twenty minutes at 1.00 an hour are one hour and
        worth 1.00; rounded one at a time they are 33 + 33 + 33, which is 0.99.
        """
        minutes = 0
        rate_minutes = 0
        for entry in self.entries(work_order_id):
            if entry.billable:
                minutes += entry.minutes
                rate_minutes += entry.minutes * entry.rate_cents
        if minutes == 0:
            return 0
        return (rate_minutes + 30) // 60
