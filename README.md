# Fieldmark

Fieldmark is a command-line operations system for a small maintenance
contractor: the companies that keep chillers, lifts, pumps and generators
running at other people's sites.

It holds the account that pays, the sites it pays for, the equipment standing
there, the contract that covers it, the technicians who attend, the parts they
fit, and the invoices that follow. Everything is stored in one SQLite file that
an operator owns, can copy, and can inspect without Fieldmark.

## Why it exists

A maintenance contractor runs on promises: respond within four hours, attend
inside the customer's opening hours, keep the preventive visit on schedule,
bill the contract fee whether or not anyone calls. Those promises interact, and
spreadsheets stop holding them at about the third customer. Fieldmark keeps the
promises as data, checks them when a work order moves, and reports on them at
month end.

## What it does today

- Accounts, sites and equipment, with the rules each one must satisfy.
- Contracts: coverage, per-priority promises, billing periods, renewal, and the
  preventive visits a cadence promises.
- Work orders: attendance hours inside the site's window, the promise clock,
  labour, and the parts fitted.
- A rota that refuses to put one technician in two places, or to promise more
  minutes than the day holds.
- Stock across warehouses and vans, transfers in one transaction, reservations
  for a job, and purchase orders to the suppliers the parts come from.
- Quotes with priced lines and an expiry, where a yes opens the draft job.
- Invoices from a job, from contract periods or from an accepted quote, a
  monthly run that bills every contract in force once, payments against them,
  and credit notes when something was billed that should not have been.
- Reports: promises kept, promises by priority, technician utilisation, contract
  and job margin, parts consumed, aged debt, quote conversion, and one monthly
  pack per customer.
- One `attention` command that gathers everything falling due.
- An audit trail: every change records who made it, when, and what it replaced.
- A health check and process metrics, for the machine this runs on.

Each area is described in [docs/architecture.md](docs/architecture.md).

## Install

```bash
python3 -m pip install fieldmark
# or, from a checkout:
python3 -m pip install -e ".[dev]"
```

Fieldmark needs Python 3.10 or newer.

## Quick start

```bash
export FIELDMARK_DB=./fieldmark.db
export FIELDMARK_ACTOR=you@example.com

fieldmark init
fieldmark customer add --code ACME-NORTH --name "Acme North" --email ap@acme.example
fieldmark site add --customer ACME-NORTH --code HQ --name "Head office" \
  --timezone Europe/Berlin --country DE
fieldmark asset add --customer ACME-NORTH --site HQ --code CH-01 \
  --name "Rooftop chiller" --category chiller --criticality high
fieldmark asset list --customer ACME-NORTH --site HQ
```

Every command accepts `--json`, which prints one machine-readable envelope and
keeps the same exit statuses as the text mode.

## Commands

| Command | What it does |
| --- | --- |
| `init` | Create the database, or bring an existing one up to the current schema. |
| `healthcheck` | Check integrity, schema version and writability. |
| `metrics` | Print the metrics this process gathered in Prometheus text format. |
| `backup` / `verify-backup` / `restore` | Copy the database, check a copy is sound, put one back. |
| `check` | Look for records that cannot be right, and name each one. |
| `find` | Find accounts, places, equipment, jobs, contracts, invoices and quotes by what they say. |
| `customer add` / `list` / `show` / `rename` / `set-terms` | Manage accounts. |
| `site add` / `list` / `show` / `set-window` | Manage serviced locations. |
| `asset add` / `list` / `show` / `meter` / `status` / `history` | Manage equipment, and read what has been done to one machine. |
| `contract add` / `cover` / `sla-set` / `activate` / `suspend` / `resume` / `renew` / `expire` / `cancel` / `periods` | Manage the agreements that pay for the work. |
| `workorder open` / `schedule` / `start` / `hold` / `resume` / `complete` / `reopen` / `follow-up` / `cancel` / `hours` / `value` | Manage the jobs attended at sites. |
| `plan cadence` / `generate` / `calendar` | Plan the preventive visits a contract promises. |
| `technician add` / `skill` / `unskill` / `certify` / `cost-rate` / `status` | Manage the people who do the work. |
| `stock add-part` / `add-location` / `receive` / `issue` / `transfer` / `reserve` / `adjust` / `count` / `reorder` / `valuation` | Manage parts, shelves and moves. |
| `purchase add-supplier` / `raise` / `send` / `receive` / `cancel` / `suggest` | Buy parts: suppliers, orders, and what arrives. |
| `quote raise` / `send` / `accept` / `decline` | Quote work, and turn a yes into a job. |
| `invoice workorder` / `contract` / `from-quote` / `issue` / `pay` / `credit` / `void` / `outstanding` | Raise invoices and record what is paid. |
| `rota assign` / `day` / `week` / `find` / `unassigned` | Book visits onto technicians and read their days. |
| `report` | Eighty-five reports: promises, money (including `report tax`, `report payments` and `report days-to-pay`), stock, people and what falls due. |
| `export` / `import` | Move customers, sites, assets, parts, contracts, invoices and jobs in and out as CSV. |
| `run` | Bill every contract in force for one month, once. |

