# Architecture

Fieldmark is a command-line program over one SQLite database. It is small on
purpose: a maintenance contractor needs to run it on a laptop or a single small
server, hand a copy to an accountant, and still be able to open the records with
any SQLite tool.

## Layers

```
cli/        parse options, call one domain operation, format the result
domain/     rules: what a record may be, and which states may follow which
db/         schema, migrations, the write choke point, backups, inspection
```

The dependencies point one way. `cli` knows about `domain`; `domain` knows
about `db`; `db` knows about SQLite. Nothing in `domain` imports `sqlite3`: a
row is read through the `Row` interface in `db/rows.py`, which converts values
on the way out. A guard test fails if a module outside `db/` reaches for the
driver.

## Module map

| Module | Responsibility |
| --- | --- |
| `errors.py` | The typed failures, their codes and their exit statuses. |
| `money.py` | Integer cents, basis points, exact splitting. |
| `clock.py` | The injected clock, and the one way instants are written down. |
| `ids.py` | Sortable identifiers with a type prefix. |
| `config.py` | Settings read from the environment at the boundary. |
| `telemetry.py` | Structured logging, process metrics, opt-in error reporting. |
| `db/schema.py` | The append-only migrations. |
| `db/migrations.py` | Applying them, checking contiguity, refusing a newer file. |
| `db/connection.py` | Opening the file with the pragmas the program needs. |
| `db/store.py` | Transactions, savepoints, the audit entry, the only write path. |
| `db/inspect.py` | Read-only reporting for the health check. |
| `db/backup.py` | Consistent copies through the engine's own backup call. |
| `domain/customers.py` | Accounts and their payment terms. |
| `domain/sites.py` | Serviced locations, zones and attendance windows. |
| `domain/assets.py` | Equipment, identity and the service-state machine. |
| `domain/contract_edits.py` | The changes a live contract takes: its SLA promises, its price re-based from a day, and the periods that follow. |
| `domain/contracts.py` | Drafting, reading and pricing a contract. |
| `domain/contract_coverage.py` | Which equipment a contract covers. |
| `domain/contract_lifecycle.py` | Draft, active, suspended, cancelled, expired. |
| `domain/contract_terms.py` | Period arithmetic, proration, annualised value. |
| `domain/technicians.py` | People, their skills and their certificates. |
| `domain/workorders.py` | Opening a job and reading it back. |
| `domain/workorder_labour.py` | Hours on a job, and what they are worth. |
| `domain/workorder_lifecycle.py` | The seven states, and the promise outcome. |
| `domain/workorder_clock.py` | Attendance-time arithmetic behind a promise. |
| `domain/inventory.py` | Parts, shelves and the moves between them. |
| `domain/technicians_certificates.py` | The certificates a technician holds: recording one, refusing an expiry before its issue, and reading what is valid on a day. |
| `domain/inventory_catalogue.py` | The catalogue and the shelves: adding a part, opening a shelf or a van, and retiring a part for good. |
| `domain/inventory_reservations.py` | What a job has been promised off a shelf or a van, and issuing or releasing it. |
| `domain/billing.py` | Invoices, their lines, and the contract fee a period earns. |
| `domain/billing_payments.py` | The money moves on an invoice: a payment in, a refund out. |
| `domain/reporting/plan.py` | Planned maintenance against what the contract promised. `plan_by_band` folds the same rows into the adherence bands the report and the CSV writer both read. |
| `domain/reporting/payments.py` | The money received, with the invoice it settled. `payments_by_month` gathers the same rows under the month they arrived. |
| `domain/reporting/renewals.py` | Contracts ending inside the window, with the room left to act. `renewals_by_month` gathers the same rows under the month they end in. |
| `domain/reporting/certificates.py` | The certificates running out and who holds them. `certificates_by_month` gathers the same rows under the month they end. |
| `domain/reporting/refunds.py` | The money handed back, in a window and per customer. `refunds_by_method` gathers the same rows under the way the money left. |
| `domain/reporting/revenue.py` | What the book billed and collected, month by month, and what each month earned against its bill. `revenue_by_customer` gathers the same window under the account the billing came from, so the book that is carried by two names can be seen to be carried by two names. |
| `domain/reporting/cash.py` | Money in, money out and what the month kept, and the same figures under the way the money moved. `cash_by_month_and_method` reads both at once, so a method that carries one month and empties the next is visible. |
| `domain/reporting/tax.py` | Tax charged and tax handed back, quarter by quarter, and the same filing read one rate at a time. `tax_by_rate` charges each line at the rate written on it and spreads a credit note across the rates of the invoice it corrects, so a multi-rate book files each rate without losing a penny between them. |
| `domain/reporting/outlook.py` | What the next days already promise in and out, day by day. `outlook_by_party` gathers the same lines under the party on the other side, which is the list of conversations the week is made of. |
| `domain/reporting/job_mix.py` | What each kind of job at each priority leaves, costed through `job_cost`. `job_mix_by_customer` gathers the same closed jobs under the account that paid for them, and `job_mix_by_priority` under the promise each carried, so what pays, who pays for it and which promise earns can all be seen. |
| `domain/reporting/crew.py` | Labour booked per technician in the window, from the entries written afterwards rather than the rota. `crew_by_band` gathers the team by the share of its hours that could be billed, which is the question a total of hours cannot answer. |
| `domain/reporting/dispatch.py` | One morning's board: the room each technician has left, and the jobs nobody has taken. `waiting_by_priority` counts the same waiting list under the promise each job carries, worst level first, and `capacity_by_skill` gathers the day's room under the skill it takes to use it. |
| `domain/reporting/warranty.py` | Equipment whose cover is running out, soonest first. `warranty_by_band` gathers the machines into the stretches of cover left, `warranty_by_customer` gathers them under the account that owns them, `warranty_by_site` under the place they stand, `warranty_by_category` by the kind of equipment, which is the replacement plan, and `warranty_by_month` by the month the cover ends, which is the budget. |
| `domain/reporting/contract_cover.py` | Each live contract's estate, and how much of it the window's work reached. `coverage_by_customer` gathers the same contracts under the account that bought them, and `coverage_by_band` by how much of the estate the work reached, which is how much of the book is being billed without being walked. |
| `domain/reporting/contract_visits.py` | What each visit under a contract earns and costs, read off `profit_by_contract` and the visits closed under it. A contract's yearly margin says nothing about the fee it pays per visit, which is the number a renewal argues about. |
| `domain/reporting/part_margin.py` | What each part earned on the jobs it was issued to, from the shelf traffic and the parts money those jobs were billed. A job's parts line is split across its parts in proportion to their cost, the way `job_margin` splits a job across its hands. |
| `domain/reporting/asset_cost.py` | What each machine billed and what it cost to keep, added up from `job_cost` over the jobs booked against it. A machine with no job in the window is left out, so the page reads as the replacement plan rather than an inventory. |
| `domain/reporting/callback_cost.py` | What the return visits cost, account by account, costed through `job_cost`. The callback page counts them and the machine page names them; this is the money they took out of the margin. |
| `domain/reporting/quote_margin.py` | What the accepted quotes left once their jobs were done, priced against `job_cost`. A quote that never opened a job is left out, so the page reads as price quality rather than a pipeline. |
| `domain/reporting/warranty_cost.py` | What the work done under a machine's warranty cost, account by account, costed through `job_cost`. The warranty page says what is covered; this says what the cover has been taking out of the margin. |
| `domain/reporting/visit_gap.py` | How long each contract went between visits, read off the days its jobs closed, with the quiet run to the window's last day. The cover page measures reach and the plan page measures promises; this is the spacing a customer feels. |
| `domain/reporting/contract_parts.py` | What the parts fitted under each contract cost, what they billed at, and the markup kept. |
| `domain/reporting/contract_margin.py` | What each contract billed, what its labour and parts cost, and the margin left. |
| `domain/reporting/contract_unbilled.py` | The contract fee served and not yet billed, priced period by period off the contract's own price and prorated the way the bill prorates. The job half of the same question lives in the unbilled report. |
| `domain/reporting/technician_cost.py` | What booked hours cost at each technician's own cost rate, against the value of the billable ones. Only labour entries count, because the rota is a promise and the entry is what was spent. |
| `domain/reporting/renewal_value.py` | What each contract ending soon billed over the last twelve months, split between its own fee and the work on top. Read from the bills that stand, so a void bill cannot inflate what a renewal is worth. |
| `domain/reporting/capacity.py` | The room each technician had in the window, at their own daily capacity over the working days, against the hours booked into it. The crew page counts hours and the scorecard shares them; this says how much of the paid-for time was filled. |
| `domain/reporting/part_failures.py` | Parts issued more than once to the same machine, with what they cost. Only issues to a job that names a machine count, so the page reads as equipment trouble rather than shelf traffic. |
| `domain/reporting/cover_value.py` | What each live contract earns per machine it covers, the fee spread over a year by its billing cadence. The cover page measures reach and the margin page measures work; this prices the promise. |
| `domain/reporting/technician_parts.py` | What the parts on each technician's jobs cost, attributed to the technician who booked the most hours on the job. The allocation is stated on the page, because a figure split by a rule is only as good as the rule. |
| `domain/reporting/quote_speed.py` | How long each account takes to answer a quote, read from the day it was raised to the day it stopped being open. Only decided quotes count, so the page measures the answer rather than the silence. |
| `domain/reporting/renewals.py` | Contracts ending inside the window, with the room left to act. `renewals_by_month` gathers them under the month they end in, `renewals_by_notice` gathers them by the notice still to be given, which is the half of the decision the end date hides, and `renewals_by_customer` under the account that has to say yes. |
| `domain/reporting/refunds.py` | The money handed back, in a window and per customer. `refunds_by_method` gathers it under the way the money left, and `refunds_by_month` under the month it went out, which is the only view that says whether it is happening more than it used to. |
| `domain/reporting/credit_notes.py` | The credit notes raised, with the tax each hands back. `credits_by_month` gathers them under the month they were issued, and `credits_by_band` by how much each one took off, which separates a rounding habit from a quote that was wrong. |
| `domain/reporting/payments.py` | The money received, with the invoice it settled. `payments_by_month` gathers the same rows under the month they arrived, and `payments_by_method` under the way they arrived, which is the share of the till a bank asks for. |
| `domain/reporting/quote_age.py` | The quotes still open, and how long each has waited. `open_quotes_by_customer` gathers them under the account that has not answered, and `open_quotes_by_age_band` by the stretch of waiting, which is where the indecision shows. |
| `domain/reporting/certificates.py` | The certificates running out and who holds them. `certificates_by_month` gathers them under the month they end, `certificates_by_band` by the cover left, which is the part of the rota at risk today, and `certificates_by_name` by the permission granted, which is how a training booking is made. |
| `domain/reporting/callbacks.py` | The machines that needed a return visit, and the accounts whose work came back. `callbacks_by_band` gathers the machines by the share of their jobs that returned, which is the difference between a bad machine and a bad habit, and `callbacks_by_site` under the place they happened, which is the visit worth arranging. |
| `domain/reporting/plan.py` | Planned maintenance against what the contract promised. `plan_by_band` folds the same rows into the adherence bands the report and the CSV writer both read, and `plan_by_customer` gathers them under the account that signed. |
| `domain/reporting/revisions.py` | Quotes that replaced an earlier version, and what the second round did to the price. `revisions_by_status` gathers them under the state the new version sits in, and `revisions_by_band` by how far the money moved. |
| `domain/reporting/money.py` | The money rules the reports read: job costing, the aged buckets, and the jobs that cost more in parts than they billed. `losses_by_band` gathers those jobs by how much of the bill went, which is the difference between a disaster and a habit. |
| `domain/reporting/job_margin.py` | What the closed work billed against what it cost, shared across the people who booked time on it. `job_margin_by_band` gathers those people by the margin their work kept, which is the difference between one thin technician and a thin book. |
| `domain/reporting/reorder.py` | The buying list: what to order, how much, and what it costs. `reorder_by_band` gathers it by how long the shelf lasts, which is the difference between a week of emergencies and a month of replenishment. |
| `domain/reporting/coverage.py` | The machines in service with no live contract behind them. `uncovered_by_criticality` gathers them by what a failure would cost, and `uncovered_by_site` under the place they stand, which is how a quote gets written. |
| `domain/reporting/stock_moves.py` | What crossed the shelves and why. `stock_moves_by_location` reads the same traffic under the shelf or van it happened on, and `stock_moves_by_part` under the part that moved, which is the list a buyer negotiates from. |
| `domain/reporting/backlog.py` | The open book in age bands, oldest first inside a band. `backlog_by_priority` gathers it under the promise each job carries, and `backlog_by_status` under the state it is sitting in, which is whose turn it is. |
| `domain/reporting/prices.py` | What a part cost on its first and its last receipt, which is how a supplier's price rise reaches the book. `prices_by_supplier` gathers the same movements under the supplier who charged them, which is the version a buyer can negotiate from. |
| `domain/reporting/accounts.py` | One line per customer: contracts, open work, billing and unpaid money. `accounts_by_debt_age` gathers them by how late the oldest unpaid invoice is, and `accounts_by_owed_band` by how much they owe, which is the size of the problem. |
| `domain/reporting/pricing.py` | What a part costs against what it sells for. `price_list_by_band` folds the rows into the margin bands the report and the CSV writer read, and `price_list_by_supplier` gathers them under the supplier the part came from, which is a buying decision rather than a price to fix. |
| `domain/reporting/given_away.py` | Time that was worked and never billed, priced at the rate it was booked at. `given_away_by_band` gathers the technicians by the share they gave, and `given_away_by_customer` under the account the time served, which is a pricing question rather than a discipline one. |
| `domain/billing_contract.py` | Billing a contract period at the price that stood for it, and refusing to bill one twice. |
| `domain/billing_reads.py` | The money rules: what counts as owed, what was settled by a day, which statuses are money, when a void invoice is out of the book, and the status a balance says. Every report reads these rather than writing the arithmetic again. |
| `domain/credits.py` | Credit notes, including the ones entered in error and taken back out. |
| `domain/checks.py` | The faults a book can carry, money ones included. |
| `domain/sql.py` | Filling a query's marker from a rule written in one place. |
| `domain/reporting/suppliers.py` | What the buying side cost: spend per supplier, and the orders that have not arrived. `orders_by_supplier` gathers the orders still open under the supplier who owes them, and `orders_by_band` by how late they are, which is whether the buying is broken or the month was unlucky. `lead_times_by_band` gathers the delivery record into the bands of slippage. |
| `domain/reporting/prices.py` | What a part cost on its first and its last receipt, which is how a supplier's price rise reaches the book. |
| `domain/reporting/quote_win.py` | What came of the quotes raised for each account. `quote_wins_by_band` gathers the same rows into the bands of win rate. |
| `domain/reporting/turnover.py` | What the work took out of the store and what is left. `turnover_by_band` gathers the same rows into the bands of cover. |
| `domain/reporting/coverage_gaps.py` | Contract periods that came due and were never billed. `gaps_by_customer` gathers the same rows under the account. |
| `domain/reporting/technician_days.py` | Days worked and what each carried. `days_by_band` gathers the same rows into the bands of how full a day was. |
| `domain/reporting/shrinkage.py` | The stock that went missing, with the reason recorded on it. The same module reads the adjustments by part, and `variance_by_location` gathers them under the place the count happened, `variance_by_part` under the part that kept coming out wrong, and `write_offs_by_location` under the place the stock went missing. |
| `domain/reporting/warranty.py` | Equipment whose cover is running out. `warranty_by_band` gathers the same machines into the stretches of cover left. |
| `domain/reporting/shrinkage.py` also carries `write_offs_by_reason`, which gathers the losses under the reason written on them. |
| `domain/reporting/shrinkage.py` also carries `write_offs_by_part`, which gathers the losses under the part that kept disappearing, with the places it went from. |
| `domain/reporting/shrinkage.py` also carries `write_offs_by_month`, which gathers the losses under the month they were written off. |
| `domain/reporting/variance.py` also carries `variance_by_reason`, which reads the adjustments under the note the counter wrote on them, for the reason page of the variance report. |
| `domain/reporting/variance.py` also carries `variance_by_month`, which gathers the adjustments under the month the count happened. |
| `domain/reporting/given_away.py` also carries `given_away_by_month`, which gathers the unbilled time under the month it was worked. |
| `domain/reporting/supplier_score.py` also carries `supplier_scores_by_month`, which gathers the buying under the month it was ordered. |
| `domain/reporting/fixes.py` also carries `fixes_by_month`, which gathers the closures under the month the job was closed with the share that held. |
| `domain/reporting/technician_days.py` also carries `days_by_month`, which gathers the working days under the month they fell in. |
| `domain/reporting/outlook.py` also carries `outlook_by_month`, which gathers the promised money under the month it falls in. |
| `domain/reporting/promises.py` also carries `promises_by_customer`, which gathers the resolution promises under the account they were made to. |
| `domain/reporting/response.py` also carries `response_by_customer`, which gathers the answering speed under the account that rang. |
| `domain/reporting/callbacks.py` also carries `callbacks_by_month`, which gathers the return visits under the month the job came in. |
| `domain/reporting/retention.py` also carries `retention_by_month`, which gathers the accounts under the month they last bought in. |
| `domain/reporting/job_mix.py` also carries `job_mix_by_month`, which gathers the closed work under the month it closed. |
| `domain/reporting/prices.py` also carries `prices_by_month`, which gathers the receipts under the month they arrived with what a piece cost. |
| `domain/reporting/quote_age.py` also carries `open_quotes_by_month`, which gathers the open pipeline under the month it was priced. |
| `domain/reporting/stock_turns.py` also carries `turns_by_month`, which gathers what the work consumed under the month it consumed it. |
| `domain/reporting/cash.py` also carries `cash_by_customer`, which gathers the money that moved under the account it moved for. |
| `domain/reporting/scorecard.py` also carries `scorecards_by_month`, which reads the same hours and closures month by month. |
| `domain/reporting/reliability.py` also carries `trouble_by_month`, which gathers the corrective work under the month it was reported. |
| `domain/reporting/contract_cover.py` also carries `coverage_by_month`, which gathers the visits under the month the work closed. |
| `domain/reporting/parts_per_job.py` also carries `parts_by_customer`, which gathers the parts-heavy work under the account that paid for it. |
| `domain/reporting/payments.py` also carries `payments_by_band`, which gathers the receipts by the size of each one. |
| `domain/reporting/dso.py` | How long the money took to arrive: days from an invoice going out to its last payment landing, weighted by what each invoice was worth, per account. |
| `domain/reporting/api_*.py` | The reporting package's public names, gathered by subject so the package `__init__` stays a single import. |
| `domain/reporting/lead_times.py` | How long each supplier takes from order to receipt, which orders ran late and how the lead time moved month by month. |
| `domain/reporting/reservations.py` | The parts still reserved for jobs that have not issued them, with the age of the hold and what it costs. |
| `domain/reporting/first_time_fix.py` | First-time-fix rate per technician: the jobs they closed that were never attended again. |
| `domain/reporting/billing_lag.py` | How long a closed job waited for the invoice that billed it, month by month. |
| `domain/reporting/crew.py` also carries `crew_by_skill`, which gathers the booked labour under the skill it takes to do the work. |
| `cli/report/service/jobs.py` carries `_late_by_month`, which gathers the overdue money under the month it was due, beside the band and account views of the same rows. |
| `cli/report/books/labour.py` | The labour pages of `report`: the crew page and the time given away, each with its band view. |
| `domain/reporting/crew.py` also carries `crew_by_month`, which gathers the same hours under the month they were booked. |
| `domain/reporting/unbilled.py` also carries `unbilled_by_month`, which gathers the missing bills under the month the work closed. |
| `cli/report/books/buying.py` | The buying pages of `report`: what each supplier cost, how long they took, and what is still on order. |
| `domain/reporting/suppliers.py` also carries `lead_times_by_month`, which gathers the deliveries under the month they arrived with the share that came inside the promise. |
| `domain/reporting/profit.py` also carries `margins_by_customer`, which gathers the contract margins under the account that holds them. |
| `domain/reporting/stock_moves.py` also carries `stock_moves_by_month`, which gathers the traffic under the month it crossed the shelves. |
| `cli/report/books/stock.py` | The stock pages of `report`: valuation, turnover, turns, cover, reorder, prices and the moves ledger. |
| `domain/reporting/stock_moves.py` | What crossed the shelves in the window. `stock_moves_by_location` reads the same moves under the place they crossed, for the report and the CSV writer both. |
| `domain/reporting/stock_turns.py` | The consumed value against the held value, annualised, family by family. |
| `domain/reporting/coverage.py` | Equipment carrying no live contract. `uncovered_by_criticality` gathers the same machines by how much a failure would hurt. |
| `domain/reporting/revisions.py` | Quotes that replaced an earlier version. `revisions_by_status` gathers the same rows under the state the new version is in. |
| `domain/reporting/parts_per_job.py` | What the parts cost against what the job billed. `markup_by_band` gathers the same rows into the bands of markup. |
| `domain/reporting/supplier_score.py` | What a supplier costs and whether it keeps its days. `supplier_scores_by_band` gathers the same rows into the bands of on-time delivery. |
| `domain/reporting/prices.py` | What each part cost on its first and last receipt. `prices_by_band` gathers the same rows into the bands of movement. |
| `domain/reporting/cover.py` | The day each part's shelf runs out, at the rate the window's work consumed it. |
| `domain/reporting/reorder.py` | The buying list: the quantity worth ordering against the supplier's lead time and a target. |
| `domain/reporting/pricing.py` | Every part's cost against its price, worst margin first. |
| `domain/reporting/backlog.py` | The open book in age bands. `backlog_by_priority` reads the same jobs under the priority each carries. |
| `domain/reporting/suppliers.py` also carries `spend_by_band`, which gathers the buying under the bands of what is still owed. |
| `domain/reporting/response.py` | How fast each priority was answered. `response_by_band` gathers the same rows into the bands of missed promises. |
| `domain/reporting/promises.py` | Resolution promises kept, missed and at risk. `promises_by_band` gathers the same rows into the bands of promises kept. |
| `cli/report/service/jobs.py` | The overdue list and its two groupings: by account, and by age. |
| `cli/report/service/contract_money.py` | The money pages of one agreement: the fee served and unbilled, the contract margin, the parts under it, the visits and the gaps between them. |
| `cli/report/certificates.py` | The certificate pages of `report`: what runs out next, and who holds what, each with a band view. |
| `domain/reporting/scorecard.py` | The hours and the closing record on one line per technician. |
| `domain/reporting/fixes.py` | Closed jobs that came back. `fixes_by_band` gathers the same rows into the bands of work that held. |
| `domain/reporting/given_away.py` | Time worked and never billed. `given_away_by_band` gathers the same rows into the bands of time given away. |
| `domain/reporting/stock_turns.py` | How often the work consumes each family. `turns_by_band` gathers the same rows into the bands of turning. |
| `domain/reporting/given_away.py` | Unbillable time priced at the rate it was booked at. |
| `domain/reporting/job_margin.py` | A job's money shared across the technicians who booked time on it. |
| `domain/reporting/money.py` | The money rules and the figures built on them, including `losses_by_customer`, which gathers the losing jobs under the account. |
| `domain/reporting/unbilled.py` | Closed jobs no live invoice covers, with what the hours and parts were worth. |
| `domain/reporting/outlook.py` | Money due in and orders already placed, day by day. |
| `domain/reporting/parts_per_job.py` | What the parts on each closed job cost, what was charged for them, and their share of the bill. |
| `domain/reporting/job_mix.py` | Closed work costed by kind and priority. |
| `domain/reporting/quote_win.py` | What each customer did with the prices they were given. |
| `domain/reporting/quote_age.py` | The quotes still waiting, and how long they have waited. |
| `domain/reporting/contract_cover.py` | How much of each contract's estate the work actually reached. |
| `domain/reporting/technician_days.py` | The days each technician worked, and what each day carried. |
| `domain/reporting/supplier_score.py` | Money and delivery record of each supplier on one line. |
| `domain/reporting/turnover.py` | What the work consumed, what is still on the shelf, and the cover the rate implies. |
| `domain/reporting/callbacks.py` | Return visits: the work that had to be done twice. `callbacks_by_customer` reads the same visits under the account that paid, for the report and the CSV writer both. |
| `domain/reporting/accounts.py` | One line per customer: contracts, open work, what was billed and what is still owed. `accounts_by_debt_age` folds the same rows into the bands of lateness. |
| `domain/reporting/retention.py` | Which accounts stopped buying, and what they used to be worth. `retention_by_state` folds the same rows into the states, so the CLI and the CSV writer read one count instead of two. |
| `domain/reporting/coverage_gaps.py` | Contract periods that came due and were never billed, read against the periods a live invoice took. |
| `domain/reporting/` | The reports: one module per question, all of them reading the rules above. |
| `cli/*.py` | One module per command group. |
| `cli/output.py` | The two output modes: an aligned table, or one JSON document per command, written once the command is done. |

