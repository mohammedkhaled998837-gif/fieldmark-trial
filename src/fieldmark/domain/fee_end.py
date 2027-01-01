"""How much of a prepaid fee belongs to days after cancellation."""

from dataclasses import dataclass
from datetime import date, timedelta

from fieldmark.db.rows import Row
from fieldmark.db.store import Store
from fieldmark.domain.contract_terms import prorate
from fieldmark.money import allocate, format_cents, format_money


def _month_slices(first: date, last: date) -> list[tuple[str, int]]:
    """Every month a day range touches, with how many of its days are inside."""
    slices: list[tuple[str, int]] = []
    day = first
    while day < last:
        month_end = (day.replace(day=28) + timedelta(days=4)).replace(day=1)
        edge = min(month_end, last)
        slices.append((day.strftime("%Y-%m"), (edge - day).days))
        day = edge
    return slices


def shares(amount: int, first: str, last: str, stop: str | None) -> dict[str, int]:
    """Keep closed months intact and settle the cumulative amount in the final month."""
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    slices = _month_slices(start, end)
    amounts = allocate(amount, [days for _, days in slices])
    result = {month: value for (month, _), value in zip(slices, amounts, strict=True)}
    if not stop or stop >= last:
        return result
    if stop < first:
        return {}
    edge = date.fromisoformat(stop) + timedelta(days=1)
    served = prorate(amount, (min(edge, end) - start).days, (end - start).days)
    prior = {m: v for m, v in result.items() if m < stop[:7]}
    prior[stop[:7]] = served - sum(prior.values())
    return prior


@dataclass(frozen=True)
class ExcessFee:
    number: str
    last_day: str
    ahead_cents: int
    gross_cents: int
    draft: bool
    action: str


def _notice(row: Row, ahead: int) -> ExcessFee:
    number = row.text("number")
    day = row.text("cancelled_on")
    draft = row.text("status") == "draft"
    subtotal = row.integer("subtotal_cents")
    # Invert the cumulative tax split used by invoice credit. Subtract standing
    # notes only once, including the rounding on the last penny of a full bill.
    gross = ahead + prorate(row.integer("tax_cents"), ahead, subtotal) if subtotal else 0
    gross = max(0, gross - row.integer("credited"))
    amount = format_cents(gross).replace(",", "")
    total = format_money(subtotal)
    if draft:
        action = f"Draft {number} ({total} before tax) runs past {day}. " + (
            f"Use invoice void {number} --reason cancellation"
        )
        if row.text("first_day") <= day:
            action += (
                f" then invoice contract {row.text('code')} --customer "
                f"{row.text('customer')} --from {row.text('first_day')} --to {day} "
                f"--number NEW-{number}"
            )
    elif gross:
        action = (
            f"Invoice {number} runs past {day}. Use invoice credit {number} "
            f"--credit-number NEW-{number} --amount {amount} --reason cancellation"
        )
    else:
        action = (
            f"Invoice {number} runs past {day}. Already covered by credits. "
            f"Use invoice show {number}"
        )
    return ExcessFee(
        number, day, ahead, gross, draft, action + f" ({format_money(ahead)} ahead before tax)"
    )


def excess_fees(
    store: Store,
    *,
    contract: str | None = None,
    invoice: str | None = None,
    customer: str | None = None,
) -> dict[str, ExcessFee]:
    """Identify bills still standing, including drafts that must be replaced."""
    rows = store.query_all(
        """SELECT i.id,i.number,i.status,i.subtotal_cents,i.tax_cents,
      coalesce((SELECT sum(amount_cents) FROM credit_events WHERE invoice_id=i.id),0) AS credited,
      c.code,c.cancelled_on,a.code AS customer,l.covers_from,l.covers_to,l.amount_cents,
      min(l.covers_from) OVER(PARTITION BY i.id) AS first_day
      FROM invoice_lines l JOIN invoices i ON l.invoice_id=i.id
      JOIN service_contracts c ON c.id=l.contract_id JOIN customers a ON a.id=i.customer_id
      WHERE c.cancelled_on IS NOT NULL AND l.kind='contract_fee' AND i.status!='void'
      AND l.covers_to IS NOT NULL AND l.covers_from IS NOT NULL
      AND (? IS NULL OR i.id=?) AND (? IS NULL OR c.id=?) AND (? IS NULL OR a.id=?)""",
        (invoice, invoice, contract, contract, customer, customer),
    )
    found: dict[str, ExcessFee] = {}
    for row in rows:
        end = row.text("covers_to")
        day = row.text("cancelled_on")
        if (date.fromisoformat(end) - timedelta(days=1)).isoformat() <= day:
            continue
        key = row.text("id")
        amount = row.integer("amount_cents")
        earned = shares(amount, row.text("covers_from"), end, day)
        previous = found[key].ahead_cents if key in found else 0
        found[key] = _notice(row, previous + amount - sum(earned.values()))
    return found


def fee_balance(
    store: Store, contract: str | None, customer: str | None
) -> tuple[dict[str, int], dict[str, int]]:
    """Credits for unused cover reduce money ahead before they reduce earnings."""
    ahead: dict[str, int] = {}
    offsets: dict[str, int] = {}
    for key, fee in excess_fees(store, contract=contract, customer=customer).items():
        if fee.draft:
            continue
        balance = fee.ahead_cents
        for row in store.query_all(
            """SELECT issued_on,sum(amount_cents-tax_cents) AS net
            FROM credit_events WHERE invoice_id=?
            GROUP BY issued_on ORDER BY issued_on""",
            (key,),
        ):
            month = max(fee.last_day, row.text("issued_on"))[:7]
            left = balance - row.integer("net")
            offsets[month] = offsets.get(month, 0) + max(0, balance) - max(0, left)
            balance = left
        ahead[fee.number] = max(0, balance)
    return ahead, offsets
