"""What a set of jobs billed and cost, added up under the account that owns them.

The return-visit page and the warranty page pick their jobs by different rules
and then do the same sum. Each job is costed through ``job_cost``, the same
reading the job page uses, so the account's figure and its jobs' figures cannot
disagree.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.reporting.money import job_cost


@dataclass(frozen=True)
class AccountCost:
    """One account's jobs, what they billed and what they cost in parts and hours."""

    code: str
    name: str
    jobs: int
    billed_cents: int
    cost_cents: int
    margin_cents: int = field(init=False)

    def __post_init__(self) -> None:
        """Hold the margin as a field, so the JSON carries it."""
        object.__setattr__(self, "margin_cents", self.billed_cents - self.cost_cents)


def costs_by_account(store: Store, rows: Iterable[Row]) -> list[AccountCost]:
    """Cost each job and add it to its account, the dearest account first.

    A row is one job: its ``work_order_id`` and its account's ``code`` and ``name``.
    """
    held: dict[str, list[int]] = {}
    names: dict[str, str] = {}
    for row in rows:
        code = row.text("code")
        names[code] = row.text("name")
        cost = job_cost(store, row.text("work_order_id"))
        counted = held.setdefault(code, [0, 0, 0])
        counted[0] += 1
        counted[1] += cost.billed_cents
        counted[2] += cost.parts_cost_cents + cost.labour_value_cents
    found = [
        AccountCost(
            code=code,
            name=names[code],
            jobs=counted[0],
            billed_cents=counted[1],
            cost_cents=counted[2],
        )
        for code, counted in held.items()
    ]
    found.sort(key=lambda row: (-row.cost_cents, row.code))
    return found
