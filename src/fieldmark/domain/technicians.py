"""Technicians, what they can do, and what they are allowed to do it on.

A certificate is not a skill: a skill says someone has done the work, a
certificate says an outside body says they may. Dispatch needs both, and needs
the certificate's expiry date to be part of the answer, because the question is
always "who can attend this tomorrow", not "who attended one once".
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from fieldmark.clock import format_instant, local_day, parse_instant
from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.technicians_certificates import (
    TechnicianCertificates,
)
from fieldmark.domain.terms import price_on
from fieldmark.domain.validation import (
    check_choice,
    check_integer,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.errors import ConflictError, NotFoundError, ValidationError
from fieldmark.ids import TECHNICIAN

ENTITY = "technician"
STATUSES = ("active", "inactive")
MINIMUM_LEVEL = 1
MAXIMUM_LEVEL = 5


@dataclass(frozen=True)
class Technician:
    """One person who attends sites."""

    id: str
    code: str
    name: str
    home_region: str | None
    daily_capacity_minutes: int
    cost_rate_cents: int
    status: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: Row) -> Technician:
        return cls(
            id=row.text("id"),
            code=row.text("code"),
            name=row.text("name"),
            home_region=row.optional_text("home_region"),
            daily_capacity_minutes=row.integer("daily_capacity_minutes"),
            cost_rate_cents=row.integer("cost_rate_cents"),
            status=row.text("status"),
            created_at=row.text("created_at"),
            updated_at=row.text("updated_at"),
        )


@dataclass(frozen=True)
class Skill:
    """What a technician has done, and how well."""

    skill: str
    level: int


class TechnicianRepository(TechnicianCertificates):
    """Reads and writes technicians and their skills; certificates live next door."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def create(
        self,
        *,
        code: str,
        name: str,
        home_region: str | None = None,
        daily_capacity_minutes: int = 480,
    ) -> Technician:
        """Register a technician, starting as active."""
        clean_code = normalise_code(code)
        clean_name = require_text(name, field="name", maximum=120)
        region = optional_text(home_region, field="home_region", maximum=80)
        capacity = check_integer(
            daily_capacity_minutes, field="daily_capacity_minutes", minimum=1, maximum=1440
        )
        now = format_instant(self._store.clock.now())
        with self._store.write(ENTITY):
            if self.find_by_code(clean_code) is not None:
                raise ConflictError(
                    f"technician code {clean_code} is already used", field="code", value=clean_code
                )
            technician_id = self._store.ids.new(TECHNICIAN)
            self._store.execute(
                "INSERT INTO technicians (id, code, name, home_region, daily_capacity_minutes,"
                " status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
                (technician_id, clean_code, clean_name, region, capacity, now, now),
            )
            self._store.audit(
                "technician.created",
                ENTITY,
                technician_id,
                {"code": clean_code, "daily_capacity_minutes": capacity},
            )
        return self.get(technician_id)

    def set_skill(self, technician_id: str, *, skill: str, level: int) -> Skill:
        """Record that a technician can do something, at a level from 1 to 5."""
        self.get(technician_id)
        clean_skill = require_text(skill, field="skill", maximum=48).lower()
        chosen = check_integer(level, field="level", minimum=MINIMUM_LEVEL, maximum=MAXIMUM_LEVEL)
        with self._store.mutate(
            "technician.skill_set",
            ENTITY,
            technician_id,
            {"skill": clean_skill, "level": chosen},
        ):
            self._store.execute(
                "INSERT INTO technician_skills (technician_id, skill, level) VALUES (?, ?, ?)"
                " ON CONFLICT (technician_id, skill) DO UPDATE SET level = excluded.level",
                (technician_id, clean_skill, chosen),
            )
        return Skill(skill=clean_skill, level=chosen)

    def remove_skill(self, technician_id: str, *, skill: str) -> Skill:
        """Take a skill off a technician, refusing one they do not hold."""
        self.get(technician_id)
        clean_skill = require_text(skill, field="skill", maximum=48).lower()
        held = {item.skill: item for item in self.skills(technician_id)}
        if clean_skill not in held:
            raise NotFoundError(
                f"{clean_skill} is not recorded for this technician",
                entity="technician",
                id=technician_id,
            )
        with self._store.mutate(
            "technician.skill_removed", ENTITY, technician_id, {"skill": clean_skill}
        ):
            self._store.execute(
                "DELETE FROM technician_skills WHERE technician_id = ? AND skill = ?",
                (technician_id, clean_skill),
            )
        return held[clean_skill]

    def skills(self, technician_id: str) -> list[Skill]:
        self.get(technician_id)
        rows = self._store.query_all(
            "SELECT skill, level FROM technician_skills WHERE technician_id = ? ORDER BY skill",
            (technician_id,),
        )
        return [Skill(skill=row.text("skill"), level=row.integer("level")) for row in rows]

    def set_cost_rate(
        self, technician_id: str, *, cost_rate_cents: int, from_day: str | None = None
    ) -> Technician:
        """Record what an hour of this technician's time costs the business."""
        self.get(technician_id)
        from fieldmark.domain.terms import schedule
        from fieldmark.domain.validation import check_iso_date

        start = check_iso_date(from_day, field="from") or self._store.today().isoformat()
        rate = check_integer(cost_rate_cents, field="cost_rate_cents", minimum=0)
        with self._store.mutate(
            "technician.cost_rate_changed",
            ENTITY,
            technician_id,
            {"cost_rate_cents": rate, "from": start},
        ):
            # The state the rule turns on is read inside the write: read first, a
            # technician taken off the rota in between had their hour set to
            # nothing while they were still working.
            technician = self.get(technician_id)
            if rate == 0 and technician.status == "active":
                # A working technician whose hour costs nothing is a hole in every
                # margin: the jobs they did read as free labour, and the report
                # that says which work pays cannot see the cost at all. A rate of
                # zero is for somebody who has left, not for somebody on the rota.
                raise ValidationError(
                    "an active technician's hour cannot cost nothing",
                    field="cost_rate_cents",
                    technician_id=technician_id,
                )
            # An initial undated rate is the base for entries subsequently
            # booked on earlier days. A dated change never rewrites that base.
            if from_day is None and not self._store.count(
                "SELECT count(*) FROM work_order_labour WHERE technician_id=?", (technician_id,)
            ):
                self._store.execute(
                    "UPDATE technicians SET cost_rate_cents=? WHERE id=?", (rate, technician_id)
                )
            schedule(
                self._store,
                technician_id,
                "cost",
                start,
                self.get(technician_id).cost_rate_cents,
                rate,
            )
        return self.get(technician_id)

    def set_daily_capacity(self, technician_id: str, *, minutes: int) -> Technician:
        """Change the room a technician has in a day, without squeezing the rota.

        A day already promised more hours than the new capacity allows would be
        over the room the technician has, and every board that reads the day
        would show a technician in two places at once. The change waits until
        the rota fits inside it.
        """
        self.get(technician_id)
        capacity = check_integer(minutes, field="minutes", minimum=1, maximum=1440)
        with self._store.mutate(
            "technician.capacity_changed",
            ENTITY,
            technician_id,
            {"to": capacity},
        ):
            # The fullest day is read inside the write that shrinks the day: read
            # first, a visit booked from the same reading passed the check and
            # the day ended up promising more than the technician works.
            worst = self._fullest_day(technician_id)
            if capacity < worst:
                raise ConflictError(
                    "the rota already promises more hours than that in one day",
                    technician_id=technician_id,
                    booked_minutes=worst,
                )
            self._store.execute(
                "UPDATE technicians SET daily_capacity_minutes = ?, updated_at = ? WHERE id = ?",
                (capacity, format_instant(self._store.clock.now()), technician_id),
            )
        return self.get(technician_id)

    def _fullest_day(self, technician_id: str) -> int:
        """The most minutes one day already asks of this technician.

        The day is the day where the work happens, not the day the timestamp
        falls on in UTC. Grouping the stored text put half past midnight in
        Athens on the day before, so two visits that both land on one local day
        were counted as two quieter days and the capacity could be cut below
        what the rota already promised.
        """
        totals: dict[date, int] = {}
        rows = self._store.query_all(
            "SELECT starts_at, minutes FROM rota_assignments WHERE technician_id = ?",
            (technician_id,),
        )
        for row in rows:
            booked_on = local_day(parse_instant(row.text("starts_at")), self._store.zone)
            totals[booked_on] = totals.get(booked_on, 0) + row.integer("minutes")
        return max(totals.values(), default=0)

    def _refuse_visits_still_booked(self, technician_id: str, target: str) -> None:
        """Somebody off the rota still has visits on the board in their name.

        Taking them off leaves those visits planned for a person the board will
        not show: the day's dispatch reads the active technicians, so the work
        disappears from the plan and nobody is sent. The visits move first.
        """
        booked = self._store.count(
            "SELECT count(*) FROM rota_assignments WHERE technician_id = ? AND starts_at >= ?",
            (technician_id, format_instant(self._store.clock.now())),
        )
        if booked:
            raise ConflictError(
                "that technician still has visits booked",
                technician_id=technician_id,
                status=target,
                visits=booked,
            )

    def _refuse_a_van_still_holding_stock(self, technician_id: str, target: str) -> None:
        """A technician off the rota keeps the van, and the parts on it.

        Taking somebody out of the rota stops the van being planned, so whatever
        stands on it is stock the book still counts and nobody can fit: the
        shelf value stays up, the part reads as held, and the next person to
        count the store finds it missing. Empty the van first.
        """
        held = self._store.count(
            "SELECT coalesce(sum(m.quantity), 0) FROM stock_ledger m"
            " JOIN stock_locations l ON l.id = m.location_id"
            " WHERE l.technician_id = ?",
            (technician_id,),
        )
        if held > 0:
            raise ConflictError(
                "that technician's van still holds stock",
                technician_id=technician_id,
                status=target,
                on_van=held,
            )

    def require_active(self, technician_id: str) -> Technician:
        """The technician, if the book can still send them out.

        A visit booked, hours written against a job and a slot on the rota all
        ask the same question, and they each answered it in their own copy: one
        of the three had already drifted to a different message and a different
        payload. The rule lives here now, so a fourth path inherits it.
        """
        technician = self.get(technician_id)
        if technician.status != "active":
            raise ConflictError(
                "an inactive technician cannot be booked",
                technician_id=technician_id,
                status=technician.status,
            )
        return technician

    def change_status(self, technician_id: str, status: str) -> Technician:
        """Take a technician out of the rota, or put them back on it."""
        target = check_choice(status, field="status", allowed=STATUSES)
        current = self.get(technician_id)
        if current.status == target:
            return current
        if target != "active":
            self._refuse_a_van_still_holding_stock(technician_id, target)
            self._refuse_visits_still_booked(technician_id, target)
        with self._store.mutate(
            "technician.status_changed",
            ENTITY,
            technician_id,
            {"from": current.status, "to": target},
        ):
            self._store.execute(
                "UPDATE technicians SET status = ?, updated_at = ? WHERE id = ?",
                (target, format_instant(self._store.clock.now()), technician_id),
            )
        return self.get(technician_id)

    def _current(self, row: Row) -> Technician:
        item = Technician.from_row(row)
        return replace(
            item,
            cost_rate_cents=price_on(
                self._store, item.id, "cost", self._store.today(), item.cost_rate_cents
            ),
        )

    def get(self, technician_id: str) -> Technician:
        row = self._store.query_one("SELECT * FROM technicians WHERE id = ?", (technician_id,))
        if row is None:
            raise NotFoundError(
                f"no technician with id {technician_id}", entity=ENTITY, id=technician_id
            )
        return self._current(row)

    def find_by_code(self, code: str) -> Technician | None:
        row = self._store.query_one(
            "SELECT * FROM technicians WHERE code = ?", (normalise_code(code),)
        )
        return None if row is None else self._current(row)

    def list_active(self) -> list[Technician]:
        rows = self._store.query_all(
            "SELECT * FROM technicians WHERE status = 'active' ORDER BY code"
        )
        return [self._current(row) for row in rows]
