"""One numbered step of the schema, as a value both halves can import."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Migration:
    """One numbered, named step of the schema."""

    version: int
    name: str
    statements: tuple[str, ...]
