"""The objects a command needs, assembled once per invocation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import click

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
            for row in self._store.query_all(
                "SELECT number FROM invoices WHERE status='void' AND issued_on IS NOT "
                "NULL AND voided_at IS NULL"
            ):
                click.echo(
                    f"Unknown void day for {row.text('number')}. The audit trail has no date. "
                    f"Check invoice show {row.text('number')} before reporting.",
                    err=True,
                )
            for row in self._store.query_all(
                "SELECT number FROM credit_notes WHERE reversal_reason IS NOT NULL "
                "AND reversed_at IS NULL"
            ):
                click.echo(
                    f"Unknown reversal day for {row.text('number')}. No date in audit trail.",
                    err=True,
                )
            for row in self._store.query_all(
                "SELECT number FROM purchase_orders WHERE status='cancelled' "
                "AND cancelled_at IS NULL"
            ):
                click.echo(
                    f"Unknown cancellation day for {row.text('number')}. No date in audit trail.",
                    err=True,
                )
            for row in self._store.query_all(
                "SELECT code FROM service_contracts c WHERE status='cancelled' "
                "AND cancelled_on IS NULL AND NOT EXISTS (SELECT 1 FROM audit_log "
                "WHERE entity_id=c.id AND action='contract.cancelled')"
            ):
                click.echo(
                    f"Unknown cancellation day for {row.text('code')}. No date in audit trail.",
                    err=True,
                )
        elif write and self._store.actor is None:
            self._store.actor = actor
        if write:
            # Here and not on every open: a report never writes to the book, and
            # the audit trail needs the operator a change is made under.
            from fieldmark.domain.billing import BillingService

            BillingService(self._store).repair_statuses()
        return self._store

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None
