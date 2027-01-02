## [Unreleased]

## [0.106.1] - 2027-01-02

### Changed

- One typed helper looks a record up by its identifier or its code, for every kind of record.
- The module map lists each module once, with the groupings that module holds.
- The README and the contributing guide say what CI does: it installs from `uv.lock` and prints the duplication report without blocking a push.
- The release run tests the tag with the packages from `uv.lock`, as every other run does.
- The exports share one row writer and one set of options. The cost reports share one sum, one margin share and one window.
- `scripts/duplication.py` measures the whole tree in about a minute and prints the same numbers as before.

### Fixed

- A refund or a credit and the bill's status are one write. A stop between them could leave a refunded bill reading paid, or a settled one open.
- The next command that changes the book puts right a status left that way, and the audit trail names the change.
- `export check --rule` with a name that is not a rule lists the rules, as `check` does. It stopped with a Python error.
- The help of the stock exports says that `--force` replaces a file.

### Removed

- `requirements.txt` and `requirements.lock`, which nothing installed from.
- Ten functions and constants without a user.

## [0.106.0] - 2027-01-01

### Added

- `workorder set-asset` attaches or corrects equipment before billing.
- `stock receipts` lists deliveries. `stock correct-receipt` records a corrected quantity or cost today.

### Fixed

- A quote and its job share one bill. The job earns the agreed price, even after a correction to the work.
- Jobs missing the machine their contract covers warn the desk before billing.
- Moving average follows stock through issues, returns, counts and transfers. Existing stock keeps its recorded value on upgrade.
- Cancelling cover names bills running past the last day. Replace those drafts before issue. Unearned fees stay visible until credited.
- Cancelling a contract names the served days nobody billed. The monthly run drafts them and `report gaps` lists them.
- Billing a quoted job by the hour names the accepted price and the command that bills it. `report unbilled` shows that price.
- Contract gaps stop at the requested day. Draft fees remain unbilled.
- Matching credits need `--separate`. The payment warning explains how to split a bank transfer.
- Imports read a file that Excel saved as "CSV UTF-8".
- The release check reads the contents of the files. On Windows an edit with the same size and date could pass it.

### Removed

- `python-dateutil`, which no module used.

## [0.105.0] - 2027-01-01

### Added

- The desk can reverse a mistaken payment or refund by entry ID, with a reason and day. The original stays visible and the reversal reduces the same cash category on its own day.
- Stock, contract and technician records show the next scheduled price or rate and when it starts.
- Job entries and corrections show the work, before and after values, tax and balance in plain text.

- The desk can inspect the entries on a job, correct time or fitted quantities with a reason and see the difference on a sent bill. Returned parts go back on the shelf and excess payments stay on the account.
- Reports and CSV windows accept closing days. Part prices, contract fees and technician costs can take effect on a later day.
- Revenue by customer includes cash returned. After a paid correction, invoice refund --for-void records a full return before withdrawal.

### Fixed

- Matching payments and refunds name the earlier bill and day. A clerk can confirm a separate transaction.
- Credits on paid bills release excess cash for the customer. Earlier credits still count against the limit.
- A job invoice cannot be issued before completion. Advance contract billing is unchanged.

- A full credit now clears earnings as well as tax. The earnings page shows the tax in the credit separately, so it comes off the tax bill only once.
- Voiding a bill releases the job for billing again. Corrections, withdrawals and credit reversals carry their own days so a later change leaves an earlier filing intact.
- Unbilled parts use the selling price and agreed markup. Completing a job points out reservations still held.
- The desk rejects future movements, reversed windows and dates outside YYYY-MM-DD. Historical cover and capacity follow the term or status on the day.

## [0.104.0] - 2026-12-30

### Fixed

- An export of the last N days ends today. The work-order export only dropped rows older than the window, so a job reported for next month appeared in an export of the last seven days; the invoice export compared only its lower bound the same way.

## [0.103.0] - 2026-12-30

### Fixed

- Every share and average in a report rounds a half the same way. Some pages divided in Python, where a half rounds to the even number, and others in SQL, where a half rounds away from zero, so the same figure could differ by one basis point depending on which page a manager read. `money.divide_rounded` is the one rule now.
- A month of crew hours is priced over the month rather than visit by visit, so three fifty-minute visits at one rate no longer come out a cent short of the same hours priced together.
- A folder given as the file to write says it is a folder, rather than saying the file already exists.

## [0.102.0] - 2026-12-30

### Fixed

- The dated balance a report reads now treats an invoice voided, or a credit note taken back out, as counted until the instant the day ends where the operator is. Compared by the UTC day part, one voided at half past midnight in Cairo was already out of the balance of the day it still stood on. Every statement that fills the shared balance rule passes that instant.
- The day an order went out, and the start day of a renewal, are checked rather than stored or parsed as typed, so a hand-written day is a message about the field and not a wrong lead time or a traceback.

## [0.101.0] - 2026-12-30

### Fixed

- A statement reads the day an invoice was voided and the day a credit note was taken back out where the operator is, so one voided at half past midnight in Cairo no longer disappears from the statement that should still show it. The invoice day a statement prints is read the same way.

## [0.100.0] - 2026-12-30

### Fixed

- The month a fix was closed in is read where the work happens, so a job closed just after midnight on the first no longer counts against the month that ended.
- The trouble list, the asset history, the last visit on a covered machine and the work-order export read the day of a stored timestamp where the work happens rather than its UTC text, and parts per job, losses, job margin, job mix and the unbilled page label a job with that day.
- A credit note raised with no day given is dated the operator's day rather than the UTC day of the clock.

## [0.99.0] - 2026-12-30

### Fixed

- The day and month buckets in the reports are now the day and month where the work happens. Shrinkage, quote age, unbillable hours by month, stock turns by month, callbacks by month, receipts by month, cover by month and crew hours by month all grouped by the stored UTC text, so a row booked just after midnight on the first counted against the month that had ended.
- The wait for an answer to a quote and the wait for a bill are counted in days where the customer and the work are, rather than between two UTC day parts, so a quote raised at half past midnight and answered two hours later is not a day of waiting.

## [0.98.0] - 2026-12-30

### Fixed

- Every time-boxed report now counts the days the manager named. Quote speed, first-time fix, billing lag, callbacks and the cost of coming back, price and reorder and stock turn, capacity and technician cost, parts margin and failures, cover value, asset cost, visit gap, technician parts, contract visits, quote margin, contract cover and warranty cost all matched the day part of a stored timestamp in UTC, so the first two hours of a Cairo day fell outside every one of them. `window.instants()` gives the two local midnights, and `narrow()` compares a timestamp column as it is stored when it is handed them.
- The warranty report judges cover on the day the call came in where the machine stands, rather than on the UTC day of the report.

## [0.97.0] - 2026-12-30

### Fixed

- A run can be told to replace a file that is already there. Every export refused a path that existed and the message only said to move the old file, so writing over yesterday's sheet meant a rename outside the tool; `--force` says it once for the whole run, and the backup honours it too.
- A backup written by a newer fieldmark is refused at restore, before the copy lands. The file verified, the database was replaced, and only then did the migrations meet a version they had never heard of.
- A percent or an underscore in a search is a character, not a wildcard. Searching for a part called 20% matched every record in the book.
- A rota day and a rota week run between two local midnights, so a visit at half past midnight in Cairo lands on the day it happens and in the week it belongs to.
- The fullest day a technician's capacity is measured against is counted where the work happens, so one Cairo day split across two UTC days no longer reads as two quieter days.
- Time-boxed reports count between the operator's midnights: crew, fix, promise, stock-move, response and contract-parts windows no longer cut at UTC midnight.
- The morning attention list reads a promise's due day where the operator is, so a promise due just after midnight is not shown a day early.
- The day a default day falls on is the operator's day: a report with no day named, an ordered-on stamp, an invoice's issue day and a shelf move all defaulted to the UTC date.

## [0.96.0] - 2026-12-30

### Fixed

- Every report that asks what day it is - cash, dso, warranty, renewals, retention, quote age, quote speed, billing lag, first-time fix, outlook, coverage gaps, reservations, suppliers, contract unbilled, visit gap, money, certificates - and the attention list now read today in the operator's zone instead of the UTC day.
- A report window now ends on the operator's own day. `FIELDMARK_TIMEZONE` says which zone that is, the store carries it, and `window()` reads today through `clock.local_day`, so a report run at half past midnight in Cairo no longer measures up to the day before.
- Taking equipment under cover or off it asks whether the contract is still open inside the write that changes the coverage, so a contract cancelled in between cannot take equipment on a cover that has ended.
- The three changes a live contract takes - a new promise, a new price, a new cadence - ask whether the contract is still open inside the write that makes the change, and a reprice reads the periods already billed in the same transaction, so a contract cancelled in between cannot take a change the book says has ended.

- The day a default day falls on is the operator's day: a report with no day named, an ordered-on stamp, an invoice's issue day and a shelf move all defaulted to the UTC date.
- A rota day is the two instants it runs between where the work happens, so a visit at half past midnight in Cairo lands on the day it happens rather than the evening before.
- The fullest day a technician's capacity is measured against is counted where the work happens, so one Cairo day split across two UTC days no longer reads as two quieter days.

## [0.95.0] - 2026-12-30

### Fixed

- The visit calendar reads today where the covered equipment stands, so a visit falling due at midnight in Cairo is listed on the day it is due rather than the day after.
- The tax a credit note hands back is worked out by the writer from the bill it credits, not passed in by the caller, so a note cannot return more tax than the invoice charged.
- A credit note takes its account off the invoice it credits rather than from the caller, so money taken off one customer's bill cannot be filed against another's books.
- Scheduling a job and reopening one now read what they guard inside the write: the technician still working here, the visit not being before the call, and the job still being the state the move starts from.
- A stock move reads the job's state and the part still being on the catalogue inside the write that lands it, so a job closed or a part retired in between cannot take stock the book has stopped selling.

## [0.94.0] - 2026-12-30

### Fixed

- A technician's cost rate reads their state inside the write that sets it, so a rate of nothing cannot land on somebody the rota had just taken on.
- Billing a contract period reads the contract, its price and its periods inside the transaction that bills them, so a reprice or a void landing in between cannot bill a fee the agreement no longer carried.
- Cancelling or expiring a contract reads the bill it has earned in the same transaction that closes it, so a period billed in between is not a fee the book can never ask for.
- Taking back a credit note and putting the invoice back to the state its balance says are one move, so a note cannot be reversed with the bill still reading paid.
- Planning a contract's visits looks for one already planned again inside the write, so two runs at once cannot plan the same day twice. The first look still keeps a repeated run cheap.
- A contract reaches its end date where the equipment it covers stands, not on the UTC day: a term ending at midnight in Cairo was still a day short of its end for the two hours London was behind, and the served-and-unbilled check read the same day.
- Promising parts to a job now asks every rule inside the write that makes the promise: the job's state, the part still being on the catalogue, and the van being on the road. Asked first, a job cancelled or a part retired in between still took the promise.
- A site's attended hours can no longer be narrowed past a visit already booked inside them. The rota refused a visit outside the window when it was booked and nothing asked again, so a window changed afterwards left technicians booked at hours the site says nobody is there.
- Sending a purchase order reads its state inside the write that sends it, so an order cannot go to the supplier twice under two dates.
- Accepting a quote and opening the job it authorises are one move: the two used to be separate writes, so a quote could be marked accepted with no order behind it.

## [0.93.0] - 2026-12-30

### Fixed

- Reversing a credit note and moving a contract between states now read what they guard inside the write: a second reversal overwrote the reason the first was reversed for, and two moves from one reading let a contract be cancelled and put back into force at once.
- Issuing and voiding an invoice now read the bill and the money standing on it inside the write that moves it. Read first, an issue could go out twice under two due dates and a payment or a credit landing in between was voided over.
- A part on a draft purchase order can no longer be retired. Only an order that had been sent counted, so the buyer could send a draft for a part the book had just taken off the catalogue and the receipt was refused with the money already committed.
- A stocktake measures against the balance it reads inside the transaction that writes the adjustment, and a transfer checks the part is still on the catalogue inside the write that moves it. A receipt landing between the reading and the write used to turn the difference into stock nobody counted.
- A technician's day can no longer be shrunk below what the rota already promises. The fullest day was read before the write, so a visit booked from the same reading passed the check and the day ended up promising more hours than the technician works.
- An asset's state and its meter are now read inside the write that changes them. Read first, two changes taken from one reading each passed: a meter could go backwards and a retired machine could come back into service.
- A quote's last day is now the day where the customer is. The lapsed-price check compared the quote's last day with the UTC day, so a quote that stopped standing at midnight in Cairo could still be sent and accepted for the two hours London was behind it.
- Hours booked in the small hours are no longer refused as work from a day that has not happened. The clock reads UTC, so an hour booked at 03:00 in Cairo compared its UTC day with the UTC day of a clock that was still on yesterday; both days are now read where the site is.
- A command that writes a file no longer replaces one that is already there. The exports and the two report pages that write a page opened the path and wrote, so a second run under the same name lost the first file with nothing to say so; they now refuse, the way the backup command already did.

## [0.92.0] - 2026-12-30

### Fixed

- The parts markup a job earns is now decided by the day the call came in where the machine stands, not the UTC day it was written down on. A call at half past ten at night in Cairo is stored as the day before, so a job on the contract's first day read as one from before it started and billed without the markup it had earned.

## [0.91.0] - 2026-12-30

### Added

- A job's move to a new state now reads the state it starts from inside the write that makes the move. Read first and written after, two moves from one reading each passed the state table, so a job could be cancelled and completed at once.
- A purchase order that has already been called off can no longer be cancelled again: the second call rewrote the reason the supplier was given. Receiving an order now reads its state inside the write that books the delivery, so two receipts cannot both pass the same reading and land the stock twice.
- A payment and a refund now read the invoice's balance inside the write that records them. Both read it first and then inserted, so two moves written from one reading each passed their check and the invoice ended up holding or returning money it never should have.
- A credit note now measures itself against the balance the writer reads, inside the transaction that writes it. The balance used to arrive as an argument, so two credits written from one reading each passed the check and the invoice came out owed less than nothing.

