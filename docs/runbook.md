# Runbook

## First install

```bash
python3 -m pip install fieldmark
export FIELDMARK_DB=/var/lib/fieldmark/ops.db
export FIELDMARK_ACTOR=ops@example.com
fieldmark init
fieldmark healthcheck
```

## Daily checks

`fieldmark healthcheck` answers "is this database usable right now". It exits
`0` when healthy and `1` with a list of problems when not. A cron entry that
mails on a non-zero exit is enough.

## Backups

```bash
fieldmark backup --to /var/backups/fieldmark/ops-$(date +%F).db
```

The command refuses to overwrite an existing file, so a dated name is required.
Restore by pointing `FIELDMARK_DB` at the copy and running
`fieldmark healthcheck` before letting anyone write to it.

## Upgrading

Install the new version and run `fieldmark init`. Pending migrations are applied
in one transaction each; the schema version is recorded as they land. A
database written by a newer build is refused rather than opened, so an
accidental downgrade cannot corrupt records.

## When a command fails

1. Read the code: `FM-11xx` is a value that breaks a rule, `FM-12xx` a missing
   record, `FM-13xx` a conflict, `FM-30xx` the environment.
2. `fieldmark healthcheck` for anything that smells like the database.
3. `fieldmark metrics` to see what this process managed to do.
4. The audit trail explains what changed and who changed it; query
   `audit_log` directly if a record looks wrong.

## When money has to go back

A refund is money leaving the bank, and it is a record of its own: a credit note
takes money off a bill, a refund hands money over, and the books keep them apart
because the bank does.

1. `fieldmark invoice show REF` for what the invoice took and what it still
   holds. A refund above that is refused, and a credit note cannot fund one:
   crediting a wrong bill does not put money in the till.
2. `fieldmark invoice refund REF --amount X --on DATE --method M --reason TEXT`.
   The day has to be the day the invoice went out or later, because a statement
   for a day before it would show money leaving an account with nothing on it.
3. `fieldmark report refunds --days 30` to see what went back, and
   `fieldmark export refunds --out FILE` to hand it to the bank reconciliation.
4. A refund opens the invoice's balance again by what it gave away, so a bill
   that was paid in full is part paid afterwards. That is the correct answer,
   not a bug: the customer has that much less of the bill paid.

## What not to do

- Do not edit the database file with another tool while Fieldmark is writing to
  it. Stop the commands, copy the file, edit the copy.
- Do not delete rows from `schema_migrations`. The program treats a gap in that
  table as a corrupt installation and refuses to open the database.
