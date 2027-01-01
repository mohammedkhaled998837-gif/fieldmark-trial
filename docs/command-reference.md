# Command reference

Every command takes the global options below, prints text unless `--json` is
given, and exits with the status described at the end of this page.

## Global options

| Option | Meaning |
| --- | --- |
| `--db PATH` | Database file to operate on. Overrides `FIELDMARK_DB`. |
| `--actor NAME` | Operator recorded on every change. Overrides `FIELDMARK_ACTOR`. |
| `--json` | Print one JSON document instead of text. |
| `--log-level LEVEL` | `debug`, `info`, `warning` or `error`. |
| `--force` | Let a command replace a file that is already there, such as an export written twice. |
| `--version` | Print the version and exit. |

A command answers once. When JSON is asked for, a report that lists rows and
then totals them puts both in one document: the rows under `data`, the figures
under `totals`, and the sentence it would have printed under the table as
`summary`. A figure in `totals` is a number a script can use; `summary` is the
same sentence a person reads, so the two never disagree.

## Dates and corrections

Write a date as YYYY-MM-DD. Both ends of a reporting window are inclusive.
Use `--since` for the first day and `--until` for the closing day.
The first day overrides the day or month count where offered. A month
count ends in the month containing that day. Hours, stock and money movements
cannot be posted for future days. Plans, terms and price schedules can.

Run `fieldmark init` on an older book before opening it. Check any warning
about an unknown event day against the original paperwork. A draft blocks
correction until withdrawn. After issue, `invoice show` keeps the original
bill and shows adjustments and money held separately. Use `invoice refund`
to return excess cash. A charge added today gets the original payment
term measured from today. The original balance keeps its due date.
An issue replacing a withdrawn job, quote or contract slice cannot
precede the withdrawal. A genuine earlier receipt keeps its bank day.

Payments and refunds are checked separately. A reference matches across the
customer's bills. Without a reference the same bill, day, amount and method
match. A different explanation alone does not make another refund.
For a bank transfer split across two bills, use the same reference on both
and add `--separate` on the second. Verify each share first. The flag leaves
the payment and refund limits in place. After reversal, reuse the reference
on or after the reversal day. Reports and CSV files show a reversal as a
negative entry in the original category on its own day. The original stays
on its own date.

For an unbilled job, `report unbilled` uses the same
selling prices, cover and markup as `invoice workorder`, before tax.

## init

`fieldmark init` creates the database if it is absent, applies any pending
migration if it is not, and prints the path and the schema version it is on.

## healthcheck

`fieldmark healthcheck` reads the database without changing it and reports
whether the file exists, whether the engine's integrity check passes, which
schema version it records, whether a write transaction can be taken, and how
many audited events it holds. Exit status `0` means healthy, `1` means one or
more problems were found, which are printed on stderr.

## metrics

`fieldmark metrics` prints the counters and timings gathered by this process in
Prometheus text format.

## backup

`fieldmark backup --to PATH` writes a consistent copy of the database to a new
file, mode `0600`, and never overwrites an existing one.

## verify-backup

`fieldmark verify-backup --from FILE` opens a backup read-only and reports the
engine's integrity result, the schema version it carries, how many tables it
holds and its size. A file that is not a database is refused instead of being
reported as an empty one.

## restore

`fieldmark restore --from FILE --to PATH` verifies a backup and then copies it to
a database path that must not already exist, mode `0600`. Restoring refuses to
overwrite a database, because the common mistake is running it twice.

## check

`fieldmark check [--limit N] [--rule NAME]` looks for records that cannot be right: a closed
job with no labour, an invoice with no lines, an active contract covering
nothing, an active technician with no skill, and a part under its reorder point
with nobody to buy it from. It also checks the money: an invoice settled above
its own total, credit notes above what was billed, one contract period on two
live invoices, a payment or a credit note dated before the invoice it belongs
to, a refund on a void invoice, a closed job that no live invoice billed, and an
invoice more than thirty days old with nothing collected on it, a machine under two live contracts, a contract still active after its last covered day, and a quote marked accepted with no job behind it. It reads the work as
well: one technician booked on two jobs in the same hour, an invoice whose due date is
before the day it went out, and parts fitted to a job that was then cancelled. Those can
only come from a book written before the guards that now refuse them, which is exactly
what a check is for. It names each
record, and exits 1 when it finds any. `--rule` runs one rule on its own, which
is what a person wants after fixing one thing; a name the check does not know is
refused with the list of names.

## find

`fieldmark find QUERY [--limit N]` searches accounts, places, equipment, jobs,
contracts, invoices and quotes for anything whose code, name or summary contains the text, and
prints each match with the kind of record it is. It is the one command that does
not need a code to start from.

## customer

| Command | Purpose |
| --- | --- |
| `customer add --code CODE --name NAME [--email EMAIL] [--terms DAYS] [--tax-exempt] [--notes TEXT]` | Open an account. `--tax-exempt` covers every bill the account gets: the tax rate a contract or a caller asks for never reaches the page. |
| `customer list` | List accounts by code. |
| `customer show REFERENCE` | Show one account by id or code. |
| `customer rename REFERENCE --name NAME` | Change the display name. |
| `customer set-terms REFERENCE --days DAYS` | Change the payment window. |

Codes are upper-cased and must be 2 to 24 characters of letters, digits,
dashes or underscores. `--terms` accepts 0 to 180 days. The billing address must
look like an email address or be left out.

## site

| Command | Purpose |
| --- | --- |
| `site add --customer REF --code CODE --name NAME --timezone ZONE [--address-line1 TEXT] [--address-line2 TEXT] [--city TEXT] [--region TEXT] [--postal-code TEXT] [--country CC] [--opens HH:MM] [--closes HH:MM]` | Add a location. |
| `site list --customer REF` | List one account's locations. |
| `site show --customer REF REFERENCE` | Show one location. |
| `site set-window --customer REF REFERENCE --opens HH:MM --closes HH:MM` | Change the attendance hours. |

The timezone must be an IANA name the system can resolve. The window must open
before it closes. A site code is unique within its account.

## asset

| Command | Purpose |
| --- | --- |
| `asset add --customer REF --site REF --code CODE --name NAME --category CLASS [--manufacturer TEXT] [--model TEXT] [--serial-number TEXT] [--installed-on DATE] [--warranty-until DATE] [--criticality LEVEL]` | Register equipment. |
| `asset list --customer REF --site REF` | List a site's equipment. |
| `asset show --customer REF --site REF REFERENCE` | Show one asset. |
| `asset history --customer REF --site REF REFERENCE [--limit N]` | What has been done to this machine, newest first, including return visits. |
| `asset meter --customer REF --site REF REFERENCE --reading N` | Record a meter reading. |
| `asset status --customer REF --site REF REFERENCE --to STATE` | Change the service state. |

`--criticality` is one of `low`, `normal`, `high` or `critical`. `--to` is one
of `in_service`, `out_of_service` or `retired`; retirement is final. A meter
reading may never be lower than the last one recorded. Manufacturer, model and
serial number together identify a unit across the whole database.

## contract

| Command | Purpose |
| --- | --- |
| `contract add --customer REF --code CODE --name NAME --coverage KIND --cadence CYCLE --price AMOUNT --labour-rate AMOUNT --starts DATE --ends DATE [--tax-rate PERCENT] [--parts-markup PERCENT] [--auto-renew] [--notice-days DAYS]` | Draft a contract. |
| `contract list --customer REF [--status STATUS]` | List an account's contracts. |
| `contract show --customer REF REFERENCE` | Show the current fee, next scheduled fee and first day, and service promises. |
| `contract sla-set --customer REF REFERENCE --priority LEVEL --respond-minutes N --resolve-minutes N` | Set one promise. |
| `contract reprice --customer REF REFERENCE --price AMOUNT --from DATE` | Set the fee from the first day of a billing period. Earlier unbilled periods retain their fee. An overlapping bill blocks a change. |
| `contract cover --customer REF REFERENCE --site REF --asset REF [--from DATE]` | Put equipment under the contract. |
| `contract activate --customer REF REFERENCE` | Put a drafted contract into force. |
| `contract suspend --customer REF REFERENCE --reason TEXT` | Stop attending while the contract stands. |
| `contract resume --customer REF REFERENCE` | Put a suspended contract back into force. |
| `contract cancel --customer REF REFERENCE --reason TEXT` | Bill completed periods first. The cancellation day is the last day served. Check each draft to void and each unused fee to credit in the result. |
| `contract expire --customer REF REFERENCE` | Close a contract that has reached its end date. Earlier service and signed bills remain visible. |
| `contract renew --customer REF REF --code CODE [--starts DATE]` | Draft the next term on the same terms; the new term starts the day after the old one ends. |
| `contract periods --customer REF REFERENCE --from DATE --to DATE` | Show the billing periods in a range. |

