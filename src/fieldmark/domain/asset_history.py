"""Everything the book remembers about one machine, in the order it happened.

An asset page answers the question an engineer asks on site: what have we done
to this thing, when, and what is still open on it. The entries come from the job
book and the maintenance plan, because those are the two places work on a
machine is recorded; a return visit carries the job it followed, so a fix that
came back is visible rather than buried in two separate codes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import day_of
from fieldmark.errors import NotFoundError


@dataclass(frozen=True)
class Entry:
    """One thing that happened to the asset."""

    when: str
    kind: str
    reference: str
    detail: str
    open: bool = False


@dataclass(frozen=True)
class AssetHistory:
    """The asset, and its entries newest first."""

    asset_id: str
    code: str
    name: str
    entries: list[Entry] = field(default_factory=list)

    @property
    def open_jobs(self) -> int:
        """Jobs on this asset that are still waiting on somebody."""
        return sum(1 for entry in self.entries if entry.open)


def _state_of(completed_at: str | None, status: str) -> tuple[str, bool]:
    """How one job on the machine reads, and whether it is still open.

    A cancelled job is work nobody did, so it is not open work: counting it as
    open puts a visit on the engineer's list for a machine the customer has
    already called off, and the job book, which leaves cancelled work out of its
    open list, disagrees with the page about the same job.
    """
    if completed_at is not None:
        return "finished", False
    if status == "cancelled":
        return "cancelled", False
    return f"open, {status}", True


def asset_history(store: Store, asset_id: str, *, limit: int = 50) -> AssetHistory:
    """Read the jobs and planned visits recorded against one asset."""
    row = store.query_one("SELECT code, name FROM assets WHERE id = ?", (asset_id,))
    if row is None:
        raise NotFoundError(f"no asset with id {asset_id}", entity="asset", id=asset_id)
    jobs = store.query_all(
        "SELECT w.code AS code, w.status AS status, w.priority AS priority,"
        " w.reported_at AS reported_at, w.completed_at AS completed_at,"
        " f.code AS follows_up FROM work_orders w"
        " LEFT JOIN work_orders f ON f.id = w.follows_up_id"
        " WHERE w.asset_id = ? ORDER BY w.reported_at DESC LIMIT ?",
        (asset_id, limit),
    )
    entries: list[Entry] = []
    for job in jobs:
        state, still_open = _state_of(job.optional_text("completed_at"), job.text("status"))
        followed = job.optional_text("follows_up")
        detail = f"{job.text('priority')} job, {state}"
        if followed:
            detail += f", return visit after {followed}"
        entries.append(
            Entry(
                when=day_of(store, job.text("reported_at")) or job.text("reported_at")[:10],
                kind="job",
                reference=job.text("code"),
                detail=detail,
                open=still_open,
            )
        )
    visits = store.query_all(
        "SELECT v.due_on AS due_on, w.code AS code, w.status AS status"
        " FROM maintenance_visits v JOIN work_orders w ON w.id = v.work_order_id"
        " WHERE v.asset_id = ? ORDER BY v.due_on DESC LIMIT ?",
        (asset_id, limit),
    )
    for visit in visits:
        entries.append(
            Entry(
                when=visit.text("due_on"),
                kind="planned visit",
                reference=visit.text("code"),
                detail=visit.text("status"),
            )
        )
    entries.sort(key=lambda entry: (entry.when, entry.reference), reverse=True)
    return AssetHistory(
        asset_id=asset_id,
        code=row.text("code"),
        name=row.text("name"),
        entries=entries[:limit],
    )