## [0.90.0] - 2026-12-30

### Changed

- `cli/report/service/contracts.py` gave up the money pages of one agreement to `cli/report/service/contract_money.py`: the fee served and unbilled, the contract margin, the parts under it, the visits and the gaps between them. No command, rule or number changed.

## [0.89.0] - 2026-12-30

### Fixed

- Cancelling a job now gives its visit back to the technician's day. The booking stayed on the rota, so the board showed a technician busy on work the customer had called off and the day refused the job that replaced it.
- The closed-contract rule now lives in one place, `ContractRepository.require_open`. The promise, price, cadence and coverage paths each answered it for themselves, and the promise path had the same check written twice; every path that changes a contract now asks the record once.
- A cancelled job no longer counts as open work on the machine's page. The history read `completed_at` as the only sign of a finish, so work the customer called off sat in the open count and the page disagreed with the job book about the same job.

### Changed

- `domain/inventory.py` gave up the catalogue and the shelves to `domain/inventory_catalogue.py`, `domain/technicians.py` gave up the certificates to `domain/technicians_certificates.py`, and `cli/report/warranty.py` gave up the certificate pages to `cli/report/certificates.py`. No command, rule or number changed.

## [0.88.0] - 2026-12-29

### Added

- A part that is still on an order that went out can no longer be retired. The stock was bought and on its way, so retiring left the delivery with nowhere to land and the order's money in nobody's book.
- A technician with visits still booked on the board cannot be taken off the rota. The day's dispatch reads the active technicians, so the visits disappeared from the plan and nobody was sent.
- A stocktake can no longer raise stock on the van of a technician who has left, the same rule the moves already ask.

## [0.87.0] - 2026-12-29

### Added

- A retired part can no longer be moved between places. Retiring takes it off the catalogue, so shuffling what is left keeps money on a shelf the book has stopped selling from; what remains is written off with a stocktake.
- A closed contract can no longer take a new SLA promise. A reprice already refused a closed contract and the promise path accepted one, so cover the book says has ended could be changed behind the customer's back.

## [0.86.0] - 2026-12-29

### Added

- Parts can no longer be promised off the van of a technician who has left. Stock was already refused onto that van, but a reservation made off it froze parts on a van nobody drives; the check is the same `_refuse_a_van_off_the_road` rule the moves use.

- The question "has this quote's price lapsed" was answered by three copies of the same date arithmetic, one in sending, one in accepting and one in withdrawing. It is one method now, `Quotes._price_has_lapsed`, and the settled check is one helper too, so the three paths cannot disagree about the day a price stops standing.

## [0.85.0] - 2026-12-29

### Added

- A van can no longer be opened for a technician who has left. Stock was already refused onto a leaver's van, but the van itself could be created for one, and the new check is the same `require_active` rule rather than a fourth copy of it.

- Equipment with open work under a contract can no longer be taken off its cover. The visit is attended and billed under that contract, so uncovering the machine left the job outside the promise it was booked against.

- A contract can no longer take a retired asset under cover. The contract promises visits, and the machine was one the customer had taken out of service, so the cover billed for work nobody would do on equipment that is gone.

- A job can no longer be opened against a retired asset. Retirement is final, and a job against it was planned, attended and billed for equipment the customer had taken out of service. The check sits in `AssetRepository.for_site`, with the site check it belongs beside.

- The rule that a site belongs to the account it is named with was written twice, in the quote and in the job. It lives once now, in `SiteRepository.for_customer`, and both paths inherit it.

- The rule that keeps a technician off the book when they have left was written three times, and one copy had drifted: a visit and a set of hours said "an inactive technician cannot be booked", a rota slot said "only an active technician takes visits" with a different payload. It lives once now, in `TechnicianRepository.require_active`, so a fourth path inherits it instead of writing a fourth copy.

## [0.84.0] - 2026-12-29

### Added

- An invoice with no lines can no longer be issued. It asked for nothing and still started the clock: it landed in the customer's inbox, aged into the arrears page at zero, and the money it should have carried was never billed.
- A stocktake can no longer count a retired part back in. Retiring says the book has stopped selling it, so what a count finds is a write-off to record rather than a balance to keep.
- A quote with no lines can no longer be sent. It went out asking for nothing, sat in the pipeline as undecided, and the win rate counted a decision nobody could make.

## [0.83.0] - 2026-12-29

### Added

- `report contract-parts` sets the parts fitted under each contract, at cost, against what the customer was charged for them, and shows the markup that was kept. The margin page folded parts into one cost figure, so a contract that fits parts at cost could not be told from one that earns its markup.

- A renewed certificate can no longer expire before the one already on file. A renewal typed with an earlier date left the technician reading as lapsed while the longer certificate still covered them, and the expiry page sent somebody to book a course they did not need.
- `report contract-margin` says what each contract billed over the window, what its work cost in labour at the technician's own rate and in parts at cost, and the margin that was left with its share. The contract page said what one contract earned; nothing put the bill against the cost of serving it, so a contract that pays for the van it fills could not be told from one that does not.

## [0.82.0] - 2026-12-29

### Added

## [0.81.0] - 2026-12-29

### Added

- A retired part can no longer take stock. A receipt after retirement put money back on a shelf the book had stopped selling from, and the stock value rose for something no job would be quoted.
- A technician can no longer be taken off the rota while their van still holds stock. Off the rota stops the van being planned, so the parts on it stayed counted, unsellable and unfitted, and the next stock count found them missing.

## [0.80.0] - 2026-12-29

### Added

## [0.79.0] - 2026-12-29

### Added

- A retired part can no longer be promised to a job. Retiring takes it off the catalogue, and a promise made after that was fitted from stock only still there because nobody had cleared the shelf.
- A job under a cancelled contract can no longer reserve parts. Cancelling ends the cover the job was booked under, so parts promised after it were fitted against a promise nobody pays for and their cost landed on a contract with no period left to bill.
- A purchase order can no longer be raised for a retired part. Retiring says the book will not sell it again, and ordering more put money back on a shelf nothing moves.
- A stock move that takes stock out can no longer carry a price of its own. The cost belongs to the receipt that brought the part in; a figure typed on an issue rewrote what the job was costed at and what the shelf still held, with no delivery behind it.
- A stock move can no longer be dated after today. `stock move --on` took any day: a receipt written for next week landed on the shelf at once, and an issue dated ahead cost the job stock that had not left. Both now wait for the day they happened, and today still lands.

## [0.78.0] - 2026-12-29

### Added

## [0.77.0] - 2026-12-29

### Added

- `quote withdraw` closes a quote whose price lapsed. It sat open for ever: the quote-age page kept it in the pipeline, the win rate counted it as undecided and the follow-up list kept asking for a call nobody would make. A quote whose price still stands is declined instead, because that is a decision the customer made.

- report quote-speed says how long each account takes to answer a quote, the slowest first, with how many came back signed and how many were answered inside a week. The quote-age page says how long the open ones have waited and the win rate says how many came back; when the answer comes is what a follow-up call is timed by.

- report technician-parts says what the parts on each technician's jobs cost, dearest per job first, with the jobs they led and the hours they booked. The parts page says what left the shelf and the technician page what the hours cost; which pair of hands is burning the shelf was the number a training conversation starts from.

- report cover-value says what each live contract earns for the machines it looks after: the estate it covers today, the fee spread over a year by its billing cadence, and what that comes to per machine, thinnest first. A fee that was fine for six machines is a different agreement once the estate has grown to sixteen, and the margin page measures the work rather than the promise.

## [0.76.0] - 2026-12-29

### Added

- `stock retire` takes a part off the catalogue, which the book had no way to do: a part that stopped being sold stayed on the reorder page forever. It is refused while any of it stands on a shelf or a job is promised some, because the valuation would keep the stock and nobody could find the line again to sell it.

- report part-failures names the parts fitted to the same machine more than once, the dearest first, with what they cost and when the last one went on. A part that keeps going back is a bad batch or a diagnosis that did not find the fault; the parts page says what moved and the callback page says which machines returned, and neither names the part.

- `technician set-capacity` changes the room a technician has in a working day, which could only be set when they were added. It refuses a capacity below what a day already on the rota promises, because the board would show the technician in two places at once.

- report capacity says how much of the team's paid-for time the book filled: the working days in the window, the room each technician had at their own daily capacity, the hours booked, the billable ones, and the two shares, emptiest first. The crew page says how many hours were booked and the scorecard what share could be billed; an hour nobody booked was the number a hiring decision starts from.

- report renewal-value says what the contracts ending soon billed over the last twelve months, worth most first, split between the contract's own fee and the work on top. The renewals page says which contracts end and how long there is to give notice; what walking away would cost was the number the meeting argues about.

- report technician-cost says what each technician's booked hours cost against what they billed: the hours, the cost at their own cost rate, the value of the billable ones, the margin and its share. The scorecard values the hours at what was charged and the margin page shares a job's money across the hands; what the hours cost was the missing half.

## [0.75.0] - 2026-12-29

### Added

- report contract-unbilled says how much contract fee the book has served and never asked for: for each live contract, the periods served, the ones no standing bill covers, what that cover was worth and when the first began. `report unbilled` lists the jobs that finished and never reached a bill; the cover running unbilled was the other half of the same question.

- `contract reprice` changes a contract's fee from a day. The fee is read off the contract each time a period is billed, so a change today would quietly reprice every period still unbilled behind it; the change is allowed only from the day the book has been billed up to, and a period already on a bill is refused.

## [0.74.0] - 2026-12-29

### Added

- report visit-gap says how long each contract went between visits, quietest first: the visits, the last one, the days since, the average gap and the longest. The cover page says how much of the estate the work reached and the plan page measures the visits promised; neither says how they were spaced.

## [0.73.0] - 2026-12-29

### Added

- report warranty-cost says what the warranty promise cost while it was standing: for each account, the jobs done on a machine whose cover ran to the day the job was reported, what they billed and what their parts and hours came to. The warranty page says which machines are covered and until when; the money the promise takes was the number nobody had.

- report quote-margin follows each accepted quote into the job it opened and sets the price agreed against what the work actually took, thinnest margin first. The win rate says how many came back signed and the revisions page says what the second round did to the price; neither says whether the price was any good.

- report callback-cost puts a figure on the return visits: for each account, how many jobs came back, what they billed and what their parts and hours cost, dearest first. The callback page counts them and the machine page names them; a return visit is usually attended without a bill, so the money it takes out of the margin was the one number nobody had.

- report asset-cost says what each machine billed and what it cost to keep: the jobs booked against it, the parts and hours they took, and what they left, the worst first. The replacement plan is written from that page, and the job list shows the same machine one visit at a time.

- report parts-margin says what each part actually earned on the jobs it was issued to: the units, the cost they carried when they left the shelf, the parts money the jobs were billed, and the markup that came out. The price list says what a part is meant to sell for and the receipt says what it cost; neither says what happened when one moved.

## [0.72.0] - 2026-12-29

### Added

- report fee-per-visit says what one visit under a contract is worth: the fee it earns each time, what attending it costs in parts and labour, and what each visit leaves. A contract with two visits and one with forty read the same on the yearly margin page, and they are not the same agreement.

- report billing-lag says how long finished work waited for its invoice, month by month: the days from the job closing to the bill going out, the worst one, and what those jobs were worth. A trade that bills a fortnight late lends the customer a fortnight of its own money every month.

- report first-time-fix says, for each technician, how many of the jobs they closed had to be attended again. The reopen trail says what was undone on paper and the callback page says which machines came back; neither answers the question about a person.

- report held-stock names the parts still reserved for jobs that never issued them, with the age of the hold and what it costs. A reservation takes the part off the free shelf when it is made, so a job closed without issuing it leaves money frozen where nobody can sell it.

- report days-to-pay reads every settled invoice in the window and says how long the money took, per account: the weighted days to pay, the slowest one, and the share paid after the due date. The aged page says what is late today; this says how late this trade's customers are, which is the number a cash-flow plan needs.

### Fixed

- A revised quote can no longer be given an expiry that has already passed. The revision is a new price, and one that stopped standing on the day it was written could not be sent or accepted: the customer would be handed a quote that is lapsed.

- A received order now lands on the shelf at the price the order was placed at, not at the part's catalogue cost. The shelf was valued at a figure nobody was charged, and a supplier's price rise or a good buy was invisible to the prices page because the receipt carried the catalogue cost instead of the invoice.

- A visit can no longer be promised under a contract that has been cancelled. The contract is what the visit is attended against, so the visit would have been priced at an agreement the customer no longer holds and the promise it answers no longer exists.

- A typed stock correction can no longer take a shelf below what a job is promised. The promise would stand with nothing behind it and the technician would arrive to find the shelf short; a stocktake that really found less is recorded with `stock count`, which says so on the record.

- A visit can no longer be booked outside the hours the site is attended. The promise clock counts only those hours on working days, so a visit booked for an evening when nobody is at the desk read as attended while the promise against it ran on; the hours are read in the site's own timezone.

- A return visit can no longer follow a cancelled job. A cancelled job was work nobody did, so nothing can have come back from it, and the callback page counted a return visit to a fault the trade never attended.

- An active technician's cost rate can no longer be set to nothing. A working hour that costs nothing is a hole in every margin: the jobs read as free labour and the page that says which work pays cannot see the cost. A rate of zero is for somebody who has left.

- A quote whose price has stopped standing can no longer be sent. The yes was already refused, but the quote could still go out after its own last day, so the customer read a figure the business no longer offers and the answer had to be a no.

- A contract cannot be expired while a period it served is unbilled. Expiring is the other way a term closes and it closes billing the same way, so the fee for the cover the customer already had would never be asked for.

- A contract's fee can only change from a period's own first day. The fee is charged for a whole period, so a change dated in the middle of one repriced the days before it as well, which is the quiet reprice the command exists to prevent.