`--coverage` is one of `labour_only`, `parts_and_labour` or `comprehensive`.
`--cadence` is one of `monthly`, `quarterly` or `annual`, and periods are
anchored on the start date. A contract runs for at least a month, starts as a
`draft`, and only comes into force once it covers at least one asset of the same
customer. Cancelling and suspending need a reason, which is written to the audit
trail. A contract that has been cancelled or has expired takes no new equipment
and no new promises.

## workorder

| Command | Purpose |
| --- | --- |
| `workorder set-asset REFERENCE --asset REF` | Attach or correct equipment at the job site before billing. The contract must cover it on the reported day. Void any blocking bill first. |
| `workorder open --customer REF --site REF --code CODE --kind KIND --priority LEVEL --summary TEXT [--description TEXT] [--asset REF] [--contract REF] [--reported ISO]` | Open a job. A contract without equipment gives no cover. Opening, completion and `report unbilled` warn the desk. The reported time cannot be more than a month ahead, so a year typed wrong is refused instead of becoming a job that is never late. |
| `workorder list --customer REF [--site REF]` | List jobs. |
| `workorder show REFERENCE` | Show a job, its hours and its promises. |
| `workorder schedule REFERENCE --technician REF --at ISO` | Book a technician. |
| `workorder start REFERENCE` | Mark the first attendance. |
| `workorder hold REFERENCE --reason TEXT` | Pause the job, saying why. |
| `workorder resume REFERENCE` | Put a held job back in progress. |
| `workorder complete REFERENCE --note TEXT` | Close the job with a note. Each reservation still held is listed with commands to release it or reopen the job and fit it. |
| `workorder cancel REFERENCE --reason TEXT` | Call the job off. |
| `workorder reopen REFERENCE --reason TEXT` | Send a completed job back to the floor when the fix did not hold. |
| `workorder follow-up REFERENCE [--code CODE] [--summary TEXT] [--technician REF] [--at WHEN]` | Open a return visit that follows a job already in the book. A cancelled job cannot be followed: it was work nobody did, and the callback page would count a return to a fault the trade never attended. |
| `workorder entries REFERENCE` | Read the entry ID, technician, times, rate and billability or part, location and quantity. Corrections show the operator, day, reason, before and after values, amount, tax, total and current balance. |
| `workorder correct-hours REFERENCE ENTRY [--from ISO] [--to ISO] [--rate AMOUNT] [--billable] --reason TEXT` | Supply the corrected values. Use `--unbillable` to give the time away. A sent bill posts just the difference today, using its tax and cover. |
| `workorder correct-part REFERENCE ENTRY --quantity N --reason TEXT` | Give the actual total fitted, including zero. Additional units leave at moving average. Returns undo the latest fittings first at their own cost. The charge uses the billed price and markup. |
| `workorder hours REFERENCE --technician REF --from ISO --to ISO --rate AMOUNT [--unbillable]` | Record time on the job. A billable hour at nothing is refused: work given away is booked unbillable. A day that has not happened yet is refused: planning belongs on the rota, and hours written for a future day would be counted as work done. |
| `workorder value REFERENCE` | The labour the job would charge after applying cover. |

A job starts as a draft. Naming a contract gives it that contract's response
and resolution promises for its priority, measured in the site's attendance
hours, and the clock only counts time inside the site's window on working days.
Completing needs a note; hours cannot be booked twice for one technician,
nor for a day that has not happened yet.
A visit cannot be booked for a time before the job was reported.

## technician

| Command | Purpose |
| --- | --- |
| `technician add --code CODE --name NAME [--region TEXT] [--capacity-minutes N]` | Add someone to the rota. |
| `technician list` | Who is on the rota. |
| `technician show REFERENCE` | One technician with current cost rate, next rate and first day, skills and certificates. |
| `technician skill REFERENCE --skill NAME --level N` | Record a skill, 1 to 5. |
| `technician unskill REFERENCE --skill NAME` | Take a skill off a technician. |
| `technician certify REFERENCE --name NAME --issued DATE --expires DATE [--issuer TEXT]` | Record a certificate. |
| `technician status REFERENCE --to active\|inactive` | Take someone off the rota, or put them back. |
| `technician set-capacity REFERENCE --minutes N` | Change the room a technician has in a working day. Refused when a day already on the rota promises more hours than the new capacity: the board would show a technician in two places at once. |
| `technician cost-rate REFERENCE --cost AMOUNT [--from DATE]` | What an hour of their time costs, which `report margin` needs. An active technician's hour cannot be set to nothing: the jobs they did would read as free labour in every margin. A rate of zero is for somebody who has left. |

## invoice

A draft locks both the job and its accepted quote. Voiding it frees both
routes. Only issued bills count as income. On a fixed quote, correcting
hours or parts adjusts work and stock while the bill keeps the quoted
price. Use `workorder follow-up REFERENCE` for extra work.


| Command | Purpose |
| --- | --- |
| `invoice workorder REFERENCE --number NUMBER [--tax-rate PERCENT]` | Draft the labour and parts for a completed job at the fitted prices, with cover, markup and any customer tax exemption. A withdrawn job can be billed again under a fresh number. On a job with an accepted quote it names the agreed price and the command that bills it. |
| `invoice contract --customer REF REFERENCE --number NUMBER --from DATE --to DATE` | Bill contract periods. Both dates are billed days, and nothing past the contract end is billed. |
| `invoice reverse REFERENCE ENTRY --reason TEXT [--on DATE]` | Take back a mistaken payment or refund by the entry ID from `invoice show`. Defaults to today. The day must fall between the original entry and today, inclusive. Reverse a mistaken dependent refund first. |
| `invoice reverse-credit CREDIT-NUMBER --reason TEXT` | Restore the credited amount and tax on the reversal day. The earlier credit keeps its date. |
| `invoice credit NUMBER --credit-number NUMBER --amount AMOUNT --reason TEXT [--issued DATE] [--separate]` | A matching bill, day, amount and reason require `--separate` even under a new number. Take money off an invoice that already went out. The gross credit includes tax. The limit is the adjusted bill less standing credits. Payments do not reduce this limit. Excess money on a paid or part-paid bill stays available to refund. |
| `invoice from-quote QUOTE --number NUMBER [--tax-rate PERCENT]` | Bill an accepted quote at the prices it was quoted at. |
| `invoice issue REFERENCE [--on DATE]` | Issue the bill and set its due date. A job must be completed by the issue day. Contract fees can be billed in advance. Replace a draft extending past cancellation before issue. |
| `invoice pay REFERENCE --amount AMOUNT --on DATE --method METHOD [--reference TEXT] [--separate]` | Record money received. Confirm a distinct matching payment with `--separate`. |
| `invoice refund REF --amount X --on DATE --method M --reason TEXT [--for-void] [--reference REF] [--separate] [--json]` | Return cash on the day it left. A refund cannot exceed cash held on that day or leave a later refund unfunded. Where a correction releases an overpayment, return only the excess still held. If all remaining cash went back before withdrawal, record that exact amount with --for-void and then use invoice void. |
| `invoice void REFERENCE --reason TEXT` | Withdraw a draft or reverse the charge and tax today. First reverse standing credits. Reverse mistaken receipts with `invoice reverse` or record money actually returned with `invoice refund`. A billed job returns to completed and can be billed again under a fresh number. |
| `invoice show REFERENCE` | Read the original amounts, lines, payment and refund entry IDs, signed reversals, credit notes and corrections. A corrected bill shows its adjusted total, balance and customer excess separately. |
| `invoice list --customer REF [--open]` | An account's invoices. |
| `invoice outstanding REFERENCE` | See the amount due and any excess held after corrections. |

