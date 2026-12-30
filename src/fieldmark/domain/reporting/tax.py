"""Tax charged and tax taken back, quarter by quarter.

An accountant asks one question at the end of a quarter: how much tax did we
charge, and how much did we hand back? Both halves come off the same records,
so a credit note cannot be left out of the answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from fieldmark.db.store import Store
from fieldmark.domain.billing_reads import LIVE_CREDIT_SQL, LIVE_INVOICE_SQL
from fieldmark.domain.sql import fill
from fieldmark.money import allocate, apply_basis_points


@dataclass(frozen=True)
class QuarterTax:
    """One quarter's output tax, and the tax the credits gave back."""

    quarter: str
    invoices: int
    net_cents: int
    charged_cents: int
    credited_cents: int
    credited_tax_cents: int

    @property
    def due_cents(self) -> int:
        """What the quarter leaves owing in tax."""
        return self.charged_cents - self.credited_tax_cents


@dataclass(frozen=True)
class TaxReport:
    """The quarters asked for, oldest first."""

    quarters: list[QuarterTax]

    @property
    def charged_cents(self) -> int:
        return sum(row.charged_cents for row in self.quarters)

    @property
    def credited_tax_cents(self) -> int:
        return sum(row.credited_tax_cents for row in self.quarters)

    @property
    def due_cents(self) -> int:
        return self.charged_cents - self.credited_tax_cents


def quarter_of(day: date) -> str:
    """The quarter a day falls in, written the way every row labels it."""
    return f"{day.year:04d}-Q{(day.month - 1) // 3 + 1}"


#: The statement behind the report, written once with the markers the caller fills.
TAX_STATEMENT = (
    "WITH quarters AS ("
    " SELECT strftime('%Y', i.issued_on) || '-Q' ||"
    " ((cast(strftime('%m', i.issued_on) AS INTEGER) - 1) / 3 + 1) AS quarter"
    " FROM invoices i WHERE {live_invoice}"
    " AND i.issued_on IS NOT NULL{invoice_cut}"
    " UNION SELECT strftime('%Y', c.issued_on) || '-Q' ||"
    " ((cast(strftime('%m', c.issued_on) AS INTEGER) - 1) / 3 + 1)"
    " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
    " WHERE {live_invoice} AND {live}{credit_cut}),"
    " billed AS ("
    " SELECT strftime('%Y', i.issued_on) || '-Q' ||"
    " ((cast(strftime('%m', i.issued_on) AS INTEGER) - 1) / 3 + 1) AS quarter,"
    " count(*) AS invoices, coalesce(sum(i.subtotal_cents), 0) AS net,"
    " coalesce(sum(i.tax_cents), 0) AS charged"
    " FROM invoices i WHERE {live_invoice}"
    " AND i.issued_on IS NOT NULL{invoice_cut} GROUP BY quarter),"
    " credited AS ("
    " SELECT strftime('%Y', c.issued_on) || '-Q' ||"
    " ((cast(strftime('%m', c.issued_on) AS INTEGER) - 1) / 3 + 1) AS quarter,"
    " coalesce(sum(c.amount_cents), 0) AS gross, coalesce(sum(c.tax_cents), 0) AS tax"
    " FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
    " WHERE {live_invoice} AND {live}{credit_cut}"
    " GROUP BY quarter)",
    " SELECT q.quarter AS quarter, coalesce(b.invoices, 0) AS invoices,"
    " coalesce(b.net, 0) AS net, coalesce(b.charged, 0) AS charged,"
    " coalesce(c.gross, 0) AS gross, coalesce(c.tax, 0) AS tax"
    " FROM quarters q LEFT JOIN billed b ON b.quarter = q.quarter"
    " LEFT JOIN credited c ON c.quarter = q.quarter"
    " ORDER BY q.quarter",
)


def tax_by_quarter(
    store: Store, *, year: int | None = None, until: date | None = None
) -> TaxReport:
    """Tax on every invoice that went out, less the tax its credits took back.

    Tax is counted in the quarter the invoice went out; a credit is counted in
    the quarter the credit note was issued, which is when the tax it hands back
    leaves the book. A void invoice is left out of both halves: it was never a
    sale and the credit against it was never a refund. Quarters with nothing in
    them still appear for the year asked for, so a gap is visible rather than
    implied.

    ``until`` stops the report at a day for a part-year filing: nothing issued
    after it is counted, and the quarters that start after it are not shown, so
    a quarter in progress is never read as a quarter with nothing in it.
    """
    statement = TAX_STATEMENT
    cut = until.isoformat() if until is not None else None
    rows = store.query_all(
        fill(
            "".join(statement),
            live=LIVE_CREDIT_SQL,
            live_invoice=LIVE_INVOICE_SQL,
            invoice_cut=" AND i.issued_on <= ?" if cut else "",
            credit_cut=" AND c.issued_on <= ?" if cut else "",
        ),
        (cut,) * 4 if cut else (),
    )
    quarters = [
        QuarterTax(
            quarter=row.text("quarter"),
            invoices=row.integer("invoices"),
            net_cents=row.integer("net"),
            charged_cents=row.integer("charged"),
            credited_cents=row.integer("gross"),
            credited_tax_cents=row.integer("tax"),
        )
        for row in rows
    ]
    if until is not None:
        last = quarter_of(until)
        quarters = [row for row in quarters if row.quarter <= last]
    if year is None:
        return TaxReport(quarters=quarters)
    found = {row.quarter: row for row in quarters}
    wanted = [f"{year:04d}-Q{number}" for number in range(1, 5)]
    if until is not None:
        wanted = [name for name in wanted if name <= quarter_of(until)]
    return TaxReport(
        quarters=[
            found.get(
                name,
                QuarterTax(
                    quarter=name,
                    invoices=0,
                    net_cents=0,
                    charged_cents=0,
                    credited_cents=0,
                    credited_tax_cents=0,
                ),
            )
            for name in wanted
        ]
    )


