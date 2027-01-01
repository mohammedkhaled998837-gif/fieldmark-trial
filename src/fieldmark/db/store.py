"""The write choke point.

Every statement in this program goes through :class:`Store`. That gives one
place to open a transaction, one place to stamp the audit trail, and one place
a guard test can point at when it checks that no other module talks to the
driver directly.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import TracebackType

from fieldmark.clock import Clock, format_instant, local_day, parse_instant
from fieldmark.db import connection as db_connection
from fieldmark.db.migrations import current_version, upgrade
from fieldmark.db.rows import SqliteRow
from fieldmark.db.schema import SCHEMA_VERSION
from fieldmark.errors import EnvironmentFailure
from fieldmark.ids import IdGenerator


@dataclass(frozen=True)
class AuditEntry:
    """One recorded change: who made it, what it was, and what it replaced."""

    recorded_at: str
    actor: str
    action: str
    detail: str


class Store:
    """A database handle that knows the clock, the operator and the schema."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        clock: Clock,
        actor: str | None = None,
        zone: str = "UTC",
    ) -> None:
        self.connection = connection
        self.clock = clock
        self.actor = actor
        #: The operator's own zone. Every "what day is it" a person reads - a
        #: report window, an overdue list - is answered here rather than on the
        #: UTC day, which is a day behind for everybody east of London after
        #: midnight.
        self.zone = zone
        self.previous_version = 0
        connection.create_function(
            "desk_day",
            1,
            lambda value: local_day(parse_instant(value), self.zone).isoformat() if value else None,
        )
        self.ids = IdGenerator(clock)
        self._depth = 0

    @classmethod
    def open(
        cls,
        path: Path,
        clock: Clock,
        *,
        actor: str | None = None,
        create: bool = False,
        zone: str = "UTC",
    ) -> Store:
        """Open the database and bring its schema up to date."""
        connection = db_connection.connect(path, create=create)
        store = cls(connection, clock, actor, zone)
        version = current_version(connection)
        store.previous_version = version
        if version == 0 and not create:
            connection.close()
            raise EnvironmentFailure(
                f"{path} holds no fieldmark schema: run 'fieldmark init' first", path=str(path)
            )
        if version < SCHEMA_VERSION and not create:
            connection.close()
            raise EnvironmentFailure(
                f"schema {version} needs an upgrade. Run fieldmark init on {path}"
            )
        upgrade(connection, clock, zone=zone)
        return store

    def today(self) -> date:
        """The desk day, in the operator's time zone."""
        return local_day(self.clock.now(), self.zone)

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    @property
    def in_transaction(self) -> bool:
        return self._depth > 0

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Run a block inside one write transaction.

        The outermost block takes the write lock up front (``BEGIN IMMEDIATE``)
        so check-then-write rules cannot interleave with another process. A
        nested block becomes a savepoint, which lets a caller wrap a batch and
        still roll back a single failing row.
        """
        savepoint = f"fieldmark_sp_{self._depth}"
        if self._depth == 0:
            self.connection.execute("BEGIN IMMEDIATE")
        else:
            self.connection.execute(f"SAVEPOINT {savepoint}")
        self._depth += 1
        try:
            yield
        except BaseException:
            self._depth -= 1
            if self._depth == 0:
                self.connection.execute("ROLLBACK")
            else:
                self.connection.execute(f"ROLLBACK TO SAVEPOINT fieldmark_sp_{self._depth}")
                self.connection.execute(f"RELEASE SAVEPOINT fieldmark_sp_{self._depth}")
            raise
        else:
            self._depth -= 1
            if self._depth == 0:
                self.connection.execute("COMMIT")
            else:
                self.connection.execute(f"RELEASE SAVEPOINT fieldmark_sp_{self._depth}")

    @contextmanager
    def write(self, entity: str) -> Iterator[None]:
        """Run one audited change: one transaction, one metric when it lands.

        The metric is recorded only after the transaction commits, so a change
        that rolls back is never counted as written.
        """
        from fieldmark.telemetry import METRICS

        with self.transaction():
            yield
        METRICS.record_write(entity)

    def execute(self, sql: str, params: Sequence[object] = ()) -> sqlite3.Cursor:
        """Run one statement with bound parameters."""
        return self.connection.execute(sql, tuple(params))

    def query_all(self, sql: str, params: Sequence[object] = ()) -> list[SqliteRow]:
        cursor = self.connection.execute(sql, tuple(params))
        return [SqliteRow(row) for row in cursor.fetchall()]

    def query_one(self, sql: str, params: Sequence[object] = ()) -> SqliteRow | None:
        row = self.connection.execute(sql, tuple(params)).fetchone()
        return None if row is None else SqliteRow(row)

    def count(self, sql: str, params: Sequence[object] = ()) -> int:
        """The single number a counting query returns."""
        row = self.connection.execute(sql, tuple(params)).fetchone()
        return int(row[0]) if row is not None and row[0] is not None else 0

    def integrity_check(self) -> str:
        """Run the engine's own consistency check and return its verdict."""
        return db_connection.integrity_report(self.connection)

    def probe_write(self) -> bool:
        """Check that a write transaction can be taken, and give it straight back."""
        try:
            self.connection.execute("BEGIN IMMEDIATE")
            self.connection.execute("ROLLBACK")
        except sqlite3.Error:
            return False
        return True

    @contextmanager
    def mutate(
        self,
        action: str,
        entity: str,
        entity_id: str,
        detail: dict[str, object] | None = None,
    ) -> Iterator[None]:
        """Run one change and record who made it, in a single transaction.

        The audit entry is written before the body runs, so a body that raises
        takes the entry down with it. Callers that need a different order can
        still use ``write`` and ``audit`` directly.
        """
        with self.write(entity):
            self.audit(action, entity, entity_id, detail)
            yield

    def audit(
        self,
        action: str,
        entity: str,
        entity_id: str,
        detail: dict[str, object] | None = None,
    ) -> None:
        """Record who changed what, inside the transaction making the change."""
        if self._depth == 0:
            raise RuntimeError("an audit entry must share the transaction it describes")
        actor = (self.actor or "").strip()
        if not actor:
            raise EnvironmentFailure(
                "this command changes records, so it needs a named operator: pass --actor "
                "or set FIELDMARK_ACTOR",
                field="actor",
            )
        self.connection.execute(
            "INSERT INTO audit_log (recorded_at, actor, action, entity, entity_id, detail)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                format_instant(self.clock.now()),
                actor,
                action,
                entity,
                entity_id,
                json.dumps(detail or {}, sort_keys=True),
            ),
        )

    def audit_trail(self, entity: str, entity_id: str) -> list[AuditEntry]:
        """Every recorded change to one record, oldest first."""
        rows = self.query_all(
            "SELECT recorded_at, actor, action, detail FROM audit_log"
            " WHERE entity = ? AND entity_id = ? ORDER BY id",
            (entity, entity_id),
        )
        return [
            AuditEntry(
                recorded_at=row.text("recorded_at"),
                actor=row.text("actor"),
                action=row.text("action"),
                detail=row.text("detail"),
            )
            for row in rows
        ]