## quote

| Command | Purpose |
| --- | --- |
| `quote raise --customer REF --site REF --number NUMBER --line KIND:DESCRIPTION:QUANTITY:PRICE ... [--valid-until DATE] [--note TEXT]` | Raise a draft quote, one `--line` per priced item. A line priced at nothing is refused: a giveaway belongs in the note, and a zero line counts as won work worth nothing. |
| `quote revise REFERENCE --number N [--valid-until DATE]` | Raise a revised draft carrying the lines of an earlier quote. The new expiry cannot be a day already gone: the customer would be handed a quote that is lapsed on the day it was written. |
| `quote list [--status draft\|sent\|accepted\|declined]` | The quotes and what each is worth. |
| `quote show NUMBER` | One quote with its lines. |
| `quote withdraw NUMBER` | Close a quote whose price lapsed, so the quote-age page stops counting it and the follow-up list stops asking for a call nobody will make. A quote whose price still stands is declined instead: that is a decision the customer made rather than a price that lapsed. |
| `quote send NUMBER` | Mark the quote as given to the customer. Refused once the price has stopped standing: a quote handed over after its own last day cannot be accepted, and the customer would be reading a figure the business no longer offers. |
| `quote accept NUMBER --work-order CODE` | Record a yes, and open the draft job it authorises. A quote whose validity has run out is refused, so the work is never sold at a price that stopped standing. |
| `quote decline NUMBER --reason TEXT` | Record that the customer said no. |

A quote line is either `labour` or `parts`; the amount is the quantity times the
unit price, worked out once when the line is written. Accepting a quote opens a
draft work order and points the quote at it, so the job the customer agreed to
is on the board with the price behind it.

## purchase

| Command | Purpose |
| --- | --- |
| `purchase add-supplier --code CODE --name NAME [--email ADDRESS] [--lead-days N]` | Add a supplier. |
| `purchase suppliers` | The supplier list. |
| `purchase raise --number NUMBER --supplier CODE --line PART:QTY:COST ...` | Raise a draft order, one `--line` per part. A part listed under one supplier cannot be ordered from another: the lead time, the price movement and the supplier's score would all be written against the wrong name. |
| `purchase orders [--status draft\|ordered\|received\|cancelled]` | The orders and what they are worth. |
| `purchase show NUMBER` | One order with its lines and what it is worth. |
| `purchase send NUMBER [--on DATE]` | Mark an order as sent to the supplier, on the day it went out; the lead time the supplier promises is counted from that day. |
| `purchase receive NUMBER --location REF` | Book everything on the order onto a shelf, at the price the order was placed at rather than the catalogue cost: that is what was paid, and the shelf has to be worth it. |
| `purchase cancel NUMBER --reason TEXT` | Call an order off before anything arrives. |
| `purchase set-supplier SKU --supplier CODE` | Name the supplier a part is usually bought from. |
| `purchase suggest [--supplier CODE]` | Raise draft orders for everything at or below its reorder point. |

Receiving is the only step that moves stock, and it does so in one transaction
with the order's own state: either the parts land on the shelf and the order
closes, or neither happens.

## stock

Moving average is calculated per part and location. Transfers keep the
outgoing value and the last unit clears the balance. Counts use the same
average, with catalogue cost for gains from zero. On upgrade existing
stock keeps its recorded value.
If an old empty shelf still carries money, the upgrade lists that residue
separately in `report stock-moves` as `opening_balance` on the upgrade day.
The next delivery starts at its own cost.


| Command | Purpose |
| --- | --- |
| `stock add-part --sku SKU --name NAME --category CLASS --cost AMOUNT --price AMOUNT [--unit UNIT] [--reorder-point N]` | Add a part. |
| `stock parts` | The current catalogue with the next selling price and its first day, if scheduled. |
| `stock add-location --code CODE --name NAME --kind warehouse\|van [--technician REF]` | Add a shelf or a van. |
| `stock receive --part REF --location REF --quantity N [--cost AMOUNT] [--on DATE]` | Stock arriving. |
| `stock receipts --part REF --location REF` | List receipt IDs, arrival days, latest quantities and unit costs, including deliveries from purchase orders. |
| `stock correct-receipt ENTRY [--quantity N] [--cost AMOUNT] --reason TEXT` | Give a corrected total quantity or unit cost. The difference posts today under `receipt_change`. Earlier issues and the order stay unchanged. The remaining stock must be able to carry the adjustment. |
| `stock adjust --part REF --location REF --quantity N --note TEXT` | Correct a count. A correction that takes the shelf below what a job is promised is refused: the promise would stand with nothing behind it, and a stocktake that really found less is recorded with `stock count`, which says so on the record. |
| `stock retire REF` | Take a part off the catalogue. Refused while any of it still stands on a shelf or a job is promised some: the valuation would keep the stock, the reorder page would stop asking for it, and nobody could find the line again to sell it. |
| `stock transfer --part REF --from REF --to REF --quantity N` | Move stock between two places, both legs at once. Nothing that is promised to a job can be transferred away from the shelf holding it, and nothing lands on the van of a technician who is no longer active; taking stock off that van still works, so the shelf can have it back. |
| `stock reserve --work-order REF --part REF --location REF --quantity N` | Promise parts to a job. |
| `stock release RESERVATION` | Return a held reservation to free stock. Completing a job warns about each part still held. |
| `stock reprice REFERENCE --price AMOUNT [--from DATE] [--allow-below-cost]` | Set the selling price from today or the specified day. Earlier issues keep their price. |
| `stock issue RESERVATION` | Fit the reserved parts. |
| `stock count --part SKU --location CODE --counted N [--note TEXT]` | Record a stocktake, adjusting the balance to what was counted. |
| `stock valuation` | What the stock is worth at cost. |
| `stock reorder` | Parts at their reorder point. |

## run

| Command | Purpose |
| --- | --- |
| `run --month YYYY-MM [--customer REF]` | Draft each eligible contract once for the requested month. Earlier terms keep their own prices and status. A contract cancelled during the month is billed to its last day. Withdrawals and codes shared across accounts get distinct invoice numbers. |

Each contract gets one invoice per month, numbered `<contract>-<YYYYMM>`. A
month already billed is skipped rather than billed twice, so the command is
safe to repeat; a contract whose period falls outside the month is skipped with
a reason. The command exits `1` when any contract failed, so a scheduled run
goes red instead of quietly missing a bill.

## attention

| Command | Purpose |
| --- | --- |
| `attention [--within-days N]` | Everything that needs a person soon: promises falling due, preventive visits, contracts ending, overdue invoices, orders past their lead time, quotes about to lapse, certificates running out and warranties ending. |

The list is ordered by how soon each item falls due, so the top of the screen is
what to deal with first. It reads the book and changes nothing.

## rota

| Command | Purpose |
| --- | --- |
| `rota assign --work-order REF --technician REF --at ISO --minutes N` | Book a visit onto a technician's day. The visit has to fall inside the hours the site is attended, read in the site's own timezone: the promise clock only counts those hours, so an evening booking would read as attended while the promise ran on. A visit cannot be promised under a contract that has been cancelled, because the visit would be priced at an agreement the customer no longer holds. |
| `rota day --technician REF --date YYYY-MM-DD` | One technician's day, and how much of it is still free. |
| `rota find --date YYYY-MM-DD --minutes N` | Technicians with room for a visit that day, the most room first. |
| `rota week --technician REF --starting YYYY-MM-DD` | One technician's week, day by day. |
| `rota unassigned` | Open jobs nobody is booked for. |

Booking checks two things before it writes anything: the technician is not
already in another place at that time, and the minutes given to them that day
do not exceed their capacity. A job can only be booked once; a closed job
cannot be booked at all.

