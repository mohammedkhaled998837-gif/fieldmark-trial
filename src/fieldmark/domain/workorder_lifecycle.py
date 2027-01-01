"""How a job moves, and whether the promises on it were kept.

The state table below is the whole rule: a job can only be in a state the table
allows it to reach. The promise side answers a different question, which is what
the customer will ask at month end: was the response inside the promised time,
and was the resolution.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fieldmark.clock import format_instant, parse_instant, to_utc
from fieldmark.db.store import Store
from fieldmark.domain.sites import SiteRepository
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.validation import optional_text, require_text
from fieldmark.domain.workorder_clock import business_minutes_between
from fieldmark.domain.workorders import WorkOrder, WorkOrderRepository
from fieldmark.errors import ConflictError, ValidationError
from fieldmark.telemetry import METRICS

ENTITY = "work_order"
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    # A job reported and attended straight away never passes through scheduled;
    # that is how most emergency call-outs actually run.
    "draft": ("scheduled", "in_progress", "cancelled"),
    "scheduled": ("in_progress", "on_hold", "cancelled"),
    "in_progress": ("on_hold", "completed", "cancelled"),
    "on_hold": ("in_progress", "cancelled"),
    "completed": ("invoiced",),
    "invoiced": (),
    "cancelled": (),
}
CLOSED = ("completed", "invoiced", "cancelled")
WRITABLE_COLUMNS = frozenset(
    {"status", "updated_at", "scheduled_for", "responded_at", "completed_at", "resolution_note"}
)


@dataclass(frozen=True)
class PromiseOutcome:
    """Whether one promise was kept, and by how many minutes it was missed."""

    state: str
    late_minutes: int
    due_at: str | None


@dataclass(frozen=True)
class SlaState:
    """The two promises on one job, as they stand now."""

    response: PromiseOutcome
    resolution: PromiseOutcome


class WorkOrderLifecycle:
    """Moves a job between states and reports on its promises."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._orders = WorkOrderRepository(store)
        self._sites = SiteRepository(store)
        self._technicians = TechnicianRepository(store)

    def schedule(
        self, work_order_id: str, *, technician_id: str, scheduled_for: datetime
    ) -> WorkOrder:
        """Book a named technician for a stated time."""
        when = to_utc(scheduled_for)
        with self._store.transaction():
            # The technician still working here, the visit not being before the
            # call and the job's own move are one transaction: read first, a
            # technician taken off the rota in between was still booked, and a
            # job that moved under the booking was scheduled twice.
            self._technicians.require_active(technician_id)
            self._refuse_a_visit_before_the_call(work_order_id, when)
            self._transition(
                work_order_id, "scheduled", extra={"scheduled_for": format_instant(when)}
            )
            with self._store.mutate(
                "work_order.assigned",
                ENTITY,
                work_order_id,
                {"technician_id": technician_id, "scheduled_for": format_instant(when)},
            ):
                self._store.execute(
                    "UPDATE work_orders SET assigned_technician_id = ? WHERE id = ?",
                    (technician_id, work_order_id),
                )
        return self._orders.get(work_order_id)

    def _refuse_a_visit_before_the_call(self, work_order_id: str, when: datetime) -> None:
        """A visit cannot be promised for a time before the job was reported.

        The response clock is measured from the report, so a visit booked ahead
        of it reads as work that began before anyone called: the promise page
        counts a negative lateness, and the day's board shows a technician in a
        place nobody had asked them to go yet.
        """
        order = self._orders.get(work_order_id)
        if when < order.reported:
            raise ValidationError(
                "a visit cannot be booked before the job was reported",
                field="scheduled_for",
                reported_at=order.reported_at,
            )

    def start(self, work_order_id: str) -> WorkOrder:
        """Mark the first attendance, which stops the response clock."""
        order = self._orders.get(work_order_id)
        extra: dict[str, str] = {}
        if order.responded_at is None:
            extra["responded_at"] = format_instant(self._store.clock.now())
        return self._transition(work_order_id, "in_progress", extra=extra)

    def hold(self, work_order_id: str, reason: str) -> WorkOrder:
        """Pause the job, for a part on order or a site that is not ready."""
        clean = require_text(reason, field="reason", maximum=500)
        return self._transition(work_order_id, "on_hold", extra={"resolution_note": clean})

    def resume(self, work_order_id: str) -> WorkOrder:
        """Carry on with a job that was paused."""
        return self._transition(work_order_id, "in_progress")

    def complete(self, work_order_id: str, resolution_note: str) -> WorkOrder:
        """Close the work, with a note saying what was done."""
        clean = optional_text(resolution_note, field="resolution_note", maximum=4000)
        if clean is None:
            raise ValidationError(
                "a completed job needs a resolution note",
                field="resolution_note",
            )
        with self._store.transaction():
            completed = self._transition(
                work_order_id,
                "completed",
                extra={
                    "completed_at": format_instant(self._store.clock.now()),
                    "resolution_note": clean,
                },
            )
            if self._store.count(
                """SELECT count(*) FROM quotes q JOIN invoices i
                ON i.quote_id=q.id WHERE q.work_order_id=? AND i.status!='void'""",
                (work_order_id,),
            ):
                return self.mark_invoiced(work_order_id)
            return completed

    def cancel(self, work_order_id: str, reason: str) -> WorkOrder:
        """Drop the job, on the record, and give its visit back.

        A cancelled job is work nobody will attend, so the slot it holds is not
        taken. Left behind, the booking fills the technician's day, the board
        reads them as busy and the day refuses the job that replaces this one,
        while the visit itself is to a job the customer has called off.
        """
        clean = require_text(reason, field="reason", maximum=500)
        with self._store.transaction():
            cancelled = self._transition(
                work_order_id, "cancelled", extra={"resolution_note": clean}
            )
            self._give_back_the_visit(work_order_id)
        return cancelled

    def _give_back_the_visit(self, work_order_id: str) -> None:
        """Delete the rota booking a cancelled job no longer needs."""
        booked = self._store.query_one(
            "SELECT id, technician_id FROM rota_assignments WHERE work_order_id = ?",
            (work_order_id,),
        )
        if booked is None:
            return
        with self._store.mutate(
            "work_order.visit_released",
            ENTITY,
            work_order_id,
            {"assignment_id": booked.text("id"), "technician_id": booked.text("technician_id")},
        ):
            self._store.execute(
                "DELETE FROM rota_assignments WHERE work_order_id = ?", (work_order_id,)
            )

    def mark_invoiced(self, work_order_id: str) -> WorkOrder:
        """Record that the job has been billed."""
        return self._transition(work_order_id, "invoiced")

    def reopen(self, work_order_id: str, *, reason: str) -> WorkOrder:
        """Send a completed job back to the floor because the fix did not hold.

        Only a completed job can be reopened: once a job is invoiced the money
        has been billed on it, and correcting that is a credit note rather than
        a second visit. Reopening clears the completion so the job has to be
        finished again, and the reason is kept in the audit trail.
        """
        self._orders.get(work_order_id)
        cleaned = reason.strip()
        if not cleaned:
            raise ValidationError("a reopen needs a reason", field="reason", value=reason)
        with self._store.mutate(
            "work_order.reopened",
            ENTITY,
            work_order_id,
            {"to": "in_progress", "reason": cleaned},
        ):
            # Read inside the write: two reopens from one reading each passed and
            # the second cleared the note the first was reopened for.
            order = self._orders.get(work_order_id)
            if order.status != "completed":
                raise ConflictError(
                    "only a completed job can be reopened. "
                    f"Use workorder entries {order.code} to correct billed hours or parts",
                    id=work_order_id,
                    status=order.status,
                )
            self._store.execute(
                "UPDATE work_orders SET status = 'in_progress', updated_at = ?,"
                " completed_at = NULL, resolution_note = NULL WHERE id = ?",
                (format_instant(self._store.clock.now()), work_order_id),
            )
        return self._orders.get(work_order_id)

    def _transition(
        self, work_order_id: str, target: str, *, extra: dict[str, str] | None = None
    ) -> WorkOrder:
        self._orders.get(work_order_id)
        now = format_instant(self._store.clock.now())
        values: dict[str, str | None] = {
            "scheduled_for": None,
            "responded_at": None,
            "completed_at": None,
            "resolution_note": None,
        }
        values.update(extra or {})
        with self._store.mutate(
            f"work_order.{target}",
            ENTITY,
            work_order_id,
            {"to": target},
        ):
            # The state the move starts from is read inside the write, beside
            # the row it changes. Read outside, two moves from one reading each
            # passed the table and a job could be cancelled and completed at
            # once, leaving a note on a job nobody attended.
            order = self._orders.get(work_order_id)
            if target not in ALLOWED_TRANSITIONS[order.status]:
                raise ConflictError(
                    f"a work order cannot move from {order.status} to {target}",
                    id=work_order_id,
                    status=order.status,
                    target=target,
                )
            self._store.execute(
                "UPDATE work_orders SET status = ?, updated_at = ?,"
                " scheduled_for = coalesce(?, scheduled_for),"
                " responded_at = coalesce(?, responded_at),"
                " completed_at = coalesce(?, completed_at),"
                " resolution_note = coalesce(?, resolution_note)"
                " WHERE id = ?",
                (
                    target,
                    now,
                    values["scheduled_for"],
                    values["responded_at"],
                    values["completed_at"],
                    values["resolution_note"],
                    work_order_id,
                ),
            )
        return self._orders.get(work_order_id)

    def sla_state(self, work_order_id: str) -> SlaState:
        """Whether the response and the resolution promises are being kept."""
        order = self._orders.get(work_order_id)
        site = self._sites.get(order.site_id)
        now = self._store.clock.now()
        response = self._outcome(
            order.response_due_at,
            order.responded_at,
            now,
            site.service_window_start,
            site.service_window_end,
            site.timezone,
        )
        resolution = self._outcome(
            order.resolution_due_at,
            order.completed_at,
            now,
            site.service_window_start,
            site.service_window_end,
            site.timezone,
        )
        METRICS.record_write("work_order_sla_checked")
        return SlaState(response=response, resolution=resolution)

    @staticmethod
    def _outcome(
        due_at: str | None,
        reached_at: str | None,
        now: datetime,
        opens: str,
        closes: str,
        timezone: str,
    ) -> PromiseOutcome:
        """One promise: met, missed, still open, or never made."""
        if due_at is None:
            return PromiseOutcome(state="none", late_minutes=0, due_at=None)
        due = parse_instant(due_at)
        if reached_at is None:
            if now <= due:
                return PromiseOutcome(state="pending", late_minutes=0, due_at=due_at)
            late = business_minutes_between(due, now, opens=opens, closes=closes, timezone=timezone)
            return PromiseOutcome(state="missed", late_minutes=late, due_at=due_at)
        reached = parse_instant(reached_at)
        if reached <= due:
            return PromiseOutcome(state="met", late_minutes=0, due_at=due_at)
        late = business_minutes_between(due, reached, opens=opens, closes=closes, timezone=timezone)
        return PromiseOutcome(state="missed", late_minutes=late, due_at=due_at)