- A contract cannot be cancelled while a period it has already served is unbilled. A cancelled term cannot be billed afterwards, so the fee for the cover the customer already had would never be asked for; bill up to today first.

- Stock promised to a job can no longer be transferred off the shelf that holds it. The reservation stood while the shelf emptied, so the technician arrived to find nothing and the job's parts were billed against stock that had gone somewhere else. The transfer is refused with what the shelf can actually spare.

- A billable hour can no longer be booked at a rate of nothing. The job then billed no labour and cost none, so the margin page read a job that was worked for free as a job that took no time at all; work given away on purpose is booked unbillable, which says so on the record.

- A part listed under one supplier can no longer be ordered from another. The order would have taken it from somebody who does not sell it, and the supplier's lead time, its price movement and its score would all have been written against the wrong name. A part shows its supplier now, which the book stored but never read.

- A quote line can no longer be priced at nothing. A zero line let a free giveaway be counted as a won quote worth nothing, and the job it opened billed zero hours and zero parts with no record of why; a giveaway belongs in the note.

- An account marked tax exempt is charged no tax, whatever the contract or the caller asks for. The flag was stored and read by nothing, so an exempt customer's invoice carried tax they do not owe and the filing counted tax the trade would have to hand back.

- An invoice with a credit note on it can no longer be voided. A credit note counts in the tax filing whichever invoice it corrects, and a void invoice counts in neither half, so voiding over a standing credit left tax handed back on a bill the book says never existed. Reverse the credit first.

- A job reported after its contract's term had run out is billed at the shelf price, without the contract's parts markup. The markup belongs to an agreement, and an agreement that had ended when the call came in is not one the customer is holding that day; the term running out without anybody marking the contract expired is how a book usually looks.

- A refund can no longer be dated before the money it hands back arrived. The cash page would have shown it leaving before it landed, and a statement for a day between the two would have held a refund the account never received.

- A visit can no longer be booked for a time before the job was reported. The response clock is measured from the report, so such a booking read as work that began before anyone called, with a negative lateness on the promise page and a technician on the board for a call that had not arrived.

- Stock can no longer be moved onto the van of a technician who is no longer active. A van is a shelf that travels with a person: stock put on a leaver's van left the warehouse books, counted as held, and was found again months later in a yard nobody looks at. Taking stock off that van still works, so the shelf can have it back.

- Hours written on a job for a day that has not happened yet are refused. Planning lives on the rota, which is read as a promise; a labour entry is what was spent. A future entry filled the utilisation page, cost the job in the margin and was paid as hours nobody had stood up for. The whole day of the entry is allowed, so work written up the same morning still lands.

## [0.71.0] - 2026-12-29

- report crew --by-skill gathers the booked labour under the skill it takes to do the work. A team with forty free hours and nobody holding the ticket has no room at all, and the person page shows the hours without saying what they can be sold as.

- report payments --by-band gathers the receipts by the size of each one. A book taking a few large transfers is a different collecting job from one taking hundreds of small ones, and every small one carries a fee.

- report parts-per-job --by-customer gathers the parts-heavy work under the account that paid for it. An account whose work is a parts business rather than a labour one is a price list to change and a shelf to review, and the job list shows the same thin margin six times.

- report contract-cover --by-month gathers the visits under the month the work closed. A year of visits all closed in one month is a contract swept at renewal, not an estate looked after.

- report trouble --by-month gathers the corrective work under the month it was reported. A month with twice the visits is a heatwave or a batch of bad parts, and a steady year hides it.

- report scorecard --by-month reads the same hours and closures month by month. A month whose hours held up while the billable share fell is a month the work changed shape.

- report methods --by-customer gathers the money that moved under the account it moved for, with the way each account pays. An account that transfers a month late and one that pays cash on the day are different customers, and a line per method cannot tell them apart.

- report stock-turn --by-month gathers what the work consumed under the month it consumed it. A month that consumed twice the usual is a month of breakdowns, and the annual turn is the same either way.

- report quote-age --by-month gathers the open quotes under the month they were priced. A month carrying a third of the pipeline is a month's quotes nobody answered, which is a follow-up problem rather than a pricing one.

- report prices --by-month gathers the receipts under the month they arrived, with what a piece cost that month. A general rise across the buying shows apart from one bad line.

- report job-mix --by-month gathers the closed work under the month it closed. A month that billed the same as the last and left less is a price list losing ground to parts, and a per-kind row shows the same average in both months.

- report retention --by-month gathers the accounts under the month they last bought in. Accounts whose last invoice all fall in one month left together, which is a price change or a lost contract.

- report callbacks --by-month gathers the return visits under the month the job came in, with the share of that month's work that came back. A month where a fifth of the jobs came back is a month of bad parts or new people.

- report response --by-customer gathers the answering speed under the account that rang. An account answered after its promise twice as often as the rest is a phone number nobody is watching, and a penalty clause reads exactly that.

### Fixed

- A quote whose validity has run out can no longer be accepted: the customer's yes would have bound the work to a price the business stopped standing behind. Revise the quote first, and the yes records the new price.
- A job can no longer be opened with a reported time more than a month ahead: a year typed wrong made a work order that was never late, kept the backlog's oldest age at zero and answered a response promise nobody made.
- report profitability and report margins no longer crash when asked for JSON: their rows are records with the money as numbers, so a script reads figures and the table formats them for a reader.
- report response no longer crashes when none of the jobs in the window carried a response promise: the promised minutes of a priority with no promise are zero, not a missing number.

- report response --by-customer gathers the answering speed under the account that rang. An account answered after its promise twice as often as the rest is a phone number nobody is watching, and a penalty clause reads exactly that.

- report promises --by-customer gathers the resolution promises under the account they were made to. An account whose work is missed twice as often as the rest of the book is a promise nobody can staff, and the priority page cannot name it.

## [0.70.0] - 2026-12-29

- report outlook --by-month gathers the promised money under the month it falls in, with what is due in, what is committed out and the net. A month where the orders going out are larger than the invoices coming in is a month the book is funding the buying.

- report technician-days --by-month gathers the working days under the month they fell in. A month with half the usual days is a month of holidays or a month nobody wrote the day down, and a timesheet is checked against exactly that.

- report fixes --by-month gathers the closures under the month the job was closed, with the share that held. A month where a fifth of the closures came back is a month whose fixes did not hold, and a per-person page cannot say so.

- report supplier-score --by-month gathers the buying under the month it was ordered, with what arrived and how much of it came inside the promise. A month where half the deliveries ran late is a promise that did not hold, and a yearly average cannot show it.

- report given-away --by-month gathers the unbillable time under the month it was worked. A month that stands out is a job nobody decided to bill; an even spread is a rate card that never covered the work.

- report variance --by-month gathers the stocktakes under the month the count happened. Shrinkage that lands in one month is a count that went wrong; the same money spread over every month is a leak.

- report stock-moves --by-month gathers the traffic under the month it crossed the shelves. A month with half the usual traffic is work issued off the books and a month with twice of it is a stocktake, and the ledger never says which.

- report write-offs --by-month gathers the losses under the month they were written off. A loss that lands in one month is a count that went wrong; the same money spread over a year is a leak nobody looked for.

- report margins --by-customer gathers the contract margins under the account that holds them. Three contracts that each look fine and together lose money read as one line instead of three.

- report lead-times --by-month gathers the deliveries under the month they arrived, with the share that came inside the promise. A supplier average over a year hides the month where nothing arrived on time.

- report unbilled --by-month gathers the missing bills under the month the work closed. A book whose unbilled work all closed in one month lost an invoice run, and the account view cannot show that.

- report crew --by-month gathers the team's hours under the month they were booked. A per-person page says who is busy; the month page says which month's hours could not be billed.

- report overdue --by-month gathers the late money under the month it was due, oldest month first. The age page says how bad the money is; the month page says which month the book stopped collecting.

- report variance --by-reason gathers the adjustments under the reason the counter wrote on them. A window whose losses are all damage is a handling problem and one that is all not-found is a door, and the part and place views cannot tell them apart.

- report write-offs --by-part gathers the losses under the part that kept disappearing, with how many places it went from. One part gone from four rooms under four reasons is not four accidents, and the place view can only show four lines.

## [0.69.0] - 2026-12-29

### Added

- report credits --by-band gathers the credit notes by how much each one took off. A note a month for a few pounds is a rounding habit; one note for a thousand is a quote that was wrong, and the list gives both the same weight.

- report trouble --by-band gathers the repeat offenders by how often they came back. Twenty machines seen twice is a maintenance plan; three seen six times is three replacements waiting for a signature.

- report warranty --by-month gathers the machines losing cover under the month their cover ends. The quarter that takes six machines out of cover is the quarter to ask for the money in, and the dates on their own do not say that.

- report given-away --by-customer gathers the unbillable time under the account it served. Work quietly given away is either a relationship worth keeping or a contract sold too cheap, and the difference matters at renewal.

- report price-list --by-supplier gathers the price list under the supplier the part came from. A shelf where everything from one place sells at a twentieth is a supplier to negotiate with or to leave, and the per-part list makes the reader work it out line by line.

- report dispatch --by-skill gathers the day's room under the skill it takes to use it. A team with forty free hours and nobody holding the ticket has no room at all, and the board cannot say so.

- report variance --by-part gathers the adjustments under the part that kept coming out wrong. A part wrong in three places is a shelf label problem or a supplier short-shipping, and the place view shows the same fault three times without connecting it.

- report write-offs --by-location gathers the losses under the place they went missing. A van that loses stock every month is a person to talk to and a warehouse that does is a door to fix, and the reasons do not tell them apart.

- report orders --by-band gathers what is on order by how late it is. By supplier it is who to ring; by lateness it is whether the buying is broken or the month was unlucky.

- report accounts --by-band gathers the accounts by how much they owe. The age view says how late the money is; the size view says how much of the book is one phone call away from being a problem.

- report retention --by-band gathers the accounts by how long they have been silent. A month of it is a nudge and a year of it is a win-back, and the state labels cannot say how deep the silence goes.

- report renewals --by-customer gathers the endings under the account that has to say yes. A renewal is won in one conversation with one account, and a diary of contracts cannot arrange that conversation.

## [0.68.0] - 2026-12-29

### Added

- report warranty --by-category gathers the machines losing cover under the kind of equipment they are. Six chillers out of cover in one quarter is a capital conversation, and six of anything else is a different one.

- report prices --by-supplier gathers the price movements under the supplier who charged them. A buyer who can say four parts from the same place went up a fifth in six months has something to negotiate with, and no per-part list makes that case.

- report job-mix --by-priority gathers the closed jobs under the promise each one carried. A book that makes its margin on callouts at a critical priority charges for being woken up; one that loses money there pays for the privilege.

- report contract-cover --by-band gathers the contracts by how much of their estate the window's work reached. One that touches most of what it covers and one that bills for an estate nobody has walked round are different books, and the per-contract list cannot say how many of the second there are.

- report callbacks --by-site gathers the return visits under the place they happened. The same caretaker, the same plant room, the same walk back to the van: that is the visit worth arranging before the customer asks for it.

- report certificates --by-name gathers the certificates by the permission they grant. When every ticket of one kind runs out in the same month, the answer is one course for six people, and the list ordered by technician hides it.

## [0.67.0] - 2026-12-29

### Added

- report backlog --by-month gathers the book under the month the work came in. A month that took in forty jobs and closed thirty-eight is a team keeping up; one that closed twenty is a month carried into the next.

- report backlog --by-status gathers the open book under the state each job sits in. Age says how long the work waited and priority says how much it matters; the state says whose turn it is.

- report stock-moves --by-part gathers the traffic under the part that moved. The ten parts carrying most of it are the ones worth a second supplier, a bigger shelf or a call about the price, and no shelf view can name them.

- report uncovered --by-site gathers the machines with no contract behind them under the place they stand. Four machines in one building is one quote and one conversation, and the machine list scatters it down the page.

- report reorder --by-band gathers the buying list by how long the shelf lasts. A week of emergencies and a month of ordinary replenishment are different cheques, and the list of parts cannot say which one is being signed.

- report job-margin --by-band gathers the technicians by the margin their work kept. The ranking is a conversation; the bands say whether the whole team sells work at a margin worth having, which is a pricing problem rather than six conversations.

## [0.66.0] - 2026-12-29

### Added

- report losses --by-band gathers the losing jobs by how much of the bill they lost. A handful of disasters and a habit of selling under cost are different books, and the list of jobs cannot say which one this is.

- report revisions --by-band gathers the revisions by how far the price moved. A deal that takes three rounds and comes out cheaper is a discount given late, and one that comes out dearer is work that was underpriced to begin with.

- report warranty --by-site gathers the machines losing cover under the place they stand. Per account it is a letter; per site it is a visit, and four chillers in one building is one conversation with one caretaker.

- report plan --by-customer gathers the planned visits under the account whose contract promised them. One contract says whether a promise was kept; per account it says whether a customer is being looked after across everything it signed.

- report callbacks --by-band gathers the machines by how much of their work came back. One machine at half is a machine; a dozen at a tenth is a way of working, and the list of machines cannot say which it is.

- report certificates --by-band gathers the certificates by how much cover is left. The month view says when the renewals are due; the bands say how much of the rota is at risk today, and a lapsed certificate is a job that cannot legally be given out.

## [0.65.0] - 2026-12-29

### Added

- report quote-age --by-band gathers the open quotes by how long they have been waiting. A quote that has sat for three months is not a maybe, it is a decision nobody made, and the last band is what that indecision is worth.

- report payments --by-method gathers the money received under the way it arrived. What share of the till is cash decides whether a banking run is a nuisance or a risk, and it is the first figure a bank asks for.

- report credits --by-month gathers the credit notes under the month they were issued. One a month is a typo and four is a quoting or a pricing problem, and a flat list of them says neither.

- report refunds --by-month gathers the money handed back under the month it went out. A month that hands back a fifth of what it took is a month to look at the work behind, and no single refund says that.

