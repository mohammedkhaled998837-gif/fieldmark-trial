"""Calendar arithmetic a service contract needs.

A contract is priced per period, measured from the day it starts, and a period
that is cut short is paid in proportion. These functions are the single place
that decides where a period begins and ends, how many days it holds, and how a
part period is rounded, so billing and reporting can never disagree.
"""

from __future__ import annotations

from datetime import date, timedelta

from fieldmark.domain.validation import check_iso_date
from fieldmark.errors import ConflictError, ValidationError

CADENCES = ("monthly", "quarterly", "annual")
MONTHS_PER_CADENCE = {"monthly": 1, "quarterly": 3, "annual": 12}
PRIORITIES = ("low", "normal", "high", "critical")


def add_months(moment: date, months: int) -> date:
    """Move a date by whole months, clamping to the end of a shorter month."""
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    for day in (moment.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    raise ValidationError(f"cannot advance {moment} by {months} months", field="starts_on")


def days_between(start: date, end: date) -> int:
    """Whole days from ``start`` up to but not including ``end``."""
    return (end - start).days


def days_inclusive(start: date, end: date) -> int:
    """Whole days from ``start`` to ``end`` counting both ends."""
    return (end - start).days + 1


def period_bounds(anchor: date, cadence: str, moment: date) -> tuple[date, date]:
    """The billing period of ``cadence`` that contains ``moment``.

    Periods are anchored on the contract start, not on the first of the month,
    because a contract that begins on the 15th is billed for the 15th to the
    14th and an accountant will notice if it is not.
    """
    if cadence not in MONTHS_PER_CADENCE:
        raise ValidationError(
            f"cadence must be one of {', '.join(CADENCES)}", field="billing_cadence"
        )
    if moment < anchor:
        raise ValidationError(
            "the date asked about is before the contract starts",
            field="on",
            value=moment.isoformat(),
        )
    step = MONTHS_PER_CADENCE[cadence]
    start = anchor
    for _ in range(1200):
        end = add_months(start, step)
        if moment < end:
            return start, end
        start = end
    raise ValidationError("the date asked about is too far in the future", field="on")


def periods_between(anchor: date, cadence: str, first: date, last: date) -> list[tuple[date, date]]:
    """Every billing period overlapping ``first``..``last``, oldest first."""
    if last < first:
        raise ValidationError("the range ends before it starts", field="until")
    start, _ = period_bounds(anchor, cadence, first)
    periods: list[tuple[date, date]] = []
    while True:
        end = add_months(start, MONTHS_PER_CADENCE[cadence])
        periods.append((start, end))
        if end > last:
            return periods
        start = end


def prorate(amount_cents: int, days_used: int, days_total: int) -> int:
    """The part of ``amount_cents`` that ``days_used`` of ``days_total`` earns.

    Rounded half up once, on the final figure. Two halves of a whole always add
    back up under this rounding; three or more do not, so a whole cut into
    slices is measured with ``prorate_slice`` rather than by calling this once
    per slice.
    """
    if amount_cents < 0:
        raise ValidationError("an amount cannot be negative", field="amount")
    if days_total <= 0:
        raise ValidationError("a period must hold at least one day", field="days_total")
    if days_used < 0 or days_used > days_total:
        raise ValidationError(
            "days used cannot exceed the days in the period", field="days_used", value=days_used
        )
    whole, remainder = divmod(amount_cents * days_used, days_total)
    return whole + (1 if remainder * 2 >= days_total else 0)


def prorate_slice(amount_cents: int, *, before: int, taken: int, total: int) -> int:
    """The share of ``amount_cents`` for the slice that starts ``before`` into a whole.

    Measured as the difference of two cumulative prorations from the whole's own
    first day, so slices telescope: however many pieces a whole is cut into,
    together they come to exactly ``amount_cents``. Rounding each piece on its
    own does not: a month of 31 days at 450.00 billed as four weeks and three
    days comes to 449.99, and the same month billed a day at a time loses a cent
    twice over. Two callers need this exact rule, the contract fee and the tax a
    credit hands back, so it is written here once.
    """
    if total <= 0:
        raise ValidationError("a whole must hold at least one unit", field="total")
    if before < 0 or taken < 0 or before + taken > total:
        raise ValidationError("a slice has to fit inside its whole", field="taken", value=taken)
    return prorate(amount_cents, before + taken, total) - prorate(amount_cents, before, total)


def billing_window(*, first: str, last: str, end_date: date, contract_id: str) -> tuple[date, date]:
    """The days a billing range covers, inside the contract's term.

    Both ends of the range are days the customer is billed for, so the window
    closes the morning after the last one: a window that ended on the 30th would
    quietly drop the 30th itself. A range outside the term is refused rather
    than billed as nothing.
    """
    start = check_iso_date(first, field="from")
    end = check_iso_date(last, field="to")
    if start is None or end is None:
        raise ValidationError("a range needs both ends", field="from")
    first_day = date.fromisoformat(start)
    last_day = date.fromisoformat(end)
    if last_day < first_day:
        raise ValidationError("the range ends before it starts", field="to")
    window = (first_day, min(last_day, end_date) + timedelta(days=1))
    if window[1] <= window[0]:
        raise ConflictError("that range falls outside the contract's term", id=contract_id)
    return window


def overlap_days(period: tuple[date, date], window: tuple[date, date]) -> int:
    """How many days of ``period`` fall inside ``window``."""
    start = max(period[0], window[0])
    end = min(period[1], window[1])
    return max(0, days_between(start, end))


def notice_deadline(ends_on: date, notice_days: int) -> date:
    """The last day on which notice of non-renewal can still be given."""
    if notice_days < 0:
        raise ValidationError("notice days cannot be negative", field="notice_days")
    return ends_on - timedelta(days=notice_days)


def next_period_end(cadence: str, ends_on: date) -> date:
    """Where the next term would end if the contract renews for one period."""
    return add_months(ends_on, MONTHS_PER_CADENCE[cadence])


def price_per_day(amount_cents: int, days_total: int) -> int:
    """A daily rate in cents, rounded down, for comparison only."""
    if days_total <= 0:
        raise ValidationError("a period must hold at least one day", field="days_total")
    return amount_cents // days_total


def annualised(amount_cents: int, cadence: str) -> int:
    """What a period price comes to over a year, in cents."""
    if cadence not in MONTHS_PER_CADENCE:
        raise ValidationError(
            f"cadence must be one of {', '.join(CADENCES)}", field="billing_cadence"
        )
    periods_per_year = 12 // MONTHS_PER_CADENCE[cadence]
    return amount_cents * periods_per_year


def monthly_equivalent(amount_cents: int, cadence: str) -> int:
    """The monthly value of a period price, rounded half up once."""
    periods_per_year = 12 // MONTHS_PER_CADENCE[cadence]
    yearly = amount_cents * periods_per_year
    whole, remainder = divmod(yearly, 12)
    return whole + (1 if remainder * 2 >= 12 else 0)


def uncovered(start: date, end: date, billed: list[tuple[date, date]]) -> list[tuple[date, date]]:
    """Subtract billed half-open slices from one service period."""
    gaps = []
    cursor = start
    for left, right in sorted(billed):
        if left >= end:
            break
        if left > cursor:
            gaps.append((cursor, left))
        cursor = max(cursor, right)
    if cursor < end:
        gaps.append((cursor, end))
    return gaps
