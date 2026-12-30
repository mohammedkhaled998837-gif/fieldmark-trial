# Data, logging and egress

## What is stored

One SQLite file, named by `FIELDMARK_DB` and created mode `0600`. It holds:

- customer accounts, sites and equipment, as described in
  [architecture.md](architecture.md);
- the audit trail: one row per change, with the operator, the action, the record
  and a JSON detail of the previous value.

No credentials, tokens or keys are stored. Configuration lives in the
environment.

## What is written to the log

Structured events on stderr: one line per event, JSON when
`FIELDMARK_LOG_JSON=1`, human-readable otherwise. Commands record their own
execution and its outcome. Records themselves are never logged in full: an event
names the record identifier, not the record.

## What leaves the machine

Nothing, unless an operator sets `FIELDMARK_SENTRY_DSN`. With a DSN set, an
unhandled exception is reported to that endpoint, including the traceback and
the release identifier. Leave it unset and the program has no network code path
at all.

Metrics are kept in the process that produced them and printed by
`fieldmark metrics`. Nothing is pushed to a collector.

## Backups

`fieldmark backup --to PATH` writes a copy through the engine's backup call and
sets mode `0600` on the result. The copy is a complete database: restore by
pointing `FIELDMARK_DB` at it.

## Retention

Fieldmark never deletes a record on its own. The audit trail grows with the work
done and is never pruned automatically; a contractor who must keep seven years of
history should keep the database, and the backups, for that long.