- report renewals --by-notice gathers the endings by how much room is left to give notice. A contract that ends in March on ninety days' notice was lost in December, and a calendar of end dates cannot say that.

- report contract-cover --by-customer gathers the contracts under the account that bought them. One contract at a time says whether a promise was kept; per account it says whether a customer is getting what it pays for across everything it bought.

- report warranty --by-customer gathers the machines losing cover under the account that owns them. A date per machine is a maintenance diary; per account it is a letter and a budget line.

## [0.64.0] - 2026-12-29

### Added

- report dispatch --by-priority counts the waiting jobs under the promise each one carries. The waiting list is worked down worst first; the counts say whether the morning holds one late callout or twelve.

- report crew --by-band gathers the technicians by how much of their time could be billed. A total of hours says the team was busy; the bands say whether they were busy on work somebody pays for.

- export job-mix --by-customer writes one row per account instead of one per kind of job.

- report job-mix --by-customer gathers the closed jobs under the account that paid for them. The kind view says what sort of work pays; the account view says who does, which is the thing worth knowing before a renewal letter goes out.

- export outlook --by-party writes one row per party rather than one per movement, so the week can be worked through as a list of people to ring.

- report outlook --by-party gathers the window under the party on the other side of it. A week of dates is a handful of conversations once the party is the subject, and the parties always add up to the movements they came from.

- report tax --by-rate files each tax rate apart: a standard rate, a reduced one and an exempt line are three filings, and one total hides which of them the money came from. The credit notes are spread across the rates of the invoice they correct, so the parts still add to the whole.

- report methods --by-month splits each way of paying into the months it moved in. The method view answers a reconciliation question and the month view a trend question; a book that had a good month on one method and a bad one on another cannot be read from either alone.

- report revenue --by-customer gathers the window under the account the billing came from. A month per row says whether the year is getting better; the accounts say who is carrying it, and which of them bills well and pays badly.

## [0.63.0] - 2026-12-28

### Added

- report promises --by-band gathers the priorities by how many of their promises were kept. A priority per row says where the promise stands; the bands say how much of the promise book is kept at all.

- report response --by-band gathers the priorities by how often their promise was missed. A priority per row says where the promise stands; the bands say how much of the work is answered outside it at all.

- report suppliers --by-band gathers the suppliers by how much of the window's buying is still owed to them. A supplier per row says who to pay; the bands say how much of the month is carried on a promise rather than on a shelf.

- report backlog --by-priority gathers the open book under the priority each job carries, with the oldest job in each level. The age bands say how old the work is; the levels say whether the promise being broken is the one with a penalty on it.

- report overdue --by-age gathers the late invoices by how late they are. The list is a chasing sheet; the bands say how much of the money owed has been owed too long, which is what a bad-debt provision is made from.

- report price-list --by-band gathers the price list by the margin each part carries. A part per row is a line to reprice; the bands say how much of the shelf is sold at a margin that would not cover a second visit.

- report margins --by-band gathers the contracts by the margin they left, the losing ones first. The ranking says which contract to look at; the bands say how much of the contract book is losing money.

## [0.62.1] - 2026-12-28

### Changed

- `cli/report/books/stock.py` split into `stock.py` and `books/planning.py` (cover, the buying list, the prices), and `cli/report/team.py` split into `team.py` and `cli/report/shape.py` (the days, the mix, the job margin). Both had grown past five hundred lines, which the quality check counts.

## [0.62.0] - 2026-12-28

### Added

- report technician-days --by-band gathers the technicians by how full their average working day was. A name per row says whose diary is thin; the bands say how much of the capacity the book uses at all.

- report gaps --by-customer gathers the contract periods that came due and were never billed under the account they belong to. Per contract the list says which fee went unbilled; per account it is the call.

- report turnover --by-band gathers the parts by how long their cover would last. A part per row says what to stop ordering; the bands say how much of the money in the store is committed to parts that will not move this quarter.

- report quote-win --by-band gathers the accounts by the share of their decided quotes they won. An account per row is a name to ring; the bands say whether the pricing wins the work at all.

- report prices --by-band gathers the parts by how much their cost moved between the first and the last receipt. A part per row says which line to reprice; the bands say whether the shelf carries a general rise or a handful of lines.

- report supplier-score --by-band gathers the suppliers by how often they deliver inside their own promise. A name per row is a call to one supplier; the bands say how much of the buying rests on a promise that holds.

## [0.61.0] - 2026-12-28

### Added

- report parts-per-job --by-band gathers the jobs by what the parts were marked up. A job per row says what one call-out cost; the bands say whether the parts carry the job at all.

- report revisions --by-status gathers the revisions under the state the new version is in. A revision per row says what changed; the states say whether prices are moved up before an acceptance or down to win one.

## [0.60.0] - 2026-12-28

### Added

- report uncovered --by-criticality gathers the machines carrying no contract by how much a failure would hurt. The list says which machine to chase; the levels say whether the uncovered estate is the equipment that matters or the equipment nobody worries about.

- report stock-turn --by-band gathers the families by how often the work consumes them. A family per row says which shelf to look at; the bands say how much of the money in stock is standing still.

- report given-away --by-band gathers the technicians by the share of their time they gave away. A name per row is a conversation about one person's week; the bands say how much of the day goes unbilled in the trade, which is a pricing decision.

## [0.59.0] - 2026-12-28

### Changed

- `domain/reporting/money.py` split into `money.py`, `unbilled.py` and `outlook.py`. The module had grown to almost seven hundred lines, and it held three different questions: what a job cost, which closed jobs were never billed, and what the next few days are already promised to bring in and pay out.

### Added

- report lead-times --by-band gathers the suppliers by how far past their promise they delivered. The list names who slipped; the bands say how much of the buying depends on a promise the supplier keeps.

- report fixes --by-band gathers the technicians by the share of their closures that held. A name per row is a conversation with one person; the bands say how much of the closing record is solid.

- report scorecard --by-band gathers the technicians by the share of their hours that could be billed. One page per person is what a supervisor reads; the bands answer whether the day is written down as it is worked.

- report profitability --by-band gathers the accounts by the margin they left: losing, thin, fair, healthy. The ranked list says which customer to look at; the bands say how much of the book is losing money, which is the difference between one bad account and a price list that stopped covering the work.

- report orders --by-supplier gathers what is still on order under the supplier who owes it, the latest first, with the orders, the late ones and the money waiting. The list is a chasing sheet; by supplier it is one phone call.

- export open-orders takes --by-supplier, writing one row per supplier.

## [0.58.1] - 2026-12-28

### Changed

- The import list in `domain/reporting/__init__.py` is written one line per module where the names fit, instead of one per name. The file is a table of contents, and it had grown past five hundred lines purely by listing what the package offers.

## [0.58.0] - 2026-12-28

### Added

- report trouble --by-site gathers the repeat offenders under the site they stand on. Per machine the list says which unit to replace; per site it says which building is the problem, and six machines failing twice is a different decision from one failing twelve times.

## [0.57.0] - 2026-12-28

### Added

- report certificates --by-month gathers the certificates running out under the month they end, with how many people they take off the rota. One by one the list is a reminder; the month where four end is a booking decision made weeks earlier.

- report renewals --by-month gathers the contracts running out under the month they end in, soonest month first, with what keeping them all is worth and how many are past their notice date. The list is a diary; the months say which one asks for the conversation.

- report payments --by-month gathers the money received under the month it arrived, newest month first, with the count, the total and the average payment. The list says who paid; the months say whether what is arriving is steady or one good week holding up a thin quarter.

- export payments takes --by-month, writing one row per month.

- report refunds --by-method gathers the money handed back under the way it left. The list is what happened, in order; the methods are the bank's question, because a card refund and a cash refund are the same loss and a different morning's work.

- export refunds takes --by-method, writing one row per way the money went back.

## [0.56.0] - 2026-12-28

### Added

- report accounts --by-age gathers the accounts by how late their oldest unpaid invoice is. A per-customer row is what a credit controller works; the bands say how much of the money owed has been owed too long, and whether the book is drifting or one account is.

- export accounts writes one line per customer out as CSV, or one line per band of debt age with --by-age. The report exports also moved out of cli/export.py into cli/export_reports.py, because the module had crossed a thousand lines.

## [0.55.2] - 2026-12-28

### Changed

- `cli/report/team.py` split into `cli/report/board.py` (dispatch, renewals, trouble) and `cli/report/coverage.py` (contract cover, quote age, quote win, scorecard). The module was the largest in the tree at 770 lines; the commands and their options are unchanged, and the files over five hundred lines are now three instead of five.

## [0.55.1] - 2026-12-28

### Changed

- The stock movement report moved out of `cli/report/books/stock.py` into `cli/report/books/traffic.py`. The module had crossed five hundred lines, and the quality check counts how many files do: one more file over the line costs more than the convenience of one module.

## [0.55.0] - 2026-12-28

### Added

- report warranty --by-band gathers the machines by how much cover they have left: lapsed, this month, this quarter, later. A list of expiry dates is a diary; the bands say how many machines lose their cover before the quarter is out.

- report variance --by-location gathers the stocktakes under the place the count happened. Per part the report says which stock to look at; per place it says which room, and a van that keeps losing one part is a different problem from a store that loses a little of everything.

- report callbacks --by-customer gathers the return visits under the account that paid for them. Per machine a callback is a maintenance note; per account it is the question the customer asks, which is whether the work they paid for held.

- export callbacks writes the return visits out as CSV, one row per machine, or one row per account with --by-customer.

- report stock-moves --by-location gathers the traffic under the shelf or van it crossed. Read by kind the report says what the work was for; read by place it says where the work is, and a warehouse that only receives is a store while a van that only issues is a day out.

- export stock-moves writes the traffic out as CSV, by kind, or by place with --by-location.

- report plan --by-band gathers the contracts into three bands by how well their planned visits were kept, worst first, with the visits due and the late ones in each. A per-contract row tells a planner what to chase; the bands tell a manager how much of the promise slipped.

- export plan writes the plan adherence out as CSV, one row per contract, and --by-band writes the bands instead.

- report retention --by-state gathers the accounts by the state the report gave them, worst first, with the accounts in each, the money they were worth and the longest silence. A list of names is a call sheet; the states answer how much of the book has gone quiet.

- export retention writes the same account rows out as CSV, so the call sheet can be worked from a spreadsheet. It takes the same window and the same quiet filter, and --by-state writes one row per state instead.

## [0.54.0] - 2026-12-28

### Changed

- The stock exports moved out of `cli/export.py` into `cli/export_stock.py`: the module had crossed a thousand lines, which is where the quality check starts counting against the repo. The commands are the same commands, on the same group.

## [0.53.0] - 2026-12-28

### Added

- `report stock-value` takes `--by-kind`, which gathers the value by the kind of place holding it: a warehouse is a stock and a van is a day's work already loaded, and reading them together hides how much money sits on wheels.

- `report credits` takes `--by-customer`, which gathers the credit notes under the account they were raised against, biggest first: a credit list is a list of decisions, and by account it says whether one customer keeps being credited.

- `report refunds` takes `--by-customer`, which gathers the money handed back under the account that received it, biggest first: a refund list is a list of events, and by account it says whether one customer keeps being given money back.

- `report payments` takes `--by-customer`, which gathers the money received under the account that sent it, biggest first. A list of receipts is what a bookkeeper posts; the gathered rows answer who actually pays.

## [0.52.0] - 2026-12-28

### Added

- `report quote-age` takes `--by-customer`, which gathers the open quotes under the account that has not answered, with the oldest and the value. A list by age is the desk's working page; gathered by account it says whose answer is holding the pipeline up.

- `report write-offs` takes `--by-reason`, which gathers the losses under the reason written on them, dearest first. A list of write-offs says what went missing; the reasons say whether it is breakage, theft or a count that keeps being wrong.

- `report certificates` takes `--by-technician`, which gathers the certificates under the person who holds them with the soonest expiry and the lapsed count. Gathered by person it says whether one technician carries the whole compliance risk.

## [0.51.0] - 2026-12-28

### Added

- `report losses` takes `--by-customer`, which gathers the losing jobs under the account that paid for them. A list sorted by loss answers which jobs went wrong; the same rows by account answer whose price does not fit.

- `report parts-per-job` names the closed jobs the parts ate: what the parts cost, what was charged for them, what share of the bill they were and the markup on them. The job page answers one job at a time and the mix page averages by kind; neither says which jobs are the parts-heavy ones.

- `export parts-per-job` writes those jobs out as CSV.

## [0.50.0] - 2026-12-28

### Changed

- The stock pages of `report` moved out of `cli/report/team.py` into `cli/report/books/stock.py`: the module that answers a service manager's monthly questions was over a thousand lines and still growing. The commands are the same commands, registered on the same group.

## [0.49.0] - 2026-12-28

### Added

- `report given-away` prices the unbillable time per technician at the rate it was booked at, with the share of their hours it came to. The crew page keeps billable minutes apart from the rest and the scorecard turns the difference into a percentage; neither says what the hours would have earned.

- `export given-away` writes that time and its value out as CSV.

- `check` gained three more rules: a machine under two live contracts, a contract still active after its last covered day, and a quote marked accepted with no job behind it. Each is a record the book can contradict on its own.

- `export check` writes what the check found as CSV, so a long list can be worked through away from a terminal.

- `report stock-turn` annualises the value the work consumed against the value the shelves hold, family by family, so a ninety-day window and a year can be read side by side. It reads `stock_turnover` rather than counting again, so a family figure is the sum of its parts.

- `export stock-turn` writes those family turns out as CSV.

- `report job-margin` with `--by-technician` answers whose work pays for itself: the money each closed job billed is shared across the technicians who booked time on it in proportion to their hours, with the parts and the labour each share carried. The split is stated on the page, because a figure divided by a rule is only as good as the rule.

- `export job-margin` writes those shares out as CSV.

## [0.48.0] - 2026-12-28

### Added

