"""Reading a whole table back, optionally narrowed to one state.

Purchasing and quoting both list their documents this way, and a third surface
would too. The shape is the same every time: every row in a stable order, or
only the rows in one state after checking the state is a real one.

The two statements are written out by the caller rather than built from a table
name, so nothing here assembles SQL from a string that could arrive from
elsewhere.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from fieldmark.db.rows import SqliteRow
from fieldmark.db.store import Store
from fieldmark.domain.validation import check_choice

Row = TypeVar("Row")


@dataclass(frozen=True)
class Listing:
    """The two statements one document table is read with."""

    everything: str
    in_status: str
    allowed: tuple[str, ...]


def listed(
    store: Store,
    *,
    queries: Listing,
    status: str | None,
    field: str,
    build: Callable[[SqliteRow], Row],
) -> list[Row]:
    """Every row as ``build`` makes it, or only those in ``status``."""
    if status is None:
        rows = store.query_all(queries.everything)
    else:
        chosen = check_choice(status, field=field, allowed=queries.allowed)
        rows = store.query_all(queries.in_status, (chosen,))
    return [build(row) for row in rows]
