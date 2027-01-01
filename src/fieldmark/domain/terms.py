"""Read the terms that applied on a business day."""

from __future__ import annotations

from datetime import date

from fieldmark.db.store import Store


def price_on(store: Store, subject: str, kind: str, day: date, base: int) -> int:
    row = store.query_one(
        "SELECT cents FROM price_history WHERE subject=? AND kind=? AND starts_on<=? ORDER "
        "BY starts_on DESC LIMIT 1",
        (subject, kind, day.isoformat()),
    )
    return row.integer("cents") if row else base


def schedule(store: Store, subject: str, kind: str, start: str, base: int, price: int) -> None:
    """Keep the original figure even when the schedule is entered out of order."""
    store.execute("INSERT OR IGNORE INTO price_history VALUES (?,?, '',?)", (subject, kind, base))
    store.execute(
        "INSERT OR REPLACE INTO price_history VALUES (?,?,?,?)", (subject, kind, start, price)
    )


def in_force(
    store: Store,
    subject: str,
    day: date,
    status: str,
    *,
    start: str | None = None,
    end: str | None = None,
) -> bool:
    """A contract starts with its agreed term. Later suspensions and departures
    take effect on their recorded desk day. Expiry keeps the inclusive last day.
    """
    when = day.isoformat()
    if (start and when < start) or (end and when > end):
        return False
    state = status_on(store, subject, day, status)
    return state == "active" or (state == "expired" and end is not None and when <= end)


def status_on(store: Store, subject: str, day: date, status: str) -> str:
    """Replay only lifecycle changes, keeping an agreement's original term."""
    changes = store.query_all(
        """SELECT desk_day(recorded_at) AS day,json_extract(detail,'$.to') AS target,
        action FROM audit_log WHERE entity_id=? AND action IN
        ('contract.active','contract.suspended','contract.cancelled','contract.expired',
         'technician.status_changed','part.retired') ORDER BY id""",
        (subject,),
    )
    if not changes:
        return status
    state = "draft" if changes[0].text("action") == "contract.cancelled" else "active"
    for row in changes:
        if row.text("day") <= day.isoformat():
            state = row.optional_text("target") or "retired"
    return state