- `report supplier-score` puts the money and the delivery record of each supplier on one line, with the share of deliveries that arrived inside the promised days. A supplier who is cheap and late costs more in stock cover than one who is dearer and on time, and neither the spend page nor the lead-time page says so alone.

- `export supplier-score` writes those scores out as CSV.

- `report technician-days` counts the days each technician booked work on, with the visits, the jobs and the hours each day carried. Forty hours in four long days and forty hours across fifteen short visits are the same number on the crew page and a different week in the diary.

- `export technician-days` writes those days out as CSV.

## [0.47.0] - 2026-12-28

### Added

- `report quote-age` lists the quotes still waiting for an answer with the days each has waited, and what the open pipeline is worth. A quote that has sat for three months is not a maybe, it is a decision nobody made, and the price on it may no longer be the price.

- `export quote-age` writes the open quotes and their ages out as CSV.

- `report contract-cover` reads a contract against the estate it covers: how many machines, how many the window's work reached, the share reached, and the high or critical machines nobody opened. `report uncovered` names the machines with no contract at all; the quiet risk is the other half, the machine that is paid for and never visited.

- `export contract-cover` writes every covered machine with its visits, as CSV.

## [0.46.0] - 2026-12-28

### Added

- `report job-mix` costs the window's closed work by kind and priority, with the margin on each group and the average each job left. The contract and customer margins answer the relationship; this answers which kind of work to chase, and it reads every job through the same `job_cost` the job page uses.

- `export job-mix` writes those groups out as CSV.

- `export cover` writes that run-out list out as CSV.

- `report cover` turns days of cover into the day the shelf is empty, the part that goes first at the top. `report turnover` answers what the shelves are worth and lists dead stock with it; a buyer in the morning needs the other question, which is what runs out and when.

## [0.45.0] - 2026-12-28

### Added

- `export quote-win` writes the per-customer quote record out as CSV.

- `report quote-win` asks the quote question one customer at a time: what was priced for them, what they accepted, what they turned down, what is still open, and the share of decided value they said yes to. A customer who declines nine quotes in ten and one who is simply slow look identical in a book-wide count.

## [0.44.0] - 2026-12-28

### Added

- `export scorecard` and `export price-list` write the two pages out as CSV, because a manager reads the hours and the margins in a spreadsheet and both were only ever printed to a terminal.

- `check` gained three rules over the work rather than the money: a technician booked on two jobs in the same hour, an invoice whose due date falls before the day it was issued, and parts fitted to a job that was later cancelled. Each is a record the book can contradict on its own, and each names the record so it can be opened and fixed.

## [0.43.0] - 2026-12-28

### Added

- `report scorecard` puts the hours and the closing record on one line per technician, with the billable share, the value of the labour and what an hour came to. It reads `report crew` and `report fixes` rather than counting again, so it cannot disagree with the two pages it joins.

### Fixed

- `report crew` valued labour at sixty times the money: the query multiplied minutes by an hourly rate and never divided by the hour, so every value on the page was wrong by that factor while `report job` beside it was right. The division lives in one constant now, and both read it.

- `report reorder` is the buying list: how fast the work consumes each part, the days of cover that leaves, the quantity worth ordering against the supplier's lead time and a target, and what that costs. A part the work will run out of before a delivery lands is on it whether or not it has reached its reorder point, and a part that needs buying with no supplier is named separately instead of silently dropped.

- `export reorder` writes that list out as CSV.

### Changed

- `purchase suggest` now takes its quantities from the same rule the buying list shows, instead of ordering twice the gap to the reorder point. Two rules for one question meant the order and the report printed beside it could disagree, and the buyer had no way to tell which was right.

- `report unbilled` gathers the work nobody billed under the account it belongs to, largest first. Sorted by date the same rows read as a list of slips; gathered by customer they answer the question a manager asks, which is whose account stopped being invoiced.

- `check` gained a rule for an invoice more than thirty days old with nothing collected on it, because a bill that old with no money against it is not a slow payer, it is a bill that fell out of the collection run.

### Fixed

- The at-stake figure on `report unbilled` was in the table and missing from the JSON, so a script reading the report could not see the one number the table is sorted and summed by. It is a field on the row now, in both the job and the customer view.

- `report price-list` prices the whole catalogue against what each part cost and lists the worst margin first, because a price set against last year's cost is a loss on every unit sold and nothing else in the book says so. `--thin` keeps the parts under ten percent, which is the band where that kind of stale price hides before it turns negative.

- `stock add-part --allow-below-cost` is the way to say so that the refusal always promised: the book already refused a part priced under its cost "without saying so" and gave nobody a way to say it, so a buyer pricing a loss leader on purpose had no route through the command.

- `export outlook` and `export lead-times` write the two working lists out: what
  is expected in and out over the next days, and how long each supplier took.

- `report outlook` says what the book already promises in both directions over
  the next days: invoices due with what is still owed on each, and orders
  already placed dated by the lead time their supplier promises, with the net.
  It is not a forecast of new work, and it says so.

- `report lead-times` says which suppliers are slower than they promise: the
  orders that arrived in the window, the average days they took, the worst one
  and the days over the promised lead time.

- `report credits` and `report refunds` take `--by-reason`, which groups the money
  given back by the reason written on it, biggest first, with the count and the
  tax. The reasons are free text, so a book that writes "goodwill" two ways shows
  two rows: that is the book's own inconsistency and hiding it would be worse.

## [0.42.0] - 2026-12-28

### Added

- The architecture map names the gap report next to the others, because a report
  nobody can find in the map is a report the next person writes again.

- `check` flags a closed job that no live invoice billed, which is the rule the
  new `report unbilled` exists for: the work is done, the customer has had it,
  and nothing in the book says the bill was ever raised.

- `report methods` reads the cash one way of paying at a time: what came in,
  what went back out and the net on each method, which is how a bank statement is
  reconciled.

- `export unbilled` and `export gaps` write the two leak lists out: the closed
  jobs nobody invoiced, and the contract periods that came due and were not.

- `report gaps` names the contract periods that came due and were never billed,
  per active contract, with the count and the oldest missing period. It names
  the periods rather than pricing them: a period's fee is what the contract says,
  and a report that invented a figure would be wrong on every contract whose
  price changed.

- `report unbilled` names the closed jobs nobody invoiced, with the hours they
  took, the parts they used and what the work was worth, oldest first. A job
  credited back to nothing counts, because the work is unpaid either way.

## [0.41.0] - 2026-12-28

### Added

- `report losses`, `report write-offs`, `report prices`, `report turnover`,
  `report suppliers`, `report orders` and `report retention` are named in the
  architecture map, each with the question it answers, because a report nobody
  can find in the map is a report the next person writes again.

- `report retention` says which accounts went quiet: the day each was last
  invoiced, how long ago, what it was worth in the window, and whether it is
  active, quiet or dormant, with `--quiet` for the ones worth a call. Losing a
  customer is quiet, which is why it needs a report.

- `export losses` and `export write-offs` write the two money leaks out: the
  jobs that cost more than they billed, and the stock that went missing with the
  reason recorded on it.

- `report write-offs` says what went missing off the shelves and what it cost:
  every adjustment that took stock away, with the reason recorded on it, and the
  totals by reason. The reason is the only explanation anybody will ever have.

- `report losses` names the closed jobs that cost more in parts than they
  billed, worst first, with the loss and what was billed. A job that took parts
  and never raised an invoice is the clearest loss in the book, and the busiest
  week hides it.

- `report prices` reads the receipts and says which parts got dearer: the cost
  on the first receipt in the window against the cost on the last, the change,
  and what is still on the shelf at that cost. `--dearer` keeps only the rises.

- `stock receive --cost AMOUNT --on DATE` records what a delivery actually cost
  and the day it arrived. Until now every receipt took the catalogue price and
  the day the command was run, so a supplier's price rise never reached the book.

- `report aged` takes `--by-customer`, which turns the arrears into one row per account with a
  column per age band, largest debt first, with the totals of every band under
  it. The band view answers how late the money is; this one answers who owes it.

## [0.40.0] - 2026-12-28

### Added

- `export turnover` and `export open-orders` write the two stock review files:
  what the work consumed with the cover it implies, and every order that has not
  arrived with the day it was due.

- `purchase send --on DATE` records the day an order actually went out, which
  the lead time and the lateness of the order are both counted from. Without it
  the day was whatever day the command was run.

- `report orders` lists what has not arrived: the supplier, the state, the day
  it went out, the day the promised lead time says it was due, how many days
  late it is and what it is worth, with `--on DATE` to read the book as it stood.

- `export suppliers` and `export purchase-orders --status STATE` write the buying
  ledger out: who the business buys from, and every order with the day it went
  out and the day it arrived.

- `report turnover` reads the shelves the other way round: what the work
  consumed in the window, what is still there, the money tied up in it and the
  days of cover the rate implies, with `--still` for the parts that did not move
  at all. A part that never moves has no cover figure, because dividing by
  nothing is not a number a buyer can use.

- `report suppliers` answers the other half of the money question: what was
  bought from each supplier in the window, what arrived, what is still
  outstanding and how many orders are still open with them, biggest first.
  A cancelled order counts for nothing.

## [0.39.0] - 2026-12-28

### Added

- `invoice show` lists the credit notes against the invoice, in the text and in
  the record, with the amount credited. A view that hides them explains a
  balance nobody can reconcile.

- `report overdue` reads the whole book when no customer is named: every invoice
  past its due date, oldest first, with whose it is, how many accounts are behind
  and how much is owed. A credit controller asks that question once a week, and
  the per-account answer was the only one there was.

- `export stock --out FILE` writes what is on the shelves, one line per part and
  shelf, with `--location` for one of them: the file a stocktake is reconciled
  against.

- `report stock-value` takes `--parts`, which lists the same money one line per part and shelf,
  with `--location` to read one shelf, and totals the units, the cost and the
  retail under it. The location table answers how much is in the warehouse; this
  answers where that filter is and what it cost.

- `report stock-value --location CODE` and `report stock-moves --kind KIND`
  narrow the two stock reports, and the totals follow what is left.

### Fixed

- No database file is committed. A probe that pointed a command at a bare name
  left three SQLite files in the tree, and a `git add -A` nobody read put them in
  a commit; a test now reads the head of every tracked file and refuses one.


- A report with rows in it answers in JSON. `report tax`, `report aged`,
  `report quotes` and `report stock-moves` asked for the row object rather than
  its fields, so an empty book parsed and a real one raised "not JSON
  serializable". The rows are records now, with names a script can read, and
  `rota find` had the same fault with a pair of technician and minutes.


- A wrong value handed to any option is a refusal, not a stack trace. A walk
  over every option with a number of minus one and a day of the thirteenth month
  now holds that, so the class of defect that `--days 0` and `--until 2026-13-45`
  belonged to cannot come back unnoticed.

## [0.38.0] - 2026-12-28

### Added

- `export workorders` takes `--customer` and `--days` as well, so one account's
  jobs or one month's can be handed to a spreadsheet.

- `export invoices`, `export payments` and `export credits` take `--customer` and
  `--days`, the way `export refunds` already did: a reconciliation is one
  account or one window, not the whole book.

- `check` looks for three more money records an older book can hold: a payment
  dated before the invoice it settles, a credit note dated before its invoice,
  and a refund on a void invoice. All three are refused when written now, so a
  book that holds one was written before the guard.

- `check --rule NAME` runs one rule on its own, and a name the check does not
  know is refused with the list of names it does know. After fixing one thing a
  person wants that rule quiet, not the whole book again.

## [0.37.0] - 2026-12-28

### Added

- `report revenue` and `report earned` total the window they show: billed,
  credited, collected, refunded and kept, and what was earned against what was
  invoiced.

- `report aged` totals what is owed in each age band and in all of them,
  `report overdue` says how many invoices and how much, `report quotes` carries
  the share accepted, and `report stock-moves` totals the moves, the units and
  the cost.

- The reports about equipment, cover, renewals, labour and stock adjustments
  carry their counts in the JSON record as well: uncovered and lapsed, expiring
  certificates, renewals at risk and what they are worth, repeat offenders and
  their labour, team hours, and the cost of a variance.

- The service reports carry their counts in the JSON record too: promises kept
  and missed, callbacks as a share of the work, plan adherence, jobs that stayed
  closed, and how a revised quote moved the price.

- `check` and `find` carry the count they found in the JSON record: findings and
  the rules they break, matches and the kinds they are.

- `report backlog`, `report stock-value` and `report cash` carry their totals in
  the JSON record: open jobs and the oldest one, stock at cost and at retail, and
  the money that came in, went out and stayed.

- `report accounts` and `report tax` carry their figures in the JSON record:
  billed and owed for the window, and the tax charged, credited and due. The
  line under the table used to be a sentence a script could not use.

### Fixed

- Payment terms and a preventive cadence cannot go backwards:
  `customer set-terms --days -5` was accepted and set a term nobody can meet.

- A day that is not a day is refused in words instead of a stack trace.
  `report aged --until 2026-13-45` and `report overdue` raised a bare
  `ValueError`; both read the day through the same helper every other report
  uses, so the message is the same one everywhere.

- The reference tables are checked against the parser: a flag the page names
  that the command does not take is now a failing test, so a renamed option
  cannot leave the page sending a reader to an error message.


- A window of no months is refused the same way `--days` is: `report cash`,
  `report revenue` and `report earned` had the same bare `ValueError` behind
  `--months 0`.

- A window of no days is refused by the option rather than by a stack trace.
  `report payments --days 0` raised a bare `ValueError` out of the command, so
  the operator got a traceback instead of being told the number is wrong. Every
  `--days` under `report` and `export` now has a floor of one.

- An export writes a zero as a zero. Every field went through `value or ""`, so
  a tax of zero, a quantity of zero and a false flag all landed as an empty cell
  and a spreadsheet read "no tax charged" as "nobody said".


- A report that prints a table and then a sentence about it answers with one
  document: the sentence is a note on the rows rather than a second document
  after them. Nineteen reports could not be parsed at all, and `report accounts`
  printed its summary before the JSON, so even the first document was gone.