## report

| Command | Purpose |
| --- | --- |
| `report sla --customer REF --contract REF` | How the promises on one contract's jobs were kept. |
| `report quote-speed [--days N] [--until DATE] [--since DATE]` | How long each account takes to answer a quote, the slowest first: the quotes decided, how many came back signed, the average and slowest wait, and how many were answered inside a week. The quote-age page says how long the open ones have waited and the win rate says how many came back; when the answer comes is what a follow-up call is timed by. Only decided quotes count. |
| `report technician-parts [--days N] [--until DATE] [--since DATE]` | What the parts on each technician's jobs cost, dearest per job first: the jobs they led, the hours they booked, the parts those jobs took and the parts per job. A part belongs to the job rather than to the hands, so it is put against the technician who booked the most hours on that job, and the page says so. A technician taking twice the team's parts per job is either finding more wrong or replacing more than they need to. |
| `report cover-value [--days N] [--until DATE] [--since DATE]` | What each live contract earns for the machines it looks after, thinnest fee per machine first: the machines covered today, the fee spread over a year by the billing cadence, what that comes to per machine, and the jobs done under it in the window. A fee that was fine for six machines is a different agreement once the estate has grown to sixteen, and the margin page cannot say so because it measures the work rather than the promise. |
| `report part-failures [--days N] [--until DATE] [--since DATE]` | Parts fitted to the same machine more than once in the window, the dearest first: the fittings, the units, what they cost and when the last one went on. A part that keeps going back is a bad batch or a diagnosis that did not find the fault, and this is the line a supplier claim is written from. Only issues to a job that names a machine count. |
| `report capacity [--days N] [--until DATE] [--since DATE]` | How much of the team's paid-for time the book filled, the emptiest first: the working days in the window, the room each technician had at their own daily capacity, the hours booked, the billable ones, and the two shares. The crew page says how many hours were booked and the scorecard says what share could be billed; neither says how much of the time the trade was paying for was filled at all. |
| `report renewal-value [--days N] [--as-of DATE]` | What the contracts ending inside the window billed over the last twelve months, worth most first: the end date, the days left, what the account billed under the contract, how much of it was the contract's own fee and how much was work on top. The renewals page says which contracts end and how long there is to give notice; this says what walking away would cost. |
| `report technician-cost [--days N] [--until DATE] [--since DATE]` | What each technician's booked hours cost against what they billed, thinnest first: the hours, the cost at their own cost rate, the value of the billable ones, the margin and its share. The scorecard values the hours at what was charged and the margin page shares a job's money across the hands that did it; neither says what the hours cost. Only time actually booked counts, because the rota is a promise. |
| `report contract-parts [--days N] [--until DATE] [--since DATE]` | What the parts fitted under each contract cost the shelf, what the customer was charged for them, and the markup that was kept. A contract that fits parts and bills none shows a negative markup rather than a quiet zero. |
| `report contract-margin [--days N] [--until DATE] [--since DATE]` | What each contract billed over the window, what its work cost in labour at the technician's own rate and in parts at cost, and the margin left with its share. A contract that cost but never billed stays in the list at zero, because that is the row worth seeing. |
| `report contract-unbilled [--as-of DATE]` | Fee for service already delivered through the day before the cutoff. Partial periods use the rate for that period and exclude only slices already issued. A cancelled term includes its final day. |
| `report visit-gap [--days N] [--until DATE] [--since DATE]` | How long each contract went between visits, the quietest first: the visits, the last one, the days since, the average gap and the longest. The cover page says how much of the estate the work reached and the plan page measures the visits promised; neither says how they were spaced, and two visits in one week then eleven months of nothing is a contract the customer pays for and does not see. A visit is a job closed under the contract. |
| `report warranty-cost [--days N] [--until DATE] [--since DATE]` | What the warranty promise cost while it was standing: for each account, the jobs done on a machine whose cover ran to the day the job was reported, what they billed and what their parts and hours came to, dearest first. The warranty page says which machines are covered and until when; this says what the promise has been costing. Costed with the same rule as `report job`. |
| `report quote-margin [--days N] [--until DATE] [--since DATE]` | What the accepted quotes left once the work they opened was done: the price agreed, the parts and hours the job took, the margin and its share, thinnest first. A quote that never opened a job is left out, because there is nothing to measure it against yet. Costed with the same rule as `report job`. |
| `report callback-cost [--days N] [--until DATE] [--since DATE]` | What the return visits cost: for each account, how many jobs came back, what they billed and what their parts and hours came to, dearest first. A return visit is usually attended without a bill, so the figure is money out of the margin of everything else, and it is the number a warranty argument turns on rather than a rate. Costed with the same rule as `report job`. |
| `report asset-cost [--days N] [--until DATE] [--since DATE]` | What each machine billed and what it cost to keep: the jobs booked against it, the parts and hours they took, and what they left, worst first. Read with the same rule as `report job`, so a machine's figure and its jobs' figures cannot disagree. A machine with no job in the window is left out: it was not visited, which is not the same as cheap. |
| `report parts-margin [--days N] [--until DATE] [--since DATE]` | Units fitted less returns, cost, billed amount and margin by SKU. Each charge uses the invoice line for that part, including a later correction or withdrawal. |
| `report fee-per-visit [--days N] [--until DATE] [--since DATE]` | What one visit under a contract is worth: the fee it earns each time, what attending it costs in parts and labour, and what each visit leaves. Counts only visits that finished, so a contract with fewer visits but a higher fee each reads apart from one with many cheap visits. |
| `report quote-age [--stale N] [--by-band] [--by-month] [--until DATE]` | Quotes still waiting for an answer, the one that has waited longest at the top, with the days each has waited and what the open pipeline is worth. `--stale` sets the wait that counts as too long, thirty days by default. `--by-customer` gathers the same quotes under the account that has not answered. Gather the open quotes by how long they have been waiting, with what each stretch of waiting is worth. Gather the open quotes under the month they were priced, so a month whose quotes nobody answered shows up as one line. |
| `export quote-age --out FILE [--until DATE]` | The open quotes with their ages, as CSV. |
| `report quote-win [--days N] [--until DATE] [--by-band] [--since DATE]` | How each customer answered the work we priced for them: quotes won, lost and still open, the value on each side, and the share of decided value they accepted. A book-wide count hides the customer who declines nine quotes in ten. Gather the accounts by the share of their decided quotes they won. |
| `report scorecard [--days N] [--until DATE] [--by-band] [--by-month] [--since DATE]` | One page per technician: jobs closed, the hours booked, the billable share, what the labour was worth, what an hour came to and the share of closed work that stayed closed. The hours come from `report crew` and the closing record from `report fixes`, so the page cannot disagree with either. Gather the technicians by the share of their hours that could be billed. Gather the team's hours and closures under the month they happened, newest month first, so a month whose billable share fell shows up. |
| `report reorder [--days N] [--until DATE] [--target-days N] [--by-supplier] [--by-band] [--since DATE]` | What to buy next: the rate the work consumes each part, the days of cover left, the quantity worth ordering and what it costs. The quantity covers the supplier's lead time plus the target, less what is on the shelf, and never less than the gap to the reorder point. `--by-supplier` gathers it into one order per supplier. Parts that need buying and have no supplier are named separately, because the list cannot order from nobody. Gather the buying list by how long the shelf lasts, driest band first, with what each band costs. |
| `report price-list [--thin] [--by-band] [--by-supplier] [--until DATE]` | Every part priced against what it cost, worst margin first, with the count of parts that sell below cost. `--thin` keeps only the ones under ten percent, which is where a price that was never updated hides. Gather the price list by the margin each part carries, the thinnest first. Gather the price list under the supplier the part came from, the thinnest margin first. |
| `report stock-turn [--days N] [--until DATE] [--by-band] [--by-month] [--since DATE]` | How many times a year each family of parts turns over: what the work consumed, what sat still, and the turns, annualised so a quarter and a year compare. `report turnover` reads one part at a time; this says which families earn their shelf space. Gather the families by how often the work consumes them, the dead stock first. Gather the consumption under the month the work took it, newest month first. |
| `export stock-turn --out FILE [--days N] [--since DATE] [--until DATE]` | Those family turns as CSV. |
| `report supplier-score [--days N] [--until DATE] [--by-band] [--by-month] [--since DATE]` | What each supplier cost and how they delivered: orders, money, deliveries, the days they promise against the days they took, and the share that arrived on time. The spend page says where the money goes and the lead-time page says who is slow; a buyer choosing between two needs both on one line. Gather the suppliers by how often they deliver inside their promise. Gather the buying under the month it was ordered, with what arrived and how much of it came inside the promise. |
| `export supplier-score --out FILE [--days N] [--since DATE] [--until DATE]` | Those scores as CSV. |
| `report technician-days [--days N] [--until DATE] [--by-band] [--by-month] [--since DATE]` | How many days each technician booked time on, with the visits, the jobs and the hours each day carried. The crew page counts hours and the scorecard values them; this says how the days were shaped, which is what a timesheet is checked against. Gather the technicians by how full their average working day was. Gather the working days under the month they fell in, so a month nobody wrote the days down shows up. |
| `export technician-days --out FILE [--days N] [--since DATE] [--until DATE]` | Those days as CSV. |
| `report utilisation --technician REF [--days N] [--since DATE] [--until DATE]` | Time booked against a technician's capacity, and how much of it is billable. Hours on a cancelled job count as booked, never as billable. |
| `report parts-per-job [--days N] [--until DATE] [--by-band] [--by-customer] [--since DATE]` | Which closed jobs the parts ate: what they cost, what was charged for them, what share of the bill they were and the markup on them. A job whose parts are most of the bill earns less than its margin suggests once the shelf is restocked. Gather the jobs by what the parts were marked up, the thinnest first. Gather the parts-heavy work under the account that paid for it, so an account whose work is a parts business rather than a labour one shows as one line. |
| `export parts-per-job --out FILE [--days N] [--since DATE] [--until DATE]` | Those jobs as CSV. |
| `report given-away [--days N] [--until DATE] [--by-band] [--by-customer] [--by-month] [--since DATE]` | Time that was worked and never billed, per technician, priced at the rate it was booked at, with the share of their hours it came to. A percentage is not a decision; a number of pounds is. Gather the technicians by the share of their time they gave away. Gather the unbillable time under the account it served, the dearest first. Gather the time given away under the month it was worked, so a month that stands out reads as a job nobody billed. |
| `export given-away --out FILE [--days N] [--since DATE] [--until DATE]` | That time and its value as CSV. |
| `report job-margin --by-technician [--days N] [--until DATE] [--by-band] [--since DATE]` | What each technician's share of the closed work billed, what its parts and hours cost, and what it left. A job's money belongs to the job, so it is shared across the people who booked time on it in proportion to their hours, and the page says so rather than leaving the split unexplained. Gather the technicians by the margin their work kept, thinnest band first. |
| `export job-margin --out FILE [--days N] [--since DATE] [--until DATE]` | Those shares as CSV. |
| `report job-mix [--days N] [--until DATE] [--by-customer] [--by-priority] [--by-month] [--since DATE]` | What each kind of job at each priority billed, what its parts and hours cost, and what it left, with the margin on each group. A callout and a planned inspection are not the same business, and a book that only looks at them together cannot see that one is being given away. Gather the closed jobs under the account that paid for them, with what each account's work billed and left. Gather the closed jobs under the promise each one carried, with what that promise earned. Gather the closed work under the month it closed, so a month that billed the same and left less shows up. |
| `export job-mix --out FILE [--days N] [--by-customer] [--since DATE] [--until DATE]` | Those groups as CSV. Write the accounts rather than the kinds of job. |
| `report margin --customer REF --contract REF [--days N] [--until DATE] [--since DATE]` | The fee and job charges less credits before tax, with parts and labour costs. Money, stock and time are counted on their posting days. Supply `--days` or `--since` with `--until`. |
| `report monthly --customer REF --month YYYY-MM [--out FILE]` | One page with the promises, the money and the time for a customer. |
| `report billing-lag [--days N] [--until DATE] [--since DATE]` | How long finished work waited for its invoice: for each month that closed jobs and billed them, the days from the job closing to the invoice going out, the worst one, and what those jobs were billed for. A job that never reached an invoice is the unbilled page's business; this one is about the bills that were late rather than missing. |
| `report days-to-pay [--days N] [--until DATE] [--since DATE]` | How long the money took to arrive: for every account whose invoices were settled in the window, the days from the invoice going out to the last payment landing, weighted by what each invoice was worth, with the slowest one and the share paid after the due date. Only paid invoices count, because an invoice still owed has no answer to the question. |
| `report aged [--customer CODE] [--until DATE] [--by-customer]` | Money owed, split into how late it is: not due, then 30, 60 and 90 days past. `--by-customer` turns the same debt into one row per account with a column per band, which is the list a credit controller works through. |
| `report job REFERENCE [--as-of DATE]` | What one job earned, what its parts cost, and what was left on it. Use --as-of for the whole job through that day, including earlier hours and parts. |
| `report parts --customer REF --contract REF [--as-of DATE]` | What a contract's jobs have taken off the shelves. |
| `report quotes [--until DATE]` | How many quotes sit in each state, and the share of decided value accepted. |
| `report margins [--days N] [--by-band] [--by-customer] [--since DATE] [--until DATE]` | Every contract ranked by what it left after parts and labour, measured with the same rule as `report margin`. Gather the contracts by the margin they left, the losing ones first. Gather the contracts under the account that holds them, thinnest margin first, so three contracts that each look fine and together lose money read as one line. |
| `report profitability [--days N] [--by-band] [--since DATE] [--until DATE]` | Every customer ranked by what they left after the parts and labour their jobs took. Measured with the same rule as `report margin`; a window counts money by the invoice date and cost by the date the job was reported. Gather the accounts by the margin they left, the losing ones first. |
| `report payments [--days N] [--customer CODE] [--method METHOD] [--by-customer] [--by-month] [--by-method] [--by-band] [--since DATE] [--until DATE]` | Money received in the window, with the invoice it settled, the method and a total per method. `--by-customer` gathers the money under the account that sent it. Gather the money received under the month it arrived, newest month first. Gather the money received under the way it arrived, with how many receipts each way carried. Gather the receipts by the size of each one, smallest band first, which is the fee on every small one. |
| `report contract-cover [--days N] [--until DATE] [--by-customer] [--by-band] [--by-month] [--since DATE]` | How much of each live contract's estate the window's work actually reached: machines covered, machines visited, the share reached and the high or critical machines nobody opened. `report uncovered` reads the machines with no contract; this reads the ones a contract pays for and nobody visits. Gather the contracts under the account that bought them, with the estate they cover and what the work reached. Gather the contracts by how much of their estate the work reached, from nothing to four fifths and over. Gather the visits under the month the work closed, so a contract swept at renewal shows up as one month. |
| `export contract-cover --out FILE [--days N] [--since DATE] [--until DATE]` | Every covered machine with its visits and its last visit, as CSV. |
| `report cover [--days N] [--until DATE] [--soon N] [--since DATE]` | When each part's shelf runs out, at the rate the window's work consumed it, the part that goes first at the top. `--soon` sets the window that counts as running out, thirty days by default. Parts that did not move are left out, because a part nobody uses cannot run out. |
| `report credits [--days N] [--customer CODE] [--include-reversed] [--by-month] [--by-band] [--since DATE] [--until DATE]` | Every credit note in the window: customer, invoice, amount, the tax it handed back and the reason. A dated window includes reversals as negative credits on their own day. `--by-reason` groups the notes by the reason written on them, biggest first, with the count and the tax. `--by-customer` gathers the notes under the account they were raised against. Gather the notes under the month they were issued, with the money and the tax they handed back. Gather the notes by how much each one took off, the biggest first. |
| `report refunds [--days N] [--customer CODE] [--method METHOD] [--by-reason] [--by-customer] [--by-method] [--by-month] [--since DATE] [--until DATE]` | Money handed back in the window: customer, invoice, amount, method and why, with the total. A later withdrawal leaves the original receipt and its refund in their own months. `--by-reason` groups the money back the same way. `--by-customer` gathers the money back under the account that received it. Gather the money back under the way it left, the biggest way first. Gather the money handed back under the month it went out, with how many refunds each month carried. |
| `report retention [--days N] [--until DATE] [--quiet] [--by-state] [--by-band] [--by-month] [--since DATE]` | Which accounts stopped buying: the day each was last invoiced, how long ago, what it was worth in the window and whether it is active, quiet (over 90 days) or dormant (over 180). `--quiet` keeps only the accounts worth a call. Gather the accounts by the state the report gave them, worst first. Gather the accounts by how long they have been silent, the deepest silence first. Gather the accounts under the month they last bought in, so accounts that left together show up as one month. |
| `report suppliers [--days N] [--until DATE] [--by-band] [--since DATE]` | What was bought from each supplier in the window: orders, parts, what was ordered, what arrived, what is still outstanding and how many orders are still open. A cancelled order counts for nothing. Gather the suppliers by how much of the buying is still owed to them. |
| `report lead-times [--days N] [--until DATE] [--by-band] [--by-month] [--since DATE]` | How long each supplier actually took on the orders that arrived, against the lead time it promises, with the worst delivery and the days over. Gather the suppliers by how far past their promise they delivered, worst first. Gather the deliveries under the month they arrived, with the share that came inside the promise, so a month the promises never held shows up. |
| `report orders [--on DATE] [--by-supplier] [--by-band]` | What is still on order, the day it was due from the lead time the supplier promises, how many days late it is, and what it is worth; the latest first. Gather what is on order under the supplier who owes it, the latest first. Gather what is on order by how late it is, the latest band first. |
| `report methods [--months N] [--by-month] [--by-customer] [--until DATE] [--since DATE]` | What came in and went back out on each way of paying, with the net per method and the totals under it. The same two rules as `report cash`: a payment counts on the day it arrived, a refund on the day it went back, and a later withdrawal preserves that cash history. Split each way of paying into the months it moved in, so a method that pays well in one month and badly in the next can be told apart. Gather the money that moved under the account it moved for, with the way each account pays, which is the collection list rather than the reconciliation. |
| `report outlook [--days N] [--as-of DATE] [--by-party] [--by-month]` | What the book already promises to bring in and pay out in the next N days: invoices due with their outstanding, and orders already placed dated by the lead time their supplier promises, with the net. Nothing here is a forecast of new work. Gather the window under the party on the other side of it, with the money due each way and the first and last day it falls on. Gather the window under the month each movement falls in, with the money due in, the money committed out and the net. |
| `report tax [--year YYYY] [--until DATE] [--by-rate] [--since DATE]` | Tax charged on invoices that went out and the tax the credits gave back, quarter by quarter. Tax counts in the quarter of the invoice; a credit counts in the quarter the credit note was issued. A void offsets the charge on the withdrawal day. Corrections and credit reversals enter the quarter in which they happen. The `NET OF TAX` column is the turnover before tax, not the turnover after credits; the credits have their own column, because a credit is a gross figure and its tax is the share it hands back. `--until` stops at a day for a part-year filing: nothing issued after it is counted, and a quarter that starts after it is not shown, so a quarter in progress is never read as a quarter with nothing in it. Gather the filing under the tax rate each invoice line carried, with the tax charged and the tax the credits handed back at each rate. |
| `report cash [--months N] [--until DATE] [--since DATE]` | Money that moved: what came in, what went back out, and what the month kept. A payment counts on the day it was received and a refund on the day it went back, which are the days the bank saw them. |
| `report revenue [--months N] [--by-customer] [--until DATE] [--since DATE]` | Billed, credited, net, collected, refunded and cash after refunds, month by month. Gather the window under the account the billing came from, with what each was billed, credited, collected and what it left. |
| `report earned [--months N] [--customer CODE] [--contract CODE] [--until DATE]` | Choose the account with `--customer` when a contract code is shared. Fees are earned across their service days. The credit column includes tax. Earning stops on cancellation. Later credits before tax clear money ahead on that bill first. Only the rest reduces earnings. A withdrawal offsets past earnings in the withdrawal month and cancels future slices. A replacement never doubles an earlier month. Use `--until` to stop at a month close. |
| `report warranty [--days N] [--as-of YYYY-MM-DD] [--by-band] [--by-customer] [--by-site] [--by-category] [--by-month]` | Equipment whose warranty runs out, and the ones already out of cover. Gather the machines by how much cover they have left, the tightest first. Gather the machines under the account that owns them, with how many lose cover and the tightest one. Gather the machines under the place they stand, with how many lose cover there. Gather the machines under the kind of equipment they are, which is the replacement plan. Gather the machines under the month their cover ends, which is the budget the replacement asks for. |
| `report variance [--days N] [--until YYYY-MM-DD] [--by-location] [--by-part] [--by-reason] [--by-month] [--since DATE]` | Stock adjustments from stocktakes, worst cost first, as the shrinkage the counts found. Gather the adjustments under the place the count happened, the biggest loss first. Gather the adjustments under the part that kept coming out wrong, across every place it sits. Gather the adjustments under the reason the counter wrote on them, the dearest first. Gather the adjustments under the month the count happened, so a loss that lands in one month reads apart from a leak. |
| `report certificates [--days N] [--as-of YYYY-MM-DD] [--by-technician] [--by-month] [--by-band] [--by-name]` | Technician certificates expiring soon, and the ones already lapsed. `--by-technician` gathers them under the person who holds them, soonest expiry first. Gather the certificates under the month they run out, soonest month first. Gather the certificates by how much cover is left, with the people each stretch would take off the rota. Gather the certificates by the permission they grant, so one course for six people can be booked as one. |
| `report first-time-fix [--days N] [--until YYYY-MM-DD] [--since DATE]` | Of the jobs each technician closed in the window, how many had to be attended again: a job counts for every technician who booked time on it, and it counts as having come back when another job names it as the visit it followed up. A job that came back is a visit the business paid for twice. |
| `report fixes [--days N] [--until YYYY-MM-DD] [--by-band] [--by-month] [--since DATE]` | Closed jobs that stayed closed, per technician, from the reopen audit trail. Gather the technicians by the share of their closures that held, worst first. Gather the closures under the month the job was closed, with the share that held. |
| `report accounts [--days N] [--until YYYY-MM-DD] [--by-age] [--by-band] [--since DATE]` | One line per customer: contracts in force, open work, billing and unpaid money, all read as they stood on the last day of the window. Gather the accounts by how late the oldest unpaid invoice is, the worst band first. Gather the accounts by how much they owe, the heaviest debt first. |
| `report backlog [--on YYYY-MM-DD] [--by-priority] [--by-status] [--by-month]` | Open work in age bands, with the oldest job in each and how many are critical. Gather the open book under the priority each job carries, worst first. Gather the open book under the state each job is sitting in, from not started to on hold. Gather the book under the month the work came in, with what is still open from each. |
| `report plan [--days N] [--until YYYY-MM-DD] [--by-band] [--by-customer] [--since DATE]` | Planned maintenance that fell due, closed, open and overdue, per contract. Gather the contracts by how well their visits were kept: missed, slipping or kept, worst first. Gather the planned visits under the account whose contract promised them, with the adherence for each. |
| `report uncovered [--critical-only] [--by-criticality] [--by-site]` | Equipment in service that no live contract covers. Gather the uncovered machines by how much a failure would hurt. Gather the uncovered machines under the place they stand, worst site first. |
| `report callbacks [--days N] [--until YYYY-MM-DD] [--by-customer] [--by-band] [--by-site] [--by-month] [--since DATE]` | Equipment that needed a return visit, and the share of jobs that were callbacks. Gather the return visits under the account that paid for them, with the jobs, the machines and the share that came back. Gather the machines by how much of their work came back, with the jobs and return visits in each band. Gather the return visits under the place they happened, so a building with a problem shows up as one line. Gather the return visits under the month the job came in, with the share of that month's work that came back. |
| `report revisions [--by-status] [--by-band] [--until DATE]` | Quotes that replaced an earlier version, with the price before and after. Gather the revisions under the state the new version is in. Gather the revisions by how far the price moved, from cheaper to over a tenth dearer. |
| `report promises [--days N] [--until YYYY-MM-DD] [--by-band] [--by-customer] [--since DATE]` | Resolution promises per priority: kept, missed, still at risk, and the share kept. Gather the priorities by how many of their promises were kept, worst first. Gather the promises under the account they were made to, worst record first, so an account being let down shows up as one line. |
| `report response [--days N] [--until YYYY-MM-DD] [--by-band] [--by-customer] [--since DATE]` | Answering speed per priority against the promise each job carried. Gather the priorities by how often their promise was missed, worst first. Gather the answering speed under the account that rang, so an account answered after its promise shows up as one line. |
| `report stock-moves [--days N] [--until DATE] [--by-location] [--by-part] [--by-month] [--since DATE]` | What moved on the shelves in the window, grouped by what it was for, with the value at cost. Gather the traffic under the shelf or van it happened on, with what crossed each and what it was worth. Gather the traffic under the part that moved, busiest part first. Gather the traffic under the month it crossed the shelves, newest month first. |
| `report stock-value [--location CODE] [--parts] [--until DATE]` | What each stock location holds, valued at cost and at selling price; `--parts` lists one line per part and shelf instead, which answers where a part actually is. `--by-kind` gathers the value by the kind of place that holds it. |
| `report held-stock [--as-of DATE]` | Parts promised to jobs that have not taken them: every reservation still on hold, the job that asked for it, how long it has been held and what it costs. A reservation takes the part off the free shelf the moment it is made, so a job finished without issuing it leaves money frozen where nobody can sell it. |
| `report turnover [--days N] [--until DATE] [--still] [--by-band] [--since DATE]` | What the work consumed off the shelves in the window, what is left, the money tied up in it and how many days of cover the rate implies. `--still` keeps only the parts that did not move at all. Gather the parts by how long their cover would last, the dead money first. |
| `report unbilled [--days N] [--until DATE] [--by-customer] [--by-month] [--since DATE]` | Closed jobs without a standing issued bill. Labour and fitted parts use the same cover, sale prices and markup as the bill before tax. A quoted job shows the accepted price. Group by customer or month of completion. |
| `report gaps [--on DATE] [--by-customer]` | Contract periods that came due and were never billed: what came due, what an invoice took, what is missing and the oldest missing period, per active contract and per cancelled one not fully billed. It names the periods rather than pricing them, because a period's fee is what the contract says. Gather the missing periods under the account they should have been billed to. |
| `report losses --by-customer [--by-band] [--since DATE] [--until DATE]` | The same losses gathered under the account that paid for them, worst first. One loss is a job somebody got wrong; six for the same account is a price list that does not fit that customer. Gather the losing jobs by how much of the bill they lost, with a band of its own for the jobs that billed nothing. |
| `report losses [--days N] [--until DATE] [--by-band] [--since DATE]` | Jobs closed in the window whose parts cost more than they billed, worst first, with what was billed, what the parts cost and the loss. A job that took parts and billed nothing is the clearest loss of all. Gather the losing jobs by how much of the bill they lost, with a band of its own for the jobs that billed nothing. |
| `report write-offs [--days N] [--until DATE] [--by-location] [--by-part] [--by-month] [--since DATE]` | Stock that went missing: every adjustment that took stock away, what it cost, and the totals by the reason recorded on it. `--by-reason` gathers the same losses under the reason written on them, dearest first. Gather the losses under the place they went missing, dearest first. Gather the losses under the part that kept disappearing, with how many places it went missing from. Gather the losses under the month they were written off, oldest month first. |
| `report prices [--days N] [--until DATE] [--dearer] [--by-band] [--by-supplier] [--by-month] [--since DATE]` | What each part cost on its first and its last receipt in the window, the change between them and what is still on the shelf; `--dearer` keeps only the parts that cost more. Gather the parts by how much their cost moved between the receipts. Gather the price movements under the supplier who charged them, steepest average rise first. Gather the receipts under the month they arrived, with what a piece cost that month, so a general rise shows apart from one bad line. |
| `report crew [--days N] [--until YYYY-MM-DD] [--by-band] [--by-month] [--by-skill] [--since DATE]` | Labour booked per technician: visits, jobs, hours, billable share and value. Gather the technicians by the share of their hours that could be billed, with the people and the hours in each band. Gather the team's hours under the month they were booked, newest month first, so a month that was all travel shows up as one line. Gather the booked hours under the skill it takes to do the work, busiest skill first, so a team with free hours and nobody holding the ticket shows up. |
| `report trouble [--days N] [--minimum N] [--by-site] [--by-band] [--by-month] [--since DATE] [--until DATE]` | Equipment with repeated corrective visits, and the labour they cost. Gather the repeat offenders under the site they stand on, the costliest first. Gather the repeat offenders by how often they came back, worst band first. Gather the corrective work under the month it was reported, newest month first, so a month that got worse shows up. |
| `report renewals [--days N] [--as-of YYYY-MM-DD] [--by-month] [--by-notice] [--by-customer]` | Contracts ending soon, their price, and whether notice can still be given. Gather the endings under the month they fall in, soonest month first. Gather the endings by how long is left to give notice, with what each band is worth. Gather the endings under the account that has to say yes, the accounts past their notice date first. |
| `report dispatch [--on YYYY-MM-DD] [--skill TEXT] [--level N] [--by-priority] [--by-skill]` | Who has room on the day, and which jobs are still nobody's; naming a skill keeps only the people who hold it. Gather the jobs nobody has taken under the promise each one carries, with the late ones and the oldest in each level. Gather the day's room under the skill it takes to use it, so a free hour nobody can sell is visible. |
| `report statement --customer REF [--until DATE] [--out FILE]` | A running account through the closing day. Each issue, correction, payment, refund, credit, reversal and withdrawal has its own line. |
| `report priorities --customer REF --contract REF` | The same promises, priority by priority. |
| `report overdue [--customer CODE] [--until DATE] [--by-customer] [--by-age] [--by-month]` | Invoices past their due date with money still owed, one account or every account, with the count, the money and how many accounts are behind. `--by-customer` gathers the same money under each account, with its oldest invoice and total outstanding. Gather the late invoices by how late they are, the worst band first. Gather the late money under the month it was due, oldest month first, so the month the book stopped collecting shows up as one line. |

