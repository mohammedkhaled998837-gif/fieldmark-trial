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

## Correcting a sent job

After the quick start, record the visit and fit two fans. Replace RESERVATION
with the ID printed by `stock reserve`, and HOURS with the time entry ID
shown by `workorder entries`. Set the operator with `FIELDMARK_ACTOR`.

```bash
fieldmark technician add --code TT --name Crew
fieldmark stock add-location --code WH --name Warehouse --kind warehouse
fieldmark stock add-part --sku FAN --name Fan --category motor --cost 20 --price 50
fieldmark stock receive --part FAN --location WH --quantity 20
fieldmark workorder open --customer ACME-NORTH --site HQ --code JJ --kind corrective --priority normal --summary Fan
fieldmark workorder start JJ
fieldmark workorder hours JJ --technician TT --from 2026-01-12T08:00:00Z --to 2026-01-12T10:00:00Z --rate 85
fieldmark stock reserve --work-order JJ --part FAN --location WH --quantity 2
fieldmark stock issue RESERVATION
fieldmark workorder complete JJ --note done
fieldmark report unbilled
fieldmark invoice workorder JJ --number IJJ --tax-rate 19
fieldmark invoice issue IJJ
fieldmark workorder entries JJ
fieldmark workorder correct-hours JJ HOURS --to 2026-01-12T11:00:00Z --reason overtime
fieldmark workorder correct-part JJ RESERVATION --quantity 1 --reason "one fan returned"
fieldmark invoice show IJJ
```

Two hours at 85.00 and two fans at 50.00 give 270.00 before tax. The original
bill stays at 321.30 including 51.30 tax. The third hour adds 85.00 plus
16.15 today. Returning one fan then subtracts 50.00 plus 9.50 and puts one
back on the shelf. The adjusted total is 362.95. If the original was paid,
41.65 is due. A reduction below the amount paid leaves the excess held for
the customer. Use `invoice refund` when the money goes back.

For a duplicate unpaid bill use `fieldmark invoice void IJJ --reason duplicate`.
The job can then be billed under a new number. Use `fieldmark init` to upgrade
an older database and `fieldmark report statement --customer ACME-NORTH --until 2026-01-31`
to read the account at January close.

## Taking back a mistaken payment

If the office entered a receipt on IJJ by mistake, find the payment entry ID
in the RECEIVED table. Replace ENTRY below with that ID.

```bash
fieldmark invoice show IJJ
fieldmark invoice reverse IJJ ENTRY --reason "receipt entered against the wrong bill"
fieldmark invoice outstanding IJJ
```

The original entry stays visible. A mistaken 100.00 receipt reversed today
reduces today's receipts by 100.00. Earlier statements keep the receipt.
Use the same command with a refund entry ID for a mistaken refund.
When money actually goes back to the customer, record an `invoice refund`.
A corrected receipt can reuse the reference on or after the reversal day.
If a bank transfer pays two bills, record each share on its own bill.
Repeat the bank reference and add `--separate` on the second bill. Two
credits on one bill with the same day, gross amount and reason also need
`--separate` on the second, even with different note numbers.

## One job, one bill

Choose `invoice from-quote` for the agreed price or `invoice workorder` for
actual hours and parts. A draft reserves both routes. Use `invoice void`
to withdraw it before switching routes. After issue, correcting entries
on a quoted job changes stock and job costs while the agreed price stays
fixed. Open extra work with `fieldmark workorder follow-up QJ --code EXTRA`.

A contract covers named equipment. A job opened with only the contract
carries the full charge. Check the warning at opening, completion and in
`report unbilled`. Before billing, use
`fieldmark workorder set-asset QJ --asset CH-01` to attach the right machine.

## What leaves the shelf

Fieldmark uses moving average cost for each part at each location.
For example, 21 fans at 20.00 and ten at 30.00 cost 720.00. Fitting 28
takes 650.32, leaving three worth 69.68. The last issue takes every
remaining cent. Transfers carry that same value. A corrected fitting
returns the latest units first at their issue cost. A stock count uses
the current average, or catalogue cost for a gain on an empty shelf.

Use `fieldmark stock receipts --part FAN --location WH` to find a receipt.
Replace ENTRY in `fieldmark stock correct-receipt ENTRY --cost 30 --reason "delivery note"`.
Give the corrected total with `--quantity` if needed. Only the difference
posts today. A correction cannot leave a negative balance, remove promised
stock or leave money on an empty shelf. Purchase orders keep their original
terms. On upgrade, `fieldmark init` keeps the recorded values of past moves.
If an old empty shelf still carries money, the upgrade lists that residue
separately in `report stock-moves` as `opening_balance` on the upgrade day.
The next delivery starts at its own cost.

## Ending cover early

Read the bill numbers and amounts printed by `contract cancel`. Void a
draft extending past the final day, then draft just the days served.
For a sent bill, use the suggested gross credit after checking the number
and amount. A paid year of 1,200.00 covering April 2027 through March 2028
ends on 30 June after 91 of 366 days. That earns 298.36. The remaining
901.64 before tax stays in `report earned` as money ahead until credited.
A credit releases excess cash for refund. Use `invoice refund` when it
actually goes back.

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
| `workorder open` / `set-asset` / `schedule` / `start` / `hold` / `resume` / `complete` / `reopen` / `follow-up` / `cancel` / `hours` / `value` | Manage the jobs attended at sites. |
| `plan cadence` / `generate` / `calendar` | Plan the preventive visits a contract promises. |
| `technician add` / `skill` / `unskill` / `certify` / `cost-rate` / `status` | Manage the people who do the work. |
| `stock add-part` / `add-location` / `receive` / `receipts` / `correct-receipt` / `issue` / `transfer` / `reserve` / `adjust` / `count` / `reorder` / `valuation` | Manage parts, shelves and moves. |
| `purchase add-supplier` / `raise` / `send` / `receive` / `cancel` / `suggest` | Buy parts: suppliers, orders, and what arrives. |
| `quote raise` / `send` / `accept` / `decline` | Quote work, and turn a yes into a job. |
| `invoice workorder` / `contract` / `from-quote` / `issue` / `pay` / `refund` / `reverse` / `credit` / `reverse-credit` / `void` / `outstanding` | Raise invoices and record what is paid. |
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
| `FM-3000` mentioning `fieldmark init` | The database is new or its schema needs upgrading. | Run `fieldmark init`. |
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