## [0.36.0] - 2026-12-28

### Added

- `report cash` answers the bank's question rather than the accountant's: what
  came in, what went back out, and what each month kept. A payment counts on the
  day it was received and a refund on the day it went back, and a void invoice
  is left out of both because the charge it took money against never stood.


- `invoice show` prints the refunds against the invoice and what it still holds,
  and the JSON record carries both, because that is the figure the next refund
  is measured against.

- `export refunds --customer CODE` and `--days N` write one account's money back,
  or one window of it, which is the file a reconciliation asks for.

- `report credits --customer CODE` reads one account's credit notes, and
  `--include-reversed` shows the notes that were taken back out, which a month
  being reconciled may need to see.

- `report payments --customer CODE` and `--method METHOD` read one account's
  receipts, or one way they arrived, which is the shape a reconciliation
  question comes in.


- `scripts/fresh_venv.py` builds a virtual environment from nothing, installs
  the package with every extra it declares, and runs the suite in it. It is a
  gate of the release script now, because the environment a package is written
  in is not the environment it is installed into: a library that happens to be
  present, or an extra nobody declared, passes every other gate.

### Fixed

- One command answers with one JSON document. Nineteen reports printed a table
  and then a total, each in its own envelope, so a script that parsed the output
  stopped at the first document and never saw the figure under the table.

- A payments, refunds or credit-note list keeps its total in the JSON record,
  not only in the text under the table: the total is why the list was read.

- `report cash` and `report revenue` carry their net figure in the JSON record,
  not only in the printed table, so a script reads the same number a person
  reads.

## [0.35.0] - 2026-12-28

### Fixed

- A release that is killed mid-bundle leaves a lock file behind, and the next
  release refuses to run because of it. The lock is cleared when it is stale.

## [0.34.0] - 2026-12-28

### Fixed

- The release bundle replaces the one before it instead of being appended to, so
  a bundle is one release and not the history of every release.

## [0.33.0] - 2026-12-28

### Build

## [0.32.0] - 2026-12-28

### Fixed

- `import --json` prints one JSON envelope whether it succeeded or failed. A
  failure used to print the error as text after the envelope, so a script that
  parsed the output read half a document.

- A job's labour value is rounded once, at the total, instead of once per stint.
  Three stints of 33.3 minutes used to round to three times the same penny and
  drift away from the hours actually worked.

- The README counts the reports the parser holds. It said thirty-three while the
  parser held thirty-seven, because four reports had been added and the sentence
  nobody tested had not.

### Build

- The PyYAML the workflow test reads is declared, so a clean environment runs the
  whole suite.

## [0.31.0] - 2026-12-28

### Fixed

- A credit note takes the earning down in the month the note was issued, not the
  month of the invoice it credits. An accountant reading a month needs to see the
  money the business expected to keep after every note written in it, and a note
  written in December against an October invoice belongs to December's report.

### Changed

- The months `report earned` prints are called credited months rather than
  credits, which is what they are.

## [0.30.0] - 2026-12-28

- The monthly pack a service manager sends carries a MONEY BACK section, so a
  page that explains a balance explains the money that went back out of it.

- The refund command's JSON record carries the amount refunded and what the
  invoice still holds, which is the figure the next decision needs.

- `report refunds` totals the money that went back per method, because the bank
  statement the list is checked against shows one figure per method.

- `check` flags two more money cases an older book can hold: a payment on a
  void invoice, and a refund above the money received on its invoice. Both are
  refused when written now, so the only way to find one is to look.

- `export payments --out FILE` and `export credits --out FILE` write the two
  ledgers the money reports read, so a spreadsheet can be reconciled against
  them without going through the reports.

## [0.29.0] - 2026-12-28




- `check` flags a refund dated before its invoice. The rule refuses one now, so
  the only way to hold one is an older book, and a book that old still needs
  saying.

- `report earned --contract CODE` reads one agreement's earning on its own.

- `export refunds --out FILE` writes the money that went back as CSV, the way
  every other ledger in the book can be written out.


- A refund could be dated before the invoice it came off went out, so a
  statement for a day in between showed money leaving an account that had
  nothing on it yet. Refunds now fall on or after the day the invoice was
  issued, as payments and credits already do.

- `report payments` says what it kept as well as what it took: the refunds in
  the window and the net under them, so a list of receipts is never read as
  money the business still has.

- `report revenue` says what the month kept: a REFUNDED column and a CASH
  column that is the money received less the money handed back. A month that
  took 200 in and gave 150 back used to read as a good month.

## [0.28.0] - 2026-12-28

### Changed

- `docs/runbook.md` says what to do when money has to go back: what to read
  first, the command, the day rule, and why a refund opens the balance again.


- `CONTRIBUTING` says how a release that outlasts its call is finished with
  `--reuse-gates`, and what makes a recorded gate log stand for this commit.

## [0.27.0] - 2026-12-28

### Added

- The release script records each gate against the commit as it passes, in
  `.git/fieldmark-gates.json`, and `--reuse-gates` takes those results when they
  are for this exact commit, with the digest that commit produced, no older than
  thirty minutes, and no gate missing. A release that outlasts the call that
  started it can be finished by a second call without running the gates twice,
  and a log from another tree, an edited log or a stale one runs them again. No
  gate is skipped and none is weakened; the same tests run to the same numbers.

## [0.26.0] - 2026-12-28

### Added

- `scripts/complexity.py` counts the branches in every function, the way `radon`
  would without taking on a dependency for one number, and the suite refuses a
  function over fifteen paths. The heaviest in the package is the statement
  builder at fifteen; the rest are under it. An `assert` is not counted: it is
  a claim that either holds or stops the run, not a path a caller can take.

## [0.25.0] - 2026-12-28

### Changed

- `report earned` takes a credit note off the earning as well as off the bill,
  in the month the note was issued: a credit cancels revenue that was booked, so
  the correction belongs in the period it reached the books, whichever month the
  invoice it corrects belongs to. The report shows EARNED, CREDITED and NET
  EARNED, and says the rule under the table, so the correction is never folded
  silently into a fee. Two tests hold it: a note in the same month as its
  invoice, and a note issued against a bill from an earlier month.

- A test pins the dated reports against a refund: on a day before the money went
  back the customer owed nothing, and from that day they owed what was handed
  back, in both `report aged` and the statement.

- A test pins that a void invoice takes no refund: a bill that never stood never
  held money, so nothing can go back off it.

- `docs/architecture.md` names `billing_payments.py` and `reporting/refunds.py`,
  which the map was missing.

- A test pins the statement's refund line: the payment and the refund together
  have to come to what the customer actually paid, and the balance has to say
  so.

- The four longest functions in the package are steps now: a contract's terms
  are checked in `contracts.checked_terms` and its row written by `_insert`, a
  job's references are checked in `_checked_site`, the billing window of a
  contract range is `contract_terms.billing_window`, and the tax statement is a
  module constant. No function in the package, the tests or the scripts is over
  80 lines.

## [0.24.0] - 2026-12-28

### Changed

- The two longest tests in `tests/test_money_book.py` were 91 and 85 lines: the
  book with every case on it and the random run of moves are builders now
  (`_a_book_with_every_case`, `_make_moves`), so each test is the question it
  asks and no function in the suite is over 80 lines.

- `tests/test_reporting.py` was 1,080 lines and `tests/test_cli_export.py` 816,
  and both are two modules now: one for the reports that answer about a
  contract and its jobs, one for the reports that answer about the work, and
  one for the commands that write records out against one for the rest of the
  surface. The job builders they share are in `tests/support.py`. No test file
  is over 800 lines and the count is unchanged at 686.

- `tests/test_money_interactions.py` was 1,981 lines and is five modules now:
  `test_money_interactions.py` for one invoice with a payment, a credit and a
  void on it, `test_money_reports.py` for every list and report that reads the
  money, `test_money_days.py` for a balance as it stood on a day,
  `test_money_contract_billing.py` for the fee a period earns, and
  `test_money_book.py` for one book carrying every case at once. The book they
  build is in `tests/support.py`, so the four modules share one builder instead
  of four copies of it. The largest test file is 592 lines.

## [0.23.0] - 2026-12-28

### Fixed

- A release cut off at the time limit left git's bundle lock behind, and every
  later release then wrote no bundle at all while reporting success. The lock is
  cleared with the old file now.

- The release script wrote its bundle over the one from the release before it
  only when git felt like it: git refuses to overwrite a bundle, so a release
  could leave an older history in place and say it had written a new one. The
  old file is removed first now.


- The suite needed PyYAML to read the CI workflow and never declared it, so a
  clean virtual environment failed two tests that pass on a machine where the
  library happens to be installed. It is in the development extras now, which is
  where a test-only dependency belongs.


- The README said thirty-three reports while the parser held thirty-seven: four
  reports had been added and the sentence nobody tested had not. A test counts
  the reports in the parser now and holds the README to the number.


- `import` printed plain text before the JSON envelope, and a file missing a
  column printed a sentence and exited 2 with no JSON at all, so
  `fieldmark --json import parts --from file.csv | jq` could not parse what it
  got. Every import prints one envelope now, failures included, and the missing
  column comes back as a typed error on stderr with its field named. One older
  test read that refusal from stdout; it reads stderr now, which is where a
  typed error belongs.


- A job's billable value was rounded one stint at a time and the results added,
  so a run of short stints lost the cents the hours hold: three stints of twenty
  minutes at 1.00 an hour came to 0.99 instead of 1.00. The minutes and the money
  are added up first and the total is rounded once.


- `BillingService.outstanding_cents` answered with the whole total of a void
  invoice, while every report left void invoices out. The balance rule is the
  same rule in Python as `not_void_sql` is in SQL now, so asking the service
  gives the figure the reports show.

- A property test walks random sequences of payments, credits, reversals and
  voids on one invoice and checks after each one that the status is what the
  balance says and that the book-wide totals are the sum of the invoices. It
  found the void balance above on its first run.

- Stock was valued at the part's price as it stood when the report ran, so a
  supplier raising his price raised the value of everything already on the
  shelf: three filters bought at 10.00 became worth 60.00 the moment the
  catalogue said 20.00. The cost is recorded on the move now
  (`stock_moves.unit_cost_cents`, migration 21), the ledger is the only thing a
  valuation reads, and a price change moves nothing that was bought before it.
  Rows written before the migration carry the part's cost at upgrade time,
  because nothing recorded it then.

- A contract billed in ranges could only ever be billed for the first range of
  each period. Billing the 1st to the 10th of March recorded the whole of March
  as invoiced, so the other twenty-one days were refused for good: a customer
  billed weekly paid for one week a month. The record now holds the days the
  range actually charged, and a range that starts mid-period charges the part
  it covers.

- The same split could come out a cent off. Each slice was rounded on its own,
  and a 450.00 month of thirty-one days billed as four weeks and three days came
  to 449.99. The share of a whole is measured from the whole's own first day now
  (`contract_terms.prorate_slice`), so however a period is cut the slices add up
  to exactly its fee. The tax a credit note hands back was the same subtraction
  written twice and now reads the same function.

- A payment could be dated before the invoice went out, and a statement for
  that day then showed nothing at all: the invoice was not in the window yet
  and the money was counted nowhere. Money and credits now have to be dated on
  or after the day the invoice was issued, which is when the bill became real.

- `CreditNotes.tax_for_invoice` is gone: nothing called it, and it summed every
  credit note on an invoice, reversed ones included.

### Added

- A refund left the invoice it came off marked paid with nothing owed: the
  book claimed money it had given away. Money handed back is money the invoice
  no longer holds, so the balance opens again by the amount refunded, the
  status follows it, and every report that reads a balance follows too. The
  statement shows the refund as a charge back on the account, which is what it
  is: the payment and the refund together have to come to what the customer
  actually paid.

- `report refunds --method METHOD` reads one way the money went back, which is
  how a bank line is reconciled.

- `report refunds --customer CODE` reads one customer's money back, which is
  what a statement question usually needs.

- `report refunds` lists the money handed back in a window, with the total and
  a total per method, the way `report payments` lists the money that came in. A
  refund against an invoice voided since is left out: the bill it was against
  never stood.

- `invoice refund` records money handed back to a customer (migration 23). The
  book had a record of money coming in and none of it going out, so a customer
  who overpaid or was owed a refund had no path at all: a credit note says the
  bill was wrong, which is a different thing from the money leaving the bank.
  A refund is refused above what the invoice still holds, which is money
  received less money already handed back; a credit note cannot fund one,
  because crediting a wrong bill does not put money in the till.


- `report earned` says what each month earned against what it billed. A year of
  cover billed in March used to count as a year of revenue in March; a line now
  records the days it pays for (`invoice_lines.covers_from`/`covers_to`,
  migration 22, backfilled from the period rows a contract invoice already
  wrote), and the fee is spread over those days a month at a time. The cents are
  divided with `money.allocate`, so the months add back up to the fee.

### Changed

- `cli/report/service.py` was 263 lines and is a package now: `contracts.py`
  answers what one agreement promised, earned and used, `jobs.py` answers for
  one job, one month and what is overdue.

- `cli/report/books.py` was 277 lines and is a package now: `arrears.py` keeps
  what is owed and the statement, `takings.py` the quotes, the revenue and the
  tax, `rankings.py` the credits, the payments and who earns what.

- `cli/purchase.py` was 266 lines and is a package now: `suppliers.py` keeps
  who the business buys from, `orders.py` the orders and what comes back on
  them. Its command names are pinned by a test.

- `cli/contract.py` was 315 lines and is a package now: `terms.py` drafts a
  contract and reads a term, `coverage.py` says what it covers, `lifecycle.py`
  holds the moves, and `shared.py` the one way a contract is found. Its command
  names are pinned by a test.

- `cli/stock.py` was 331 lines and is a package now: `parts.py` keeps the
  catalogue and what it is worth, `places.py` the warehouses and vans,
  `moves.py` everything that moves stock. Its command names are pinned by a
  test too.