Only jobs carrying a promise are counted, so a job opened without a contract
cannot flatter the rate. A job still waiting is counted as neither met nor
missed; the worst lateness in the book is reported in minutes.

## import

| Command | Purpose |
| --- | --- |
| `import workorders --from FILE [--all-or-nothing]` | Open a work order for every CSV row, skipping codes already in the book. |
| `import parts --from FILE [--all-or-nothing]` | Add every part in the file, skipping SKUs already in the catalogue. |
| `import customers --from FILE [--all-or-nothing]` | Open an account for every row, skipping codes already on the books. |
| `import assets --from FILE [--all-or-nothing]` | Record an asset for every row, skipping tags already on the site. |

The file needs `code`, `customer`, `site`, `kind`, `priority` and `summary`
columns. A row that cannot be used is reported with its line number and the run
exits `1`; a file missing a column is refused outright with `2`.

By default the rows that can be used are kept. With `--all-or-nothing` the whole
file is written inside one transaction, so a single bad row leaves the book
exactly as it was.

## export

| Command | Purpose |
| --- | --- |
| `export workorders --out FILE [--open-only] [--customer CODE] [--days N] [--since DATE] [--until DATE]` | Write work orders as CSV, one row each, with a header; every job unless `--open-only`, or one account's, or one window's. |
| `export customers --out FILE` | Write every customer as CSV, one row each. |
| `export assets --out FILE` | Write every asset as CSV, one row each. |
| `export invoices --out FILE [--customer CODE] [--days N] [--since DATE] [--until DATE]` | Without dates this lists documents. A window gives signed issue, correction and void rows on the day each was posted. Drafts have no posting. |
| `export stock --out FILE [--location CODE] [--until DATE]` | Every part on every shelf as CSV: the SKU, the name, the place, the units, the cost and the retail. |
| `export suppliers --out FILE [--until DATE]` | Every supplier as CSV: the code, the name, where orders go and the lead time they promise. |
| `export purchase-orders --out FILE [--status STATE] [--until DATE]` | Every purchase order as CSV, or one state of them, with the day it went out and the day it arrived. |
| `export turnover --out FILE [--days N] [--since DATE] [--until DATE]` | What the work consumed and what is still on the shelves, one row per part, with the cover the rate implies. |
| `export open-orders --out FILE [--until DATE]` | Every order that has not arrived: the supplier, the state, the day it was due, how late it is and what it is worth. |
| `export losses --out FILE [--days N] [--since DATE] [--until DATE]` | Every closed job that cost more in parts than it billed, as CSV. |
| `export write-offs --out FILE [--days N] [--since DATE] [--until DATE]` | Every adjustment that took stock away, with its reason and what it cost, as CSV. |
| `export unbilled --out FILE [--days N] [--since DATE] [--until DATE]` | Every closed job nobody invoiced, with the hours it took and the parts it used, as CSV. |
| `export gaps --out FILE [--until DATE]` | Every active contract's billing record: periods due, periods billed, periods missing. |
| `export outlook --out FILE [--days N] [--as-of DATE] [--by-party]` | What is due in and out over the next days, as CSV. Write one row per party instead of one per movement. |
| `export cover --out FILE [--days N] [--soon N] [--since DATE] [--until DATE]` | The run-out list as CSV, one row per part with the day its shelf empties. |
| `export quote-win --out FILE [--days N] [--since DATE] [--until DATE]` | The per-customer quote record as CSV: won, lost, open and the share of decided value accepted. |
| `export check --out FILE [--rule NAME]` | What the check found, one row per finding, so the list can be worked through away from a terminal. |
| `export scorecard --out FILE [--days N] [--since DATE] [--until DATE]` | The technician scorecard as CSV, one row per person with the hours, the value and the closing record. |
| `export price-list --out FILE [--until DATE]` | Every part's cost against its price as CSV, thinnest margin first. |
| `export reorder --out FILE [--days N] [--target-days N] [--since DATE] [--until DATE]` | The buying list as CSV, one row per part with the quantity and what it costs. |
| `export lead-times --out FILE [--days N] [--since DATE] [--until DATE]` | How long each supplier actually took, as CSV. |
| `export retention --out FILE [--days N] [--until DATE] [--quiet] [--by-state] [--since DATE]` | The retention report as CSV: the code, the name, the day of the last invoice, the days since, what the account was worth and its state. `--by-state` writes one row per state instead, with the accounts in it, their value and the longest silence. |
| `export plan --out FILE [--days N] [--by-band] [--since DATE] [--until DATE]` | The plan adherence as CSV: the contract, the visits that fell due, the ones closed, the ones still open and the overdue, with adherence in basis points. `--by-band` writes the adherence bands instead, one row each. |
| `export stock-moves --out FILE [--days N] [--by-location] [--since DATE] [--until DATE]` | What moved on the shelves as CSV: the kind of move, how many, the quantity and what it was worth at cost. `--by-location` writes one row per shelf or van instead, with the traffic that crossed it. |
| `export callbacks --out FILE [--days N] [--by-customer] [--since DATE] [--until DATE]` | The return visits as CSV: the machine, its jobs, the ones that came back and the share. `--by-customer` writes one row per account instead, with the machines touched and the same share. |
| `export accounts --out FILE [--days N] [--until DATE] [--by-age] [--since DATE]` | One line per customer as CSV: the contracts, the open jobs, what was billed and what is still owed, with the oldest due date. `--by-age` writes one row per band of debt age instead, with the money owed in each and the worst lateness. |
| `export contracts --out FILE [--until DATE]` | Write every contract as CSV, one row each. |
| `export refunds --out FILE [--customer CODE] [--days N] [--since DATE] [--until DATE]` | Every refund as CSV: the day, the customer, the invoice, the amount, the method and why. |
| `export payments --out FILE [--customer CODE] [--days N] [--since DATE] [--until DATE]` | Payments as CSV: the day, the customer, the invoice, the amount and the method, all of them or one account's or one window's. |
| `export credits --out FILE [--customer CODE] [--days N] [--since DATE] [--until DATE]` | Credit notes as CSV: the number, the day, the customer, the invoice, the amount and the tax it handed back, all of them or narrowed the same way. |