## Data model

```
customers ──< sites ──< assets
     │                        │
     ├──< service_contracts ──┤
     │         │              │
     │         ├──< contract_assets
     │         └──< contract_sla_terms
     │
     └────────────────────────> audit_log (entity, entity_id)
```

- **customers** hold a unique upper-case code, the payment terms and an optional
  billing address.
- **sites** belong to exactly one customer and carry the IANA zone plus the
  hours a technician may attend. The pair (customer, code) is unique.
- **assets** belong to one site. The tag is unique within the site, and the
  triple (manufacturer, model, serial number) is unique across the database
  when all three are present.
- **service_contracts** belong to a customer, carry the coverage kind, the
  billing cadence and the period price, and move through draft, active,
  suspended, cancelled and expired.
- **contract_assets** records which equipment a contract covers, and from when.
  Only equipment at the customer's own sites may be covered.
- **contract_sla_terms** holds one promise per priority: how long to respond,
  and how long to resolve. A resolution can never be promised sooner than the
  response.
- **audit_log** holds one row per change: the instant, the operator, the action
  name, the record and a JSON detail of what was replaced.

Money is stored as integer minor units. There is no floating point anywhere in
the money path, and a value with a fraction of a cent is refused rather than
rounded.

## Transactions

`Store.transaction()` opens `BEGIN IMMEDIATE` at the outermost level, so a
check-then-write rule cannot interleave with another process. A nested call
becomes a savepoint, which lets a caller wrap a batch and still roll back a
single failing row. Every mutation writes its audit entry inside the same
transaction, so a record and its history can never disagree.

## Errors and exit statuses

Every expected failure is a `FieldmarkError` subclass with a stable code and an
exit status: `0` answered, `1` answered negatively or partially, `2` unusable
input or environment. The CLI decides the process status in one place, in
`cli/main.py`, from the class of the error rather than from its text.

## Extension points

Adding a command means adding a domain operation and a thin command that calls
it. Adding a field means appending a migration, then reading it through `Row`.
Neither requires touching the store, the error contract or the output format.
