"""The objects a command needs, assembled once per invocation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from fieldmark.clock import Clock, SystemClock
from fieldmark.config import Settings, require_actor
from fieldmark.db.store import Store


@dataclass
class CliContext:
    """Configuration, clock and the lazily opened store."""

    settings: Settings
    json_output: bool
    #: The operator said they mean to replace files that are already there.
    force: bool = False
    clock: Clock = field(default_factory=SystemClock)
    _store: Store | None = field(default=None, init=False)

    @property
    def db_path(self) -> Path:
        return self.settings.db_path

    def store(self, *, create: bool = False, write: bool = False) -> Store:
        """Open the database on first use; a write needs a named operator."""
        actor = self.settings.actor
        if write:
            actor = require_actor(actor)
        if self._store is None:
            self._store = Store.open(
                self.db_path, self.clock, actor=actor, create=create, zone=self.settings.timezone
            )
        elif write and self._store.actor is None:
            self._store.actor = actor
        return self._store

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None