@dataclass(frozen=True)
class RateTax:
    """One tax rate, and what was charged and handed back at it.

    The due is a field rather than a property so a JSON reader sees the number
    the table prints under the rate.
    """

    rate_bp: int
    invoices: int
    net_cents: int
    charged_cents: int
    credited_cents: int
    credited_tax_cents: int
    due_cents: int


def _rate_cuts(
    year: int | None, until: date | None
) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    """The bounds each half of the reading carries, and their values in order."""
    billed: list[str] = []
    credited: list[str] = []
    billed_values: list[str] = []
    credited_values: list[str] = []
    if until is not None:
        billed.append(" AND i.issued_on <= ?")
        credited.append(" AND c.issued_on <= ?")
        billed_values.append(until.isoformat())
        credited_values.append(until.isoformat())
    if year is not None:
        billed.append(" AND strftime('%Y', i.issued_on) = ?")
        credited.append(" AND strftime('%Y', c.issued_on) = ?")
        billed_values.append(f"{year:04d}")
        credited_values.append(f"{year:04d}")
    return "".join(billed), "".join(credited), tuple(billed_values), tuple(credited_values)


def _rate_lines(store: Store, cut: str, values: tuple[str, ...]) -> dict[str, dict[int, int]]:
    """Each invoice's lines, as the money it carried at each rate."""
    rows = store.query_all(
        fill(
            "SELECT l.invoice_id AS invoice_id, l.tax_rate_bp AS rate,"
            " coalesce(sum(l.amount_cents), 0) AS amount"
            " FROM invoice_lines l JOIN invoices i ON i.id = l.invoice_id"
            " WHERE {live_invoice} AND i.issued_on IS NOT NULL{cut}"
            " GROUP BY l.invoice_id, l.tax_rate_bp",
            live_invoice=LIVE_INVOICE_SQL,
            cut=cut,
        ),
        values,
    )
    by_invoice: dict[str, dict[int, int]] = {}
    for row in rows:
        by_invoice.setdefault(row.text("invoice_id"), {})[row.integer("rate")] = row.integer(
            "amount"
        )
    return by_invoice


def tax_by_rate(
    store: Store, *, year: int | None = None, until: date | None = None
) -> list[RateTax]:
    """Tax on the invoices that went out, gathered under the rate they carried.

    A book with one rate answers a single question and the quarter view is
    enough. A book with a standard rate, a reduced one and an exempt line files
    each of them apart, and a single total hides which of them the money came
    from. The rules are the quarter view's rules read one rate at a time: tax
    counts on the invoice, the tax a credit note hands back counts on the note,
    and a void invoice is in neither half.

    Tax is per line, at the rate written on the line, so the charge for a rate
    is the same rounding the bill itself used. A credit note carries one amount
    and one tax figure for the whole invoice, so both are spread across the
    rates by the money each rate carried on that invoice, and the parts add back
    to the whole: a credit is never counted twice or lost between two rates.
    """
    billed_cut, credited_cut, billed_values, credited_values = _rate_cuts(year, until)
    by_invoice = _rate_lines(store, billed_cut, billed_values)
    credited_rows = store.query_all(
        fill(
            "SELECT c.invoice_id AS invoice_id, c.amount_cents AS amount,"
            " c.tax_cents AS tax FROM credit_notes c JOIN invoices i ON i.id = c.invoice_id"
            " WHERE {live_invoice} AND {live}{credit_cut}",
            live_invoice=LIVE_INVOICE_SQL,
            live=LIVE_CREDIT_SQL,
            credit_cut=credited_cut,
        ),
        credited_values,
    )
    net: dict[int, int] = {}
    charged: dict[int, int] = {}
    credited: dict[int, int] = {}
    credited_tax: dict[int, int] = {}
    counted: dict[int, set[str]] = {}
    for invoice_id, rates in by_invoice.items():
        for rate, amount in rates.items():
            net[rate] = net.get(rate, 0) + amount
            charged[rate] = charged.get(rate, 0) + apply_basis_points(amount, rate)
            counted.setdefault(rate, set()).add(invoice_id)
    for row in credited_rows:
        invoice_id = row.text("invoice_id")
        carried = by_invoice.get(invoice_id)
        if not carried:
            continue
        ranked = sorted((-amount, rate) for rate, amount in carried.items())
        order = [rate for _, rate in ranked]
        weights = [carried[rate] for rate in order]
        if sum(weights) == 0:
            weights = [1] * len(order)
        for rate, gross, tax in zip(
            order,
            allocate(row.integer("amount"), weights),
            allocate(row.integer("tax"), weights),
            strict=True,
        ):
            credited[rate] = credited.get(rate, 0) + gross
            credited_tax[rate] = credited_tax.get(rate, 0) + tax
            counted.setdefault(rate, set()).add(invoice_id)
    rows = [
        RateTax(
            rate_bp=rate,
            invoices=len(counted[rate]),
            net_cents=net.get(rate, 0),
            charged_cents=charged.get(rate, 0),
            credited_cents=credited.get(rate, 0),
            credited_tax_cents=credited_tax.get(rate, 0),
            due_cents=charged.get(rate, 0) - credited_tax.get(rate, 0),
        )
        for rate in counted
    ]
    rows.sort(key=lambda row: (-row.charged_cents, row.rate_bp))
    return rows
