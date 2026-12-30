# Security model

## What Fieldmark protects

- **Local data.** The database is created with mode `0600`. Backups inherit the
  same requirement.
- **Attribution.** Every mutation writes an audit entry naming the operator, the
  action, the record and the previous value. The operator is required: a write
  with a blank actor is refused with `FM-3000`.
- **Secrets.** Configuration comes from the environment. No credential is ever
  written to the database, a log line or a report.
- **Egress.** Nothing leaves the machine. The single exception is crash
  reporting, which stays off unless `FIELDMARK_SENTRY_DSN` is set by the
  operator.

## What it does not claim

- **The actor is attribution, not authentication.** Fieldmark records who says
  they made a change. It does not verify that claim; that is the job of whatever
  runs the command, such as an operating-system account or a wrapper that sets
  `FIELDMARK_ACTOR` after authenticating.
- **The database is not encrypted at rest.** Anyone who can read the file can
  read the records. Use filesystem permissions or full-disk encryption.
- **SQLite is a single-host store.** It is not a multi-writer server, and the
  write lock serialises changes from one machine.

## What the dependency audit covers

The build audits the packages that ship with Fieldmark - the runtime
dependencies in `pyproject.toml` - through `scripts/audit_runtime.py`, not the
development toolchain. A test runner, a linter or the audit tool itself is not
installed with the package, so an advisory in one of them is not a problem a
user carries, and it does not fail the build.

When an advisory in a development tool cannot be fixed on the oldest Python the
project supports, it is written here with its name, its advisory identifier and
the reason it does not reach a user. None is recorded at the moment.

An advisory in a runtime dependency is a different matter: it is fixed by
upgrading, or by a documented skip with its reason on the line, never by
letting the step fail quietly.

## Reporting a problem

Open a private security advisory on the repository rather than a public issue,
and include the version (`fieldmark --version`) and the smallest reproduction
you can build.
