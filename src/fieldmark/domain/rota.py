"""Putting visits in a technician's day without promising more than they have.

A rota is a promise of time. Two rules keep it honest: a technician is never
in two places at once, and the minutes given to them on a day never exceed the
capacity they work. Both are checked before anything is written, so a caller
either gets a slot or a reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fieldmark.clock import day_bounds, format_instant, parse_instant, to_utc
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.contracts import ContractRepository
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.technicians import Technician, TechnicianRepository
from fieldmark.domain.validation import check_integer, require_text
from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, NotFoundError, ValidationError

ENTITY = "rota"
CLOSED_STATUSES = {"completed", "cancelled", "invoiced"}


@dataclass(frozen=True)
class Assignment:
    """One visit in one technician's day."""

    id: str
    technician_id: str
    work_order_id: str
    starts_at: str
    ends_at: str
    minutes: int
    created_at: str

    @classmethod
    def from_row(cls, row: Row) -> Assignment:
        return cls(
            id=row.text("id"),
            technician_id=row.text("technician_id"),
            work_order_id=row.text("work_order_id"),
            starts_at=row.text("starts_at"),
            ends_at=row.text("ends_at"),
            minutes=row.integer("minutes"),
            created_at=row.text("created_at"),
        )


class Rota:
    """Books visits onto technicians and reads their days back."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._technicians = TechnicianRepository(store)
        self._orders = WorkOrderRepository(store)
        self._sites = SiteRepository(store)
        self._lifecycle = WorkOrderLifecycle(store)

    def assign(
        self,
        work_order_id: str,
        *,
        technician_id: str,
        starts_at: datetime,
        minutes: int,
    ) -> Assignment:
        """Give a visit to a technician, refusing a clash or an overloaded day.

        The clash check, the capacity check, the booking and the job's move to
        ``scheduled`` are one transaction. A job the lifecycle will not schedule
        leaves no booking behind, and two assignments cannot both pass the same
        free slot.
        """
        with self._store.transaction():
            return self._assign(
                work_order_id,
                technician_id=technician_id,
                starts_at=starts_at,
                minutes=minutes,
            )

    def _refuse_a_visit_under_a_cancelled_contract(self, order: WorkOrder) -> None:
        """A visit cannot be promised under a contract that has been cancelled.

        The contract is what the visit is attended against, and a cancelled one
        is cover the customer no longer holds: the visit would be priced at an
        agreement that has ended, and the promise it answers no longer exists.
        The job stays in the book and is attended on its own terms instead.
        """
        if order.contract_id is None:
            return
        contract = ContractRepository(self._store).get(order.contract_id)
        if contract.status == "cancelled":
            raise ConflictError(
                "the job's contract has been cancelled",
                id=order.contract_id,
                work_order_id=order.id,
            )

    def _refuse_a_visit_outside_the_window(
        self, site_id: str, start: datetime, end: datetime
    ) -> None:
        """A visit has to fall inside the hours the site is attended.

        The service clock only counts time inside the site's window on working
        days, so a visit booked for an evening when nobody is at the desk reads
        as attended while the promise against it runs on regardless. The hours
        are read in the site's own timezone, because the window is the
        customer's clock rather than the dispatcher's.
        """
        site = self._sites.get(site_id)
        zone = ZoneInfo(site.timezone)
        local_start = to_utc(start).astimezone(zone)
        local_end = to_utc(end).astimezone(zone)
        opens = time.fromisoformat(site.service_window_start)
        closes = time.fromisoformat(site.service_window_end)
        if (
            local_start.time() < opens
            or local_end.time() > closes
            or local_end.date() != local_start.date()
        ):
            raise ConflictError(
                "the site is not attended at that time",
                site_id=site_id,
                opens=site.service_window_start,
                closes=site.service_window_end,
                starts_at=local_start.isoformat(),
                ends_at=local_end.isoformat(),
            )

    def _assign(
        self,
        work_order_id: str,
        *,
        technician_id: str,
        starts_at: datetime,
        minutes: int,
    ) -> Assignment:
        """The assignment itself, always run inside the caller's transaction."""
        order = self._orders.get(work_order_id)
        if order.status in CLOSED_STATUSES:
            raise ConflictError(
                "a closed job cannot go on the rota", id=work_order_id, status=order.status
            )
        technician = self._technicians.require_active(technician_id)
        if minutes <= 0:
            raise ValidationError("a visit takes some minutes", field="minutes", value=minutes)
        start = starts_at if starts_at.tzinfo else starts_at.replace(tzinfo=None)
        end = start + timedelta(minutes=minutes)
        self._refuse_a_visit_outside_the_window(order.site_id, start, end)
        self._refuse_a_visit_under_a_cancelled_contract(order)
        day = start.date()
        if self._booking(work_order_id) is not None:
            raise ConflictError("this job is already on the rota", id=work_order_id)
        for existing in self.day(technician_id, day):
            if start < parse_instant(existing.ends_at) and parse_instant(existing.starts_at) < end:
                raise ConflictError(
                    "the technician is already booked then",
                    technician_id=technician_id,
                    work_order_id=existing.work_order_id,
                )
        booked = self.booked_minutes(technician_id, day)
        if booked + minutes > technician.daily_capacity_minutes:
            raise ConflictError(
                "the day has no room for this visit",
                technician_id=technician_id,
                booked=booked,
                capacity=technician.daily_capacity_minutes,
                requested=minutes,
            )
        assignment_id = self._store.ids.new("rot")
        with self._store.mutate(
            "rota.assigned",
            ENTITY,
            assignment_id,
            {"work_order_id": work_order_id, "technician_id": technician_id},
        ):
            self._store.execute(
                "INSERT INTO rota_assignments"
                " (id, technician_id, work_order_id, starts_at, ends_at, minutes, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    assignment_id,
                    technician_id,
                    work_order_id,
                    format_instant(start),
                    format_instant(end),
                    minutes,
                    format_instant(self._store.clock.now()),
                ),
            )
        self._lifecycle.schedule(work_order_id, technician_id=technician_id, scheduled_for=start)
        return self.get(assignment_id)

    def get(self, assignment_id: str) -> Assignment:
        row = self._store.query_one("SELECT * FROM rota_assignments WHERE id = ?", (assignment_id,))
        if row is None:
            raise NotFoundError(
                f"no rota assignment with id {assignment_id}", entity="rota", id=assignment_id
            )
        return Assignment.from_row(row)

    def _booking(self, work_order_id: str) -> Assignment | None:
        row = self._store.query_one(
            "SELECT * FROM rota_assignments WHERE work_order_id = ?", (work_order_id,)
        )
        return None if row is None else Assignment.from_row(row)

    def day(self, technician_id: str, day: date) -> list[Assignment]:
        """The visits booked for one technician on one day, soonest first."""
        opens, closes = day_bounds(day, self._store.zone)
        rows = self._store.query_all(
            "SELECT * FROM rota_assignments WHERE technician_id = ?"
            " AND starts_at >= ? AND starts_at < ? ORDER BY starts_at",
            (technician_id, opens, closes),
        )
        return [Assignment.from_row(row) for row in rows]

    def booked_minutes(self, technician_id: str, day: date) -> int:
        """Minutes already given to a technician on that day."""
        return sum(assignment.minutes for assignment in self.day(technician_id, day))

    def free_minutes(self, technician_id: str, day: date) -> int:
        """Minutes still unspoken for on that day."""
        technician: Technician = self._technicians.get(technician_id)
        return max(0, technician.daily_capacity_minutes - self.booked_minutes(technician_id, day))

    def available(
        self, day: date, *, minutes: int, skill: str | None = None, level: int | None = None
    ) -> list[tuple[Technician, int]]:
        """Active technicians with at least ``minutes`` still free that day.

        The list is ordered by how much room is left, so a dispatcher reads the
        best fit first rather than walking the whole rota. Naming a skill keeps
        only the people who hold it, at ``level`` or above when one is given.
        """
        if minutes <= 0:
            raise ValidationError("a visit takes some minutes", field="minutes", value=minutes)
        wanted = require_text(skill, field="skill", maximum=48).lower() if skill else None
        needed = check_integer(level, field="level", minimum=1, maximum=5) if level else 1
        free: list[tuple[Technician, int]] = []
        for technician in self._technicians.list_active():
            if wanted is not None and not self._holds(technician.id, wanted, needed):
                continue
            spare = self.free_minutes(technician.id, day)
            if spare >= minutes:
                free.append((technician, spare))
        return sorted(free, key=lambda pair: (-pair[1], pair[0].code))

    def holders(self, skill: str, *, level: int | None = None) -> set[str]:
        """The technicians who hold a skill, at ``level`` or above when given."""
        wanted = require_text(skill, field="skill", maximum=48).lower()
        needed = check_integer(level, field="level", minimum=1, maximum=5) if level else 1
        return {
            technician.id
            for technician in self._technicians.list_active()
            if any(
                held.skill == wanted and held.level >= needed
                for held in self._technicians.skills(technician.id)
            )
        }

    def _holds(self, technician_id: str, skill: str, level: int) -> bool:
        """Whether a technician holds a skill at the level asked for."""
        return any(
            held.skill == skill and held.level >= level
            for held in self._technicians.skills(technician_id)
        )

    def week(self, technician_id: str, *, starting: date) -> list[Assignment]:
        """Every visit in the seven days from ``starting``, where the work happens.

        The week runs between two local midnights, so a visit at half past
        midnight on the first day is in this week and not the one before.
        """
        opens, _ = day_bounds(starting, self._store.zone)
        closes, _ = day_bounds(starting + timedelta(days=7), self._store.zone)
        rows = self._store.query_all(
            "SELECT * FROM rota_assignments WHERE technician_id = ?"
            " AND starts_at >= ? AND starts_at < ? ORDER BY starts_at",
            (technician_id, opens, closes),
        )
        return [Assignment.from_row(row) for row in rows]

    def unassigned(self) -> list[WorkOrder]:
        """Jobs that are still nobody's, oldest first."""
        booked = {
            row.text("work_order_id")
            for row in self._store.query_all("SELECT work_order_id FROM rota_assignments")
        }
        return [
            order
            for order in self._orders.list_open()
            if order.id not in booked and order.status not in CLOSED_STATUSES
        ]
