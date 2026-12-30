"""How a stored row is read, without naming the driver.

The domain layer maps rows into records. It asks for a value by column name and
receives it already converted, so a rule about a record never depends on how
the engine happened to store the value.
"""

from __future__ import annotations

import sqlite3
from typing import Protocol


class Row(Protocol):
    """A stored row, read by column name and converted on the way out."""

    def text(self, column: str) -> str:
        """A column that is always present."""

    def optional_text(self, column: str) -> str | None:
        """A column that may be absent."""

    def integer(self, column: str) -> int:
        """A whole-number column."""

    def flag(self, column: str) -> bool:
        """A column stored as 0 or 1."""


class SqliteRow:
    """Adapts a driver row to the typed interface the domain reads."""

    __slots__ = ("_row",)

    def __init__(self, row: sqlite3.Row) -> None:
        self._row = row

    def text(self, column: str) -> str:
        value = self._row[column]
        if value is None:
            raise ValueError(f"column {column} is unexpectedly empty")
        return str(value)

    def optional_text(self, column: str) -> str | None:
        value = self._row[column]
        return None if value is None else str(value)

    def integer(self, column: str) -> int:
        value = self._row[column]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"column {column} does not hold a whole number")
        return value

    def flag(self, column: str) -> bool:
        return self.integer(column) != 0
