"""What a dispatcher needs on one morning: room in the day, and what waits.

Two lists answer that. The first is every active technician with the minutes
already promised to them and the minutes still free. The second is the open
jobs nobody has taken, worst promise first, so the next call is obvious.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from fieldmark.clock import parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.rota import Rota
from fieldmark.domain.technicians import TechnicianRepository
from fieldmark.domain.workorders import PRIORITIES, WorkOrder

# Which promise a job carries, read as a rank so the worst one sorts first.
URGENCY = {priority: rank for rank, priority in enumerate(PRIORITIES)}


@dataclass(frozen=True)
class TechnicianLoad:
    """One technician's day: what is promised and what is left."""

    technician_id: str
    code: str
    name: str
    capacity_minutes: int
    booked_minutes: int
    free_minutes: int
    visits: int


@dataclass(frozen=True)
class WaitingJob:
    """An open job that no technician has been given yet."""

    work_order_id: str
    code: str
    priority: str
    age_hours: int
    response_due_at: str | None
    overdue: bool


@dataclass(frozen=True)
class DispatchBoard:
    """The board for one day."""

    day: str
    loads: list[TechnicianLoad] = field(default_factory=list)
    waiting: list[WaitingJob] = field(default_factory=list)

    @property
    def free_minutes(self) -> int:
        """Room left across the whole team that day."""
        return sum(load.free_minutes for load in self.loads)

    @property
    def overdue(self) -> int:
        """Waiting jobs whose response promise has already passed."""
        return sum(1 for job in self.waiting if job.overdue)


def dispatch_board(
    store: Store, day: date, *, skill: str | None = None, level: int | None = None
) -> DispatchBoard:
    """Build the board: team room first, then the jobs still waiting.

    Naming a skill narrows the team to the people who can do that work, which is
    the question a dispatcher actually asks before handing out a job.
    """
    technicians = TechnicianRepository(store)
    rota = Rota(store)
    loads: list[TechnicianLoad] = []
    allowed = None if skill is None else rota.holders(skill, level=level)
    for technician in technicians.list_active():
        if allowed is not None and technician.id not in allowed:
            continue
        booked = rota.booked_minutes(technician.id, day)
        loads.append(
            TechnicianLoad(
                technician_id=technician.id,
                code=technician.code,
                name=technician.name,
                capacity_minutes=technician.daily_capacity_minutes,
                booked_minutes=booked,
                free_minutes=max(0, technician.daily_capacity_minutes - booked),
                visits=len(rota.day(technician.id, day)),
            )
        )
    loads.sort(key=lambda load: (-load.free_minutes, load.code))
    return DispatchBoard(day=day.isoformat(), loads=loads, waiting=_waiting(store, rota))


def _waiting(store: Store, rota: Rota) -> list[WaitingJob]:
    """Open jobs with nobody on them, worst promise first, oldest first within it."""
    moment = store.clock.now()
    jobs: list[WaitingJob] = []
    for order in rota.unassigned():
        jobs.append(
            WaitingJob(
                work_order_id=order.id,
                code=order.code,
                priority=order.priority,
                age_hours=max(0, int((moment - order.reported).total_seconds() // 3600)),
                response_due_at=order.response_due_at,
                overdue=_is_overdue(order, moment),
            )
        )
    jobs.sort(key=lambda job: (-URGENCY.get(job.priority, -1), -job.age_hours, job.code))
    return jobs


def _is_overdue(order: WorkOrder, moment: datetime) -> bool:
    """Whether the response promise on this job has already run out."""
    if order.response_due_at is None:
        return False
    return parse_instant(order.response_due_at) < moment


@dataclass(frozen=True)
class PriorityWaiting:
    """One promise level, and the jobs still waiting under it."""

    priority: str
    jobs: int
    overdue: int
    oldest_hours: int
    next_due_at: str | None


def waiting_by_priority(board: DispatchBoard) -> list[PriorityWaiting]:
    """The jobs nobody has taken, gathered under the promise they carry.

    The waiting list is ordered worst first, which is what a dispatcher works
    down. A count per level answers the question above it: whether the morning
    has one late callout or twelve, and which level is piling up. The levels keep
    the order the book ranks them in, worst first, so the top row is always the
    one with a penalty on it. Nothing is filtered: the counts add up to the list.
    """
    gathered: dict[str, list[WaitingJob]] = {}
    for job in board.waiting:
        gathered.setdefault(job.priority, []).append(job)
    rows = [
        PriorityWaiting(
            priority=priority,
            jobs=len(jobs),
            overdue=sum(1 for job in jobs if job.overdue),
            oldest_hours=max(job.age_hours for job in jobs),
            next_due_at=min(
                (job.response_due_at for job in jobs if job.response_due_at is not None),
                default=None,
            ),
        )
        for priority, jobs in gathered.items()
    ]
    rows.sort(key=lambda row: (-URGENCY.get(row.priority, -1), row.priority))
    return rows


@dataclass(frozen=True)
class SkillCapacity:
    """One skill, the people who hold it and the room they have left."""

    skill: str
    people: int
    capacity_minutes: int
    booked_minutes: int
    free_minutes: int


def capacity_by_skill(store: Store, board: DispatchBoard) -> list[SkillCapacity]:
    """The day's room, gathered under the skill it takes to use it.

    The board says who is free. A dispatcher's next question is whether anyone
    free can do the job in hand, and a team with forty free hours and nobody who
    holds the ticket is a team with none. A technician who holds two skills is
    counted under both, because their afternoon can be sold either way. The room
    counted is the board's own, so the skills add up to more than the day only by
    the people who can do more than one thing.
    """
    people = TechnicianRepository(store)
    loads = {load.technician_id: load for load in board.loads}
    gathered: dict[str, list[str]] = {}
    for technician_id in loads:
        for held in people.skills(technician_id):
            gathered.setdefault(held.skill, []).append(technician_id)
    skills = [
        SkillCapacity(
            skill=skill,
            people=len(ids),
            capacity_minutes=sum(loads[technician_id].capacity_minutes for technician_id in ids),
            booked_minutes=sum(loads[technician_id].booked_minutes for technician_id in ids),
            free_minutes=sum(loads[technician_id].free_minutes for technician_id in ids),
        )
        for skill, ids in gathered.items()
    ]
    skills.sort(key=lambda row: (-row.free_minutes, row.skill))
    return skills