- `cli/workorder.py` was 353 lines and is a package now: `jobs.py` opens,
  lists and shows a job and the visit that follows one, `lifecycle.py` moves it
  through its states, `labour.py` puts hours on it. The commands are the same
  ones, and a test pins the group's command names so a split cannot lose one.
  This is a structural split, not a rename: the 250-line p90 the quality score
  measures is over, and a module over it is split on its own rather than folded
  into another.

- The test floor rises from 523 to 567 functions: the suite grew this round and
  the floor only ever goes up.

- `report tax` labels its turnover column `NET OF TAX` instead of `NET`, because
  `report revenue` uses `NET` for billed less credited and the same word in two
  reports for two different figures is how a reader ends up comparing them. The
  number did not change; the label says which number it is.

### Added

- Migration 20 adds `invoices.voided_at`, and voiding an invoice records the
  day it left the book. The dated rules read it: an invoice voided since still
  stood on a day before the voiding, so the account report, the ageing, the
  overdue list and the statement all keep it there. The test that pins it fails
  on the previous rule with `assert 0 == 17000`. Until now the only trace was the status, so a statement
  read for a past month could not tell an invoice voided last week from one
  voided before that month began. The column is recorded and tested here; the
  dated rules read it in the release after this one, because that change moves
  the day a report binds and deserves its own commit and its own tests.

### Fixed

- A statement or a balance read for a past day dropped every credit note that
  had since been reversed, so re-sending last month's statement gave a
  different answer from the one that was sent. The dated rules ask whether a
  note stood on the day being read - `LIVE_CREDIT_AS_OF_SQL` in SQL,
  `CreditNote.stood_on(day)` in Python - so the past stops moving. The test
  that pins it fails on the previous rule with a February statement reading
  `USD 170.00` where the note that stood then left `USD 160.00`.

- Two credit notes on one invoice could hand back one cent more tax than the
  invoice charged: each note rounded its own share of the tax, and 50 cents off
  a 100.00 invoice at 19% returned 10 + 1891 instead of 1900. The share is
  measured on the running total now - `credit_tax` takes what standing notes
  have already taken off - so any split returns exactly the tax, and a full
  credit still returns all of it. The test that pins it fails on the previous
  arithmetic with `a split at 50 returned 1901`.

- Six `workorder` and `rota` commands read a mistyped instant with a bare
  `parse_instant`, so a wrong `--at` reached the operator as
  `ValueError: Invalid isoformat string`. They read it through `parse_moment`
  now, which names the field and the shape.

- `quote raise` answered a mistyped `--line` with
  `ValueError: not enough values to unpack`. The line is read through one
  `_quote_line` now, which refuses a line that is not
  `KIND:DESCRIPTION:QUANTITY:PRICE` and a quantity that is not a whole number,
  naming the line the operator typed.

- Three commands answered a bad argument with a traceback instead of a
  refusal. `customer add` and `purchase add-supplier` let a one-character code
  through to the database, which refused it with an `IntegrityError`, and
  `rota day`, `rota week`, `rota find` and `plan generate` parsed a mistyped day
  with a bare `date.fromisoformat`, which raised a `ValueError`. A code now
  carries the shortest length its own table accepts, checked where the operator
  can read the reason, and every command that takes a day reads it through one
  `parse_day` that names the field. Found by the new whole-surface walk.

### Added

- `tests/test_every_command.py`: the test reads the parser, builds the shortest
  legal argument list for every leaf from the command's own declared
  parameters, runs all of them on a settled database, and asks for an answer -
  a legal exit code and a message. A traceback is a failure. The first run found
  the three commands above, which no test had ever run from the top. A second
  walk seeds a small book (a customer, a site, an asset, a contract, a
  technician, a shelf, a part, a supplier, a job) and passes real references, so
  the domain runs too: 71 of the commands answer with a result there, and the
  rest answer with a refusal rather than a crash. The book it seeds lives in
  `tests/conftest.py` as the `seeded_book` fixture, so a test that needs a
  customer, a site, an asset, a contract, a technician, a shelf, a part, a
  supplier and a job asks for it instead of writing the ten commands again.

### Fixed

- An invoice a credit note partly settled stayed marked `issued`, so its status
  disagreed with its own balance: a report reading the status saw a bill
  nothing had come off. The status is one rule now, `status_for_balance`, used
  by a payment, a credit and a credit taken back, so the three roads cannot
  leave the invoice saying different things. The test that pins it fails on the
  previous commit with `assert 'issued' == 'part_paid'`.

### Added

- Every invoice on that book also has to add up: its lines are its subtotal, and
  its subtotal and its tax are its total.

- A third money invariant: asked about the same past day, the account report,
  the ageing and the statement give one answer, and a payment made after that
  day does not touch it.

- Two money invariants on one book: crediting an invoice in full hands back
  exactly the tax it charged, to the cent, and a payment and a credit leave the
  same balance and the same status whichever came first. Both pass on this
  tree; they are here so a change to the balance rule has to keep them true.

- A leap February is prorated by its own days: a February 2028 period bills 15
  days of 29 at exactly half the month, which a thirty-day month would have
  billed short. The rule is calendar-based already; the test keeps it that way.

- Every money report is now run through the command line on a book holding a
  customer, a site and an asset - accounts, aged, overdue, revenue, tax,
  payments, credits, margins, profitability, stock value, stock moves, backlog
  and promises. A report that cannot run on an ordinary book is not a report,
  and the CLI layer is where that shows.

## [0.22.0] - 2026-12-27

### Added

- `report margin --days N [--until DATE]`: measure a contract's margin over a
  run of days instead of the whole agreement, on the same two sides as every
  other margin - the day the invoice went out for the money, the day the job was
  reported for the parts and the hours. `--until` on its own is refused: a
  window with no start would quietly mean "everything ever", which nobody asked
  for. `report job` keeps no window, because a single job's margin is its own
  arithmetic and a day range there would drop the hours worked outside it and
  report a margin the job never had.

- `tests/test_entry_point.py`: the console script is run the way a user runs it,
  in a subprocess on `python -m fieldmark`, and its answer is compared with the
  in-process answer for two core paths. It also pins the exit codes the rest of
  the world reads: a refused command leaves 2 from both `python -m fieldmark`
  and the installed script, and `fieldmark healthcheck` leaves 1 on a database
  that is not there, which is what the Docker HEALTHCHECK and CI read. A
  `__main__` that calls `main()` without `raise SystemExit` makes every failure
  look like a pass; this tree already raises it, and the test now keeps it that
  way. Every other CLI test calls `main(args)`,
  so a defect in the entry point itself - a wrong module, a missing
  `raise SystemExit`, an exit code swallowed on the way out - would have passed
  all of them.

### Added

- Three tests for answers the reports gave without one being asked: a month
  report asked for zero months raises instead of returning an empty book, a tax
  year that ends before it began has no quarters, and the monthly pack says
  "none" in the time section when nobody worked. `revenue.py` is at 100% now.

- `tests/test_money_interactions.py::test_the_book_agrees_on_every_case_at_once`:
  one book carrying every case at once - paid in full, part paid, credited, a
  reversed credit and a void - read through the account report, the ageing, the
  statement, the payment list, the credit list and the month-by-month revenue.
  The figures have to agree, so a case one report counts and another forgets
  shows up as a disagreement instead of a number nobody checked.

- `tests/test_money_rules.py`: four guards that read the source and fail if a
  query sums credit notes or payments without reading a rule, or if the invoice
  status rule or the void rule is written out anywhere but its own home. The
  four leaks this round came from copies, not from wrong ideas, so the copies
  are what the tests watch. A query that forgot the rule was dropped into
  `revenue.py` to check the guard bites, and it failed at once.

### Changed

- The rule that a void invoice is out of the book entirely - it never collected
  money, never owes any, and the period it covered is billable again - is one
  function now, `not_void_sql(alias)` in `domain/billing_reads.py`, filled into
  the ten queries that ask it, including the two in one query that joins
  invoices twice under two aliases. A void bill can no longer stay in one
  report's figures because that query spelled the condition out differently.
  A test reads the same book through the payment list, the credit list, the
  revenue report and the checks, so a query that loses the rule fails.

- The invoice statuses that count as money owed are one rule now,
  `LIVE_INVOICE_SQL` in `domain/billing_reads.py`, filled into every report
  that asks the question instead of written out again in each query. Sixteen
  copies of the same three statuses in the reporting package are one, so a
  report can no longer stop counting a paid invoice by forgetting one of them.
  `tax.py`'s unused `LIVE_STATUSES` tuple went with them, and the margin
  measurement in `profit.py` reads the same rule instead of its own tuple.

- `tests/test_money_interactions.py::test_the_sql_balance_and_the_service_balance_agree`
  now works the expected balance out from the invoice, its credit notes and its
  payments before it touches the shared SQL rule, so a balance that forgets the
  credits fails on the arithmetic. It used to reach the shared fragment first,
  which meant that on a tree without the fragment it failed on a missing import
  and proved nothing about the number.

### Fixed

- The customer statement showed a reversed credit note as money off the bill,
  so the balance it printed was lower than the balance every other report
  agreed on. `CreditNote.stands` is the rule in Python, the twin of
  `LIVE_CREDIT_SQL`, and the statement reads it. The new whole-surface test
  fails on the previous commit with the statement printing `USD 177.30` where
  the book owed `USD 192.30`.

- `scripts/release.py` trusted the text of `git status` for "is the tree
  clean", and that answer comes from the index's stat cache. It now refreshes
  the index and compares the worktree and the index against HEAD, so a tag
  cannot land on a tree holding work that was never committed. Two tests pin
  it: one asserts the refresh happens first, the other builds a real
  repository, changes a file and puts its mtime back, and the release refuses.

- `report revenue` counted a reversed credit note as credited money, month by
  month, so the net for a month read lower than the book. The month list and
  the credited total read `LIVE_CREDIT_SQL` now, like the rest of the money
  rules. The test that pins it fails on the previous commit with
  `assert 1000 == 0`.

- A reversed credit note still cut every margin in the book. `report margin`,
  `report job`, `report profitability` and `report margins` summed the credit
  notes on an invoice without asking whether a note still stood, so a note
  entered in error and taken back out left the contract and the job looking
  less profitable than they were. The margin measurement and the job cost read
  `LIVE_CREDIT_SQL` now, like every other money rule. The test that pins it
  fails on the previous commit with `assert 16000 == 17000`.

- `report overdue` showed a reversed credit note as money received. The dated
  balance rule left it out, but the "paid" column beside it was a second copy of
  the same arithmetic that did not, so an invoice could read `paid USD 10.00`
  with the whole total still owed. The dated settlement is one rule now,
  `SETTLED_AS_OF_SQL`, and the dated balance is built from it, so the two
  figures cannot disagree. The test that pins it fails on the previous commit
  with `assert 1000 == 0`.

### Added

- `report tax --until DATE`: file tax for part of a year. Nothing issued after
  that day is counted, on either side of the book, and a quarter that starts
  after it is not printed, so a quarter still in progress cannot be read as a
  quarter with no tax due.

- `report stock-moves [--days N] [--until DATE]`: what actually moved on the
  shelves in the window, grouped by what it was for (receipt, issue, return,
  adjustment), with the quantity and the value at cost. Stock value answers
  "what is here"; this answers "what happened", and it counts the traffic that
  a balance cancels out to nothing.

- `invoice reverse-credit CREDIT-NUMBER --reason TEXT`: take a credit note back
  out of the book because it was entered in error. Migration 19 records the
  reversal and why; the note stops counting in the balance, in `report credits`
  and in `report tax`, and the invoice it was written against goes back to the
  state its balance says, so one that the credit had settled does not stay
  marked paid. The condition that a credit still stands is one fragment,
  `LIVE_CREDIT_SQL`, so no rule can count a reversed note by forgetting it.

## [0.21.0] - 2026-12-27

### Fixed

- `report utilisation` and `report crew` counted hours on a cancelled job as
  billable. The day was spent, so they still count as booked, but nothing can be
  billed for a job that was withdrawn. The rule is one SQL fragment,
  `BILLABLE_MINUTES_SQL`, so the two reports cannot drift apart on it.

### Added

- `report statement --until YYYY-MM-DD`: the account stops at that day, so a
  statement sent at the end of a month does not show a payment that arrived
  after it. Without the option the account runs to today, as before.

### Changed

- Tests that were pinning a defect, and what they said before. A test that
  holds a bug still in place is worse than no test, so each one is named with
  the number it used to assert:
  - `test_a_completed_job_is_billed_from_its_hours` asserted a labour line with
    quantity 120 and unit price 17,000, so quantity times unit price came to
    2,040,000 against an amount of 17,000. It asserts 1 x 17,000 = 17,000 now.
  - `test_a_contract_period_is_billed_with_its_tax` billed to 2026-06-01 and
    expected three periods, which only worked because the range end was read as
    the morning after. It bills to 2026-05-31 for the same three periods.
  - `test_a_partial_period_is_prorated` expected 23,226 cents from a range ending
    2026-04-01; the same sixteen days are asked for as 2026-03-16 to 2026-03-31.
  - `test_a_void_invoice_is_not_debt_and_its_credit_is_not_revenue` and
    `test_a_void_invoice_owes_no_tax` credited an invoice and then voided it,
    which is now refused. They void an uncredited invoice, and a separate test
    asserts the refusal.
  - `test_the_account_balance_agrees_with_the_statement` paid on 2026-03-05
    against a clock frozen at 2026-03-02, which only passed while the balance
    was read as of today. The payment is dated inside the clock now.
  - `test_the_pipeline_runs_the_security_lint_and_can_fail_on_it` asserted that
    `continue-on-error` appeared nowhere in the workflow, which forbade the
    informational duplication report the programme asks for. It asserts that
    every gate which judges correctness is blocking, and that the duplication
    step is the one allowed to fail.

### Added