The full reference, with every option and default, is in
[docs/command-reference.md](docs/command-reference.md).

## Configuration

Fieldmark reads configuration from the environment only:

| Variable | Meaning | Default |
| --- | --- | --- |
| `FIELDMARK_DB` | Database file | `./fieldmark.db` |
| `FIELDMARK_ACTOR` | Operator recorded on every change | none, required for writes |
| `FIELDMARK_LOG_LEVEL` | `debug`, `info`, `warning`, `error` | `info` |
| `FIELDMARK_LOG_JSON` | `1` for one JSON object per log line | `0` |
| `FIELDMARK_TIMEZONE` | The operator's own zone, which decides what day it is for a report window | `UTC` |
| `FIELDMARK_SENTRY_DSN` | Optional crash reporting endpoint | unset |

`.env.example` lists the same names for local use. `requirements.txt` and
`requirements.lock` pin the runtime set; `requirements.txt` is what CI installs.

## Exit statuses

| Status | Meaning |
| --- | --- |
| `0` | The command answered. |
| `1` | The command answered negatively or partially, such as a failed health check. |
| `2` | The input or the environment could not be used: bad value, missing record, unreadable database. |

A failure also carries a stable code (`FM-1100` for a value that breaks a rule,
`FM-1200` for a missing record, `FM-1300` for a conflict, `FM-3000` for the
environment), so scripts never have to match on prose.

## Development

```bash
python3 -m pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
mypy
```

The project keeps a single version in `src/fieldmark/version.py`, an
append-only schema in `src/fieldmark/db/schema.py`, and a changelog that never
repeats a released entry.

## Security

The database is created readable by its owner only, every mutation is audited,
and nothing leaves the machine unless `FIELDMARK_SENTRY_DSN` is set. The full
model, including what it does *not* claim, is in [SECURITY.md](SECURITY.md).

## How the records fit together

```
customer ──< site ──< asset
    │          │        │
    │          └────────┴──< work order ──< labour entry
    │                            │
    ├──< service contract ───────┤
    │        │  └─< SLA terms    └──< part reservation ──> stock move
    │        └─< covered asset
    └──< invoice ──< invoice line
             └──< payment
```

A work order names the site it is attended at and, optionally, the asset that
failed and the contract that covers it. When a contract is named, the response
and resolution promises are taken from that contract's terms for the job's
priority, and measured in the site's own attendance hours. Parts are reserved
against the job before they are fitted, so the same part cannot be promised to
two jobs. An invoice is then built from the hours and the parts that were
actually issued, never typed in by hand.

## A day of work

1. `fieldmark workorder open` when the phone rings, with the site and the asset.
2. `fieldmark workorder schedule` or `fieldmark workorder start` when a
   technician goes, then `fieldmark workorder hours` for the time on site.
3. `fieldmark stock reserve` before leaving the store, `fieldmark stock issue`
   once the part is fitted.
4. `fieldmark workorder complete` with a note saying what was done.
5. `fieldmark invoice workorder` at month end, `fieldmark invoice issue`, and
   `fieldmark invoice pay` as money arrives.
6. `fieldmark healthcheck` and `fieldmark metrics` when something looks wrong.

## Troubleshooting

| What you see | What it means | What to do |
| --- | --- | --- |
| `FM-3000` with `field actor` | A write was attempted with no operator. | Pass `--actor` or set `FIELDMARK_ACTOR`. |
| `FM-3000` mentioning `fieldmark init` | The database has no schema yet. | Run `fieldmark init`. |
| `FM-1200` | A record named on the command line does not exist. | Check the code with the matching `list` command. |
| `FM-1300` about a closed job or contract | The record is cancelled, expired or already invoiced. | Read its `show` output before changing it. |
| `FM-1100` | A value breaks a documented rule; the message names the field. | Correct the value; nothing was written. |
| `healthcheck` says `degraded` | The database is missing, inconsistent or read-only. | Restore from a backup before writing anything. |

## What is not built yet

Fieldmark is honest about its edges. Sending notifications to customers and a
web interface are not built. The records they need exist; the commands do not.

## Getting help

Read [docs/command-reference.md](docs/command-reference.md) for every option,
[docs/runbook.md](docs/runbook.md) for operating the thing, and
[docs/architecture.md](docs/architecture.md) for how it is put together. The
[changelog](CHANGELOG.md) says what changed and when.

## Contributing

The short version: fork, run `uv sync --extra dev`, then `uv run pytest -q`
before you open a pull request. Ruff owns formatting, pylint runs beside it on
errors and warnings, mypy is strict, and the duplication gate in CI is expected
to fail until the codebase earns a lower ceiling. [CONTRIBUTING.md](CONTRIBUTING.md)
has the long version, including how migrations are written and what a report
module is expected to look like.

## Licence

MIT. See [LICENSE](LICENSE).
