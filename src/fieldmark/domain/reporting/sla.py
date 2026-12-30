"""The numbers a service manager asks for, kept next to the thing they measure."""

from __future__ import annotations

from dataclasses import dataclass

from fieldmark.clock import parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.workorders import WorkOrder


@dataclass(frozen=True)
class PromiseResult:
    """One job measured against the promise it carried."""

    code: str
    priority: str
    response_due_at: str
    responded_at: str | None
    resolution_due_at: str | None
    completed_at: str | None
    response_met: bool | None
    resolution_met: bool | None
    response_minutes_late: int
    resolution_minutes_late: int


@dataclass(frozen=True)
class SlaReport:
    """The promises a contract's jobs carried, and how they were kept."""

    contract_id: str
    jobs: int
    answered: int
    finished: int
    response_met: int
    response_missed: int
    resolution_met: int
    resolution_missed: int
    worst_response_minutes_late: int
    worst_resolution_minutes_late: int

    @property
    def response_rate(self) -> float:
        measured = self.response_met + self.response_missed
        return 0.0 if measured == 0 else self.response_met / measured

    @property
    def resolution_rate(self) -> float:
        measured = self.resolution_met + self.resolution_missed
        return 0.0 if measured == 0 else self.resolution_met / measured


def _minutes_late(due: str | None, happened: str | None) -> int:
    """Whole minutes by which the event missed the promise, zero when it did not."""
    if due is None or happened is None:
        return 0
    gap = (parse_instant(happened) - parse_instant(due)).total_seconds() / 60
    return max(0, int(gap))


def measure(order: WorkOrder) -> PromiseResult:
    """Judge one job against the promise it carried."""
    response_late = _minutes_late(order.response_due_at, order.responded_at)
    resolution_late = _minutes_late(order.resolution_due_at, order.completed_at)
    return PromiseResult(
        code=order.code,
        priority=order.priority,
        response_due_at=order.response_due_at or "",
        responded_at=order.responded_at,
        resolution_due_at=order.resolution_due_at,
        completed_at=order.completed_at,
        response_met=None if order.responded_at is None else response_late == 0,
        resolution_met=None if order.completed_at is None else resolution_late == 0,
        response_minutes_late=response_late,
        resolution_minutes_late=resolution_late,
    )


def _summarise(contract_id: str, orders: list[WorkOrder]) -> SlaReport:
    """Measure a set of jobs and total them up."""
    measured = [measure(order) for order in orders]
    return SlaReport(
        contract_id=contract_id,
        jobs=len(measured),
        answered=sum(1 for result in measured if result.responded_at is not None),
        finished=sum(1 for result in measured if result.completed_at is not None),
        response_met=sum(1 for result in measured if result.response_met),
        response_missed=sum(1 for result in measured if result.response_met is False),
        resolution_met=sum(1 for result in measured if result.resolution_met),
        resolution_missed=sum(1 for result in measured if result.resolution_met is False),
        worst_response_minutes_late=max(
            (result.response_minutes_late for result in measured), default=0
        ),
        worst_resolution_minutes_late=max(
            (result.resolution_minutes_late for result in measured), default=0
        ),
    )


class Reporter:
    """Reads the book and answers the monthly questions."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def jobs_for(self, contract_id: str) -> list[WorkOrder]:
        """Every job opened under one contract."""
        from fieldmark.domain.workorders import WorkOrderRepository

        return [
            order
            for order in WorkOrderRepository(self._store).list_by_contract(contract_id)
            if order.response_due_at is not None
        ]

    def sla(self, contract_id: str) -> SlaReport:
        """How the promises on one contract's jobs were kept."""
        return _summarise(contract_id, self.jobs_for(contract_id))

    def sla_by_priority(self, contract_id: str) -> dict[str, SlaReport]:
        """The same measurement, split by the priority the job carried."""
        grouped: dict[str, list[WorkOrder]] = {}
        for order in self.jobs_for(contract_id):
            grouped.setdefault(order.priority, []).append(order)
        return {
            priority: _summarise(contract_id, orders)
            for priority, orders in sorted(grouped.items())
        }