The export replaces the file it is given, so a scheduled job can write the same
path every night. Columns are stable and named; an empty database still gets a
header row.

## plan

| Command | Purpose |
| --- | --- |
| `plan cadence --customer REF --contract REF --days N` | State how often the contract promises a preventive visit, `0` for none. |
| `plan generate --customer REF --contract REF --until YYYY-MM-DD` | Write the visits falling due before that date as preventive work orders. Safe to repeat. |
| `plan calendar --customer REF --contract REF [--within-days N]` | The planned visits falling due soon. |

Each visit is keyed by the contract, the equipment and the due date, so a
second `plan generate` writes nothing and reports how many visits were already
planned. A cadence under a week is refused: a visit that often is a standing
arrangement, not a schedule.

## Worked example, start to finish

The following sequence runs against an empty database and leaves a customer, a
site and one piece of equipment behind. It is executed by the test suite, so it
is known to work as written.

```bash
fieldmark init
fieldmark customer add --code ACME --name "Acme Ltd" --email ap@acme.example
fieldmark customer list
fieldmark customer show ACME
fieldmark customer rename ACME --name "Acme Trading"
fieldmark customer set-terms ACME --days 45
fieldmark site add --customer ACME --code HQ --name "Head office" --timezone Europe/Berlin --country DE
fieldmark site list --customer ACME
fieldmark site show --customer ACME HQ
fieldmark site set-window --customer ACME HQ --opens 07:00 --closes 17:00
fieldmark asset add --customer ACME --site HQ --code CH-01 --name "Rooftop chiller" --category chiller --manufacturer Kelvion --model RX-40 --serial-number SN-0001 --installed-on 2024-05-01 --warranty-until 2027-05-01 --criticality high
fieldmark asset list --customer ACME --site HQ
fieldmark asset show --customer ACME --site HQ CH-01
fieldmark asset meter --customer ACME --site HQ CH-01 --reading 420
fieldmark asset status --customer ACME --site HQ CH-01 --to out_of_service
fieldmark contract add --customer ACME --code PM-2026 --name "Preventive cover" --coverage parts_and_labour --cadence monthly --price 450.00 --labour-rate 85.00 --starts 2026-03-01 --ends 2027-02-28 --tax-rate 19 --parts-markup 15
fieldmark contract list --customer ACME
fieldmark contract cover --customer ACME PM-2026 --site HQ --asset CH-01
fieldmark contract activate --customer ACME PM-2026
fieldmark contract sla-set --customer ACME PM-2026 --priority high --respond-minutes 45 --resolve-minutes 300
fieldmark contract show --customer ACME PM-2026
fieldmark contract periods --customer ACME PM-2026 --from 2026-03-01 --to 2026-12-31
fieldmark --json customer list
fieldmark healthcheck
fieldmark metrics
fieldmark backup --to backup/fieldmark-first.db
```

## Exit statuses

| Status | Meaning |
| --- | --- |
| `0` | The command answered. |
| `1` | The command answered negatively or partially. |
| `2` | The input or the environment could not be used. |

Failures carry a stable code: `FM-1100` for a value that breaks a rule,
`FM-1200` for a missing record, `FM-1300` for a conflict with existing records,
`FM-3000` for the environment. With `--json` the code is in the envelope on
stderr; in text mode it prefixes the message.