- `report revenue` counted a payment recorded against a void invoice as
  collected, and gave its month a row. A void invoice was never a sale, so
  neither its money nor its month counts now.
- `report overdue --customer REF --until YYYY-MM-DD`: the overdue list read as
  the book stood that day, from the same dated balance rule.
- `report aged --until YYYY-MM-DD`: the same buckets, read as the book stood on
  that day, so a debt that was owed then is still reported then.

### Fixed

- `report accounts` read the balance as it stands today, whatever `--until`
  said, and an invoice paid since dropped out of the count entirely. The
  balance is now measured on the window's last day: only payments received and
  credits issued by then count, and an invoice paid later still shows what it
  was owed at the time.

### Changed

- Duplication, measured honestly: 27.06% filtered, 45 repeated six-line blocks,
  28 near-duplicate pairs. Of the 45 blocks, 13 are nothing but import headers
  (`from __future__` plus the same two or three imports in every module), which
  no refactor can remove without merging modules, and the rest are the shared
  shape of a report command and its table. The real copies went: the money
  columns and the ranking table, the window options, the window a query is
  narrowed by, the ranking itself, the measurement behind every margin, and the
  setup of fourteen money tests. The ceilings in `scripts/duplication.py` are
  untouched and no file is excluded.

### Changed

- The two document lists are one module: a credit note and a payment are the
  same shape (a row per document, a total, a window), so `reporting/listing.py`
  holds both instead of two parallel files.

## [0.20.0] - 2026-12-27

### Added

- `check` now looks for three money faults a book can carry: an invoice settled
  above its own total, credit notes above what was billed, and one contract
  period sitting on two live invoices. The guards refuse these now, so the only
  way in is a book written before them.

### Changed

- The duplication numbers at 0.20.0 are 27.34% filtered, 49 repeated blocks and
  30 near-duplicate pairs. The three new list reports share their query
  shape and their windows go through `reporting.window.narrow`, but the ceilings
  in `scripts/duplication.py` are unchanged: the residue is the price of one
  report per question, not something to hide behind a helper.

## [0.19.0] - 2026-12-27

### Added

- `report margins [--days N]`: every contract ranked by what it left after
  parts and labour, from the same measurement `report margin` answers with.
- `report payments [--days N]`: money received in the window, the invoice it
  settled, the method and a total per method, so the bank figure can be split
  the way the books split it.
- `report credits [--days N]`: every credit note in the window with the customer,
  the invoice, the amount, the tax it handed back and the reason it gives. A
  credit on a void invoice is left out, because that invoice was never a sale.
- `report profitability --days N`: the same ranking over a window, money by the
  day the invoice went out and cost by the day the job was reported.

## [0.18.0] - 2026-12-27

### Fixed

- Voiding an invoice that had already taken money - a part payment or a credit
  note - is refused. The statement skips a void invoice, so the payment would
  have vanished from the customer's balance while the cash stayed in the book.
  Credit the invoice down first, then void it.

- Billing a contract period counted the range's last day as the morning after,
  so a monthly run billed 29 of a 30 day April and 30 of a 31 day month. Both
  ends of `--from`/`--to` are now billed days, and a contract that starts or
  ends mid-month bills exactly the days it was in force instead of failing.
- A labour line carried the minutes as its quantity and the whole labour value
  as its unit price, so quantity times unit price never matched the amount
  printed on the invoice. It is one line of work at its value now, with the
  minutes in the description.
- Credits and payments are one figure. `record_payment` counts credit notes, so
  an invoice settled by a payment plus a credit reaches `paid` and cannot be
  overpaid; `credit` marks an invoice paid when nothing is left on it.
- `report accounts` and `report aging` read the same balance rule as the
  statement, so a part-paid or credited invoice is no longer counted at its
  full total.
- `report margin` and `report job-cost` subtracted a credit once per invoice
  line, so a two line invoice lost the credit twice.
- A rota assignment committed the booking before the job moved to `scheduled`,
  so a job the lifecycle refused left a booking that ate the technician's day.
  The clash check, the capacity check, the booking and the move are one
  transaction now.
- Issuing a reservation marked it fitted before the stock move, so a refused
  move left parts counted as used while still on the shelf. One transaction.
- Billing could charge the same work twice: an accepted quote and a contract
  period both had no record of having been billed. Migration 17 adds
  `invoices.quote_id` and an `invoice_periods` table, and both paths refuse a
  repeat. Voiding the invoice frees the quote or period again.
- `report revenue` listed only months that had billing; a month where only a
  payment or a credit landed now appears with its own figure.

### Changed

- The invoice reads moved next to each other in `domain/billing_reads.py`, the
  way inventory already splits reads from writes, so the balance rule and the
  queries that answer it sit in one place instead of a 600 line module.
- The duplication report is informational in CI: the step carries
  `continue-on-error` and prints every number (filtered lines, repeated blocks,
  near-duplicate pairs and the JSON view) on each run, and the ceilings in
  `scripts/duplication.py` are untouched. Lint, format, types, the security
  rules and the tests stay blocking.

### Added

- `scripts/release.py`: the only way a tag is made. It refuses a dirty tree, a
  version or changelog entry that disagrees with the tag, a tag that already
  exists, and any red gate; `--dry-run` runs the same checks without tagging.
- `report profitability`: every customer ranked by what they left after the
  parts and labour their jobs took. It reads `measure_costs`, the same
  measurement `report margin` uses, so a customer's margin and their contract's
  margin can never disagree. Void invoices count in neither half.

- `report tax [--year YYYY]`: tax charged on the invoices that went out and the
  tax the credit notes gave back, quarter by quarter, with what the quarter
  leaves owing. Tax counts in the quarter of the invoice and a credit in the
  quarter its note was issued, which is when the tax leaves the book; a quarter
  holding only a credit still appears. A void invoice counts in neither half. Migration 18 records the
  tax share on each credit note: a credit is a gross figure, so it hands back
  the same share of tax the invoice charged, applied to the amount.

- `report revisions`: every quote that replaced an earlier one, with what the
  price was, what it became and where the revised version stands.

## [0.17.0] - 2026-12-27

### Added

- `quote revise REFERENCE --number N`: raise a revised draft carrying the
  lines of an earlier quote, linked to it, because the customer was given the
  old one and it has to stay as it was sent. Migration 16 adds the link.

## [0.16.0] - 2026-12-27

### Added

- `report callbacks [--days N] [--until YYYY-MM-DD]`: the equipment that
  needed a return visit, with callbacks as a share of the jobs on each machine
  and across the window.

## [0.15.0] - 2026-12-27

### Added

- `asset history --customer REF --site REF REFERENCE`: the jobs and planned
  visits recorded against one machine, newest first, with a return visit marked
  as following the job it came from.

## [0.14.0] - 2026-12-27

### Added

- `workorder follow-up REFERENCE`: open a return visit linked to the job it
  follows, carrying the same customer, place, equipment and contract, and
  optionally booking it straight onto a technician. Migration 15 adds the link.
- `attention` also carries equipment whose warranty is ending, and `find` now
  searches contracts and invoices as well, so both lists cover the whole book.
- `report warranty [--days N] [--as-of YYYY-MM-DD]`: in-service equipment whose
  warranty ends inside the window, and the ones already out of cover.
- `report promises [--days N] [--until YYYY-MM-DD]`: the resolution half of
  every promise, per priority, with what was kept, what ran out and what is open
  past its minute.

## [0.13.0] - 2026-12-27

### Added

- `find QUERY [--limit N]`: search accounts, places, equipment, jobs and quotes
  by what they say, for the person who remembers "the chiller at the depot" and
  not the tag it was given.

## [0.12.1] - 2026-12-27

### Fixed

- Two export tests unpacked a value they never used, which ruff reports as
  RUF059. The release before this one was tagged with that finding in the tree;
  this version is the fix, and 0.12.0 stays where it was tagged.

## [0.12.0] - 2026-12-27

### Added

- `attention` now carries certificates that are running out, so the one
  morning list covers the whole set of things that fall due.
- `export invoices` and `export contracts`: the billing and contract books
  as CSV, so a spreadsheet can read what the reports summarise.
- `import customers --from FILE` and `import assets --from FILE`: bulk
  onboarding from a spreadsheet, with the same skip-what-exists and
  all-or-nothing behaviour as the other imports.
- `export customers` and `export assets`, and `export workorders` now writes
  every job in the book by default: its help promised every work order while the
  code wrote only the open ones. `--open-only` asks for the old behaviour.
- `verify-backup --from FILE` and `restore --from FILE --to FILE`: a backup
  is opened read-only, run through the engine's integrity check and read for its
  schema version, then copied into a database path that must not already exist.
- `report variance [--days N] [--until YYYY-MM-DD]`: the adjustments a
  stocktake wrote, by part and place, worst cost first, so shrinkage is a number
  rather than a suspicion.
- Pylint runs beside ruff in CI on its error and warning checks, which is
  where it finds things ruff's rules do not look for; the four names it caught
  shadowing module-level commands are renamed.
- `stock count --part SKU --location CODE --counted N [--note TEXT]`: a
  stocktake that turns the difference between the book and the shelf into an
  adjustment move, and refuses a count that already matches.
- `technician unskill REFERENCE --skill NAME`: take a skill off a
  technician, refusing one they do not hold, so a skill can be corrected rather
  than only overwritten.
- `report certificates [--days N] [--as-of YYYY-MM-DD]`: technician
  certificates expiring inside the window with the days left, and the ones that
  have already lapsed.
- `report dispatch --skill TEXT [--level N]`: narrow the day's board to
  the technicians who actually hold the skill a job needs, so the rota filter
  has a consumer instead of sitting in the domain unused.
- `report fixes [--days N] [--until YYYY-MM-DD]`: closed jobs per
  technician against the ones reopened in the same window, with the share that
  stayed closed, read from the reopen audit trail.
- `workorder reopen REFERENCE --reason TEXT`: send a completed job back
  to the floor when the fix did not hold. The completion and its note are
  cleared so the job has to be finished again, the reason goes into the audit
  trail, and an invoiced job is refused because that correction is a credit note.
- `report accounts [--days N] [--until YYYY-MM-DD]`: every customer's
  contracts in force, open work, money billed in the window and money still
  unpaid, biggest biller first.
- `report backlog [--on YYYY-MM-DD]`: the open book split into age
  bands from today to older than a quarter, with the oldest job in each band and
  how many of them are critical.
- `report plan [--days N] [--until YYYY-MM-DD]`: planned maintenance per
  contract for the window, with due, closed, open and overdue counts and the
  share of due visits actually closed.

## [0.11.0] - 2026-12-27

### Measurements

| Measure | Value | Note |
| --- | --- | --- |
| Filtered duplicate lines | 27.38% | Ceiling 16.4%; the residue is Click declarations and the store's transaction idiom |
| Repeated six-line blocks | 20 | Ceiling 3 |
| Near-duplicate function pairs | 20 | Ceiling 7; counts design consistency, see CONTRIBUTING |


### Added

- `report uncovered [--critical-only]`: in-service equipment with no live
  contract behind it, most critical first, with the last day it was serviced and
  how long ago that was.
- `report response [--days N] [--until YYYY-MM-DD]`: mean answering time
  per priority next to the minutes the contract allowed, with a count of the
  jobs that missed their response promise.
- `report stock-value`: the balance in every stock location, built from
  the move ledger and valued at cost and at list price, so money sitting on a
  shelf is visible as money.
- `report crew [--days N] [--until YYYY-MM-DD]`: labour booked per
  technician in the window, split into billable and non-billable minutes, with
  the value of that time at the rates it was booked at.
- `report trouble [--days N] [--minimum N]`: assets with repeated
  corrective visits in the window, their open jobs and the labour those visits
  cost, worst first.
- `report renewals [--days N] [--as-of YYYY-MM-DD]`: contracts ending inside
  the window with their price, the last day notice can be given, and a mark on
  the ones whose notice date has already passed.
- `report dispatch [--on YYYY-MM-DD]`: each active technician's visits, booked
  and free minutes for the day, then the open jobs nobody has taken, worst
  promise first, with the ones past their response promise marked late.
- `report revenue [--months N]`: billed, credited, net and collected money for
  each month, built from issued invoices, credit notes and receipts.
- Service contracts with coverage kinds, a billing cadence anchored on the start
  date, per-priority response and resolution promises, equipment coverage that
  must belong to the same customer, and a draft/active/suspended/cancelled/
  expired lifecycle.
- Period arithmetic: month clamping, proration that rounds once, notice
  deadlines, annualised and monthly equivalents.
- Technicians with skills and certificates, where a certificate is only valid
  between its issue and expiry dates.
- Parts catalogue, warehouse and van stock, moves whose sign the kind decides,
  reservations that keep a promised part out of free stock, valuation at cost
  and a reorder report.
- Command-line groups for technicians, work orders and invoices.
- Invoices built from a completed job's hours and the parts issued to it, with
  the contract's markup, or from the fee of every contract period in a range,
  prorated at the edges; issuing sets the due date from the customer's terms,
  payments move the invoice to part paid and then paid, and a draft can be
  voided once with a reason.
- Work orders with a seven-state lifecycle, attendance-time response and
  resolution promises taken from the covering contract, labour entries that
  cannot double-book a technician, and a promise outcome of met, missed, pending
  or never made.

## [0.1.0] - 2026-03-02

### Added

- SQLite schema with append-only migrations, contiguity checks and a refusal to
  open a database written by a newer build.
- `fieldmark init` to create or upgrade a database, and `fieldmark healthcheck`
  to verify integrity, schema version and writability.
- Customer accounts with unique codes, payment terms and billing addresses.
- Sites per account, with an IANA timezone and the hours a technician may attend.
- Equipment per site, with manufacturer, model and serial identity, criticality,
  a forward-only meter reading and a service-state machine.
- An audit trail recording the operator, the action and the previous value of
  every change.
- Structured logging on stderr, process metrics in Prometheus text format, and
  opt-in crash reporting.
- Text and JSON output for every command, with a documented exit-status contract.
