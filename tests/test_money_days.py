"""The balance as it stood on a day, and the tax a split hands back.

A statement re-sent for a past month shows the invoices, credits and voids that
stood then, and a credit split across notes must not over-refund the tax.
"""

from __future__ import annotations

from datetime import date

from tests.desk_day import advance_to
from tests.support import UTC_DAY, _credit, _issued, _pay


def test_a_credit_that_leaves_money_owed_marks_the_invoice_part_paid(
    store, account, site, contract
) -> None:
    """The status has to say what the balance says, on every road to it."""
    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-970",
        technician_code="T-970",
    )
    _credit(billing, invoice, number="CN-970", amount=1_000, reason="Goodwill")

    after_credit = billing.get(invoice.id)
    assert after_credit.status == "part_paid"
    assert billing.outstanding_cents(invoice.id) > 0

    _pay(billing, invoice, amount=billing.outstanding_cents(invoice.id), method="cash")
    assert billing.get(invoice.id).status == "paid"


def test_the_tax_report_says_which_net_it_means(prepared) -> None:
    """Two reports use the word net; the tax one has to say which net it is."""
    status, out, err = prepared("report", "tax", "--year", "2026")
    assert status == 0, err
    assert "NET OF TAX" in out
    assert "| NET " not in out


def test_crediting_the_whole_invoice_hands_back_exactly_its_tax(
    store, account, site, contract
) -> None:
    """A full credit is a full refund of tax, to the cent, with no rounding left."""
    from fieldmark.domain.reporting import tax_by_quarter

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-980",
        technician_code="T-980",
        tax=1_900,
    )
    issued = billing.get(invoice.id)
    note = _credit(
        billing,
        invoice,
        number="CN-980",
        amount=issued.total_cents,
        reason="The whole visit was cancelled",
    )

    assert note.tax_cents == issued.tax_cents
    assert billing.outstanding_cents(invoice.id) == 0
    assert billing.get(invoice.id).status == "paid"

    quarter = tax_by_quarter(store, year=2026).quarters[0]
    assert quarter.charged_cents == issued.tax_cents
    assert quarter.credited_tax_cents == issued.tax_cents
    assert quarter.due_cents == 0


def test_a_payment_and_a_credit_settle_the_same_in_either_order(
    store, account, site, contract
) -> None:
    """Which came first is a fact about the bank, not about the balance."""
    first_billing, first = _issued(
        store, account, site, contract, code="WO-981", technician_code="T-981", tax=1_900
    )
    _pay(first_billing, first, amount=4_000, method="cash")
    _credit(first_billing, first, number="CN-981", amount=1_500, reason="Late arrival")

    second_billing, second = _issued(
        store, account, site, contract, code="WO-982", technician_code="T-982", tax=1_900
    )
    _credit(second_billing, second, number="CN-982", amount=1_500, reason="Late arrival")
    _pay(second_billing, second, amount=4_000, method="cash")

    assert first_billing.get(first.id).total_cents == second_billing.get(second.id).total_cents
    assert first_billing.outstanding_cents(first.id) == second_billing.outstanding_cents(second.id)
    assert first_billing.get(first.id).status == second_billing.get(second.id).status


def test_the_dated_reports_agree_on_a_past_day(store, account, site, contract) -> None:
    """Asked about the same past day, the three answers have to be one answer."""
    from fieldmark.domain.reporting import account_report, aged_debt, statement

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-983",
        technician_code="T-983",
        tax=1_900,
        issued_on="2026-02-01",
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=5_000, method="cash", day="2026-02-20")

    past = date(2026, 2, 10)
    accounts = {row.customer_id: row for row in account_report(store, days=365, until=past).rows}
    assert accounts[account.id].owed_cents == total
    assert sum(aged_debt(store, as_of=past).values()) == total
    assert f"Balance due: USD {total / 100:.2f}" in statement(
        store, account.id, as_of=past.isoformat()
    )

    today = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert today[account.id].owed_cents == total - 5_000
    assert sum(aged_debt(store).values()) == total - 5_000


def test_two_credits_that_add_up_hand_back_the_whole_tax(store, account, site, contract) -> None:
    """Rounding each note on its own must not lose or invent a cent of tax."""
    billing, invoice = _issued(
        store, account, site, contract, code="WO-984", technician_code="T-984", tax=1_900
    )
    issued = billing.get(invoice.id)
    first = _credit(billing, invoice, number="CN-984", amount=10_000, reason="Part one")
    second = _credit(
        billing,
        invoice,
        number="CN-985",
        amount=issued.total_cents - 10_000,
        reason="Part two",
    )

    assert first.tax_cents + second.tax_cents == issued.tax_cents
    assert billing.outstanding_cents(invoice.id) == 0


def test_a_tiny_credit_and_the_rest_do_not_over_refund_the_tax(
    store, account, site, contract
) -> None:
    """Rounding two notes on their own can hand back a cent more tax than was charged."""
    from fieldmark.domain.reporting import tax_by_quarter

    billing, invoice = _issued(
        store, account, site, contract, code="WO-985", technician_code="T-985", tax=1_900
    )
    issued = billing.get(invoice.id)
    small = _credit(billing, invoice, number="CN-986", amount=50, reason="A coffee")
    rest = _credit(
        billing,
        invoice,
        number="CN-987",
        amount=issued.total_cents - 50,
        reason="The rest of it",
    )

    assert small.tax_cents + rest.tax_cents == issued.tax_cents
    quarter = tax_by_quarter(store, year=2026).quarters[0]
    assert quarter.due_cents == 0


def test_no_split_of_an_invoice_hands_back_more_tax_than_it_charged() -> None:
    """Every way of splitting a credit returns the tax, to the cent."""
    from fieldmark.domain.billing_reads import credit_tax

    total, tax = 10_000, 1_900
    for first in (1, 50, 500, 2_500, 4_999, 5_000, 9_999):
        opening = credit_tax(total, tax, amount_cents=first, credited_before_cents=0)
        rest = credit_tax(total, tax, amount_cents=total - first, credited_before_cents=first)
        assert opening + rest == tax, f"a split at {first} returned {opening + rest}"


def test_a_statement_for_a_past_day_still_shows_a_credit_that_stood_then(
    store, account, site, contract
) -> None:
    """A note reversed today stood last month, and that month's statement says so."""
    from fieldmark.domain.reporting import statement

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-986",
        technician_code="T-986",
        issued_on="2026-02-01",
    )
    total = billing.get(invoice.id).total_cents
    note = _credit(
        billing, invoice, number="CN-988", amount=1_000, reason="Goodwill", day="2026-02-05"
    )
    billing.reverse_credit(note.id, reason="The customer was right")

    past = statement(store, account.id, as_of="2026-02-28")
    assert f"Balance due: USD {(total - 1_000) / 100:.2f}" in past
    assert "credit CN-988" in past

    today = statement(store, account.id)
    assert f"Balance due: USD {total / 100:.2f}" in today
    assert "credit CN-988" not in today


def test_voiding_an_invoice_records_the_day_it_left_the_book(
    store, account, site, contract
) -> None:
    """A past statement needs to know whether the invoice had gone by then."""
    billing, invoice = _issued(
        store, account, site, contract, code="WO-987", technician_code="T-987"
    )
    billing.void(invoice.id, "raised against the wrong contract")

    row = store.query_one("SELECT voided_at FROM invoices WHERE id = ?", (invoice.id,))
    assert row is not None
    assert row.optional_text("voided_at") is not None
    assert row.text("voided_at").startswith(store.clock.now().date().isoformat())


def test_a_statement_for_a_past_day_shows_an_invoice_voided_since(
    store, account, site, contract
) -> None:
    """Voiding is something that happened; it does not reach back into last month."""
    from fieldmark.domain.reporting import statement

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-988",
        technician_code="T-988",
        issued_on="2026-02-01",
    )
    total = billing.get(invoice.id).total_cents
    billing.void(invoice.id, "raised against the wrong contract")

    past = statement(store, account.id, as_of="2026-02-28")
    assert f"invoice {invoice.number}" in past
    assert f"Balance due: USD {total / 100:.2f}" in past

    today = statement(store, account.id)
    assert f"invoice {invoice.number}" not in today


def test_a_past_day_still_owes_an_invoice_voided_since(store, account, site, contract) -> None:
    """The three dated answers keep an invoice that was money on the day asked."""
    from fieldmark.domain.reporting import account_report, aged_debt, overdue_invoices

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-989",
        technician_code="T-989",
        issued_on="2026-02-01",
    )
    total = billing.get(invoice.id).total_cents
    store.execute("UPDATE invoices SET due_on = '2026-02-15' WHERE id = ?", (invoice.id,))
    billing.void(invoice.id, "raised against the wrong contract")

    past = date(2026, 2, 28)
    accounts = {row.customer_id: row for row in account_report(store, days=365, until=past).rows}
    assert accounts[account.id].owed_cents == total
    assert sum(aged_debt(store, as_of=past).values()) == total
    assert [row.number for row in overdue_invoices(store, account.id, as_of=past)] == [
        invoice.number
    ]

    today = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert today[account.id].owed_cents == 0
    assert sum(aged_debt(store).values()) == 0
    assert overdue_invoices(store, account.id) == []


def test_a_month_of_revenue_says_what_it_kept_after_refunds(store, account, site, contract) -> None:
    """Money handed back is money the month did not keep.

    The month's collection was the payments received, with no word for what went
    back out, so a month that took 200 in and handed 150 back read as a good
    month.
    """
    from fieldmark.domain.reporting import revenue_by_month

    billing, invoice = _issued(
        store, account, site, contract, code="WO-940", technician_code="T-940", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash")
    billing.record_refund(
        invoice.id, amount_cents=1_500, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )

    month = {row.month: row for row in revenue_by_month(store, months=3)}["2026-03"]
    assert month.collected_cents == total
    assert month.refunded_cents == 1_500
    assert month.cash_cents == total - 1_500


def test_a_refund_opens_the_balance_on_the_day_it_went_back(store, account, site, contract) -> None:
    """A past day's debt is what had been paid by then, not what was paid since.

    The invoice was settled on the 2nd and two thousand went back on the 20th.
    On the 10th the customer owed nothing; from the 20th they owed the money
    that was handed back, and a statement re-sent for either day has to say so.
    """
    from fieldmark.domain.reporting import aged_debt, statement

    billing, invoice = _issued(
        store, account, site, contract, code="WO-1001", technician_code="T-1001", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash", day="2026-03-02")
    advance_to(store, "2026-03-20")
    billing.record_refund(
        invoice.id, amount_cents=2_000, paid_on="2026-03-20", method="cash", reason="overpaid"
    )

    assert sum(aged_debt(store, as_of=date(2026, 3, 10)).values()) == 0
    assert sum(aged_debt(store, as_of=date(2026, 3, 25)).values()) == 2_000
    assert "Balance due: USD 0.00" in statement(store, account.id, as_of="2026-03-10")
    assert "Balance due: USD 20.00" in statement(store, account.id, as_of="2026-03-25")


def test_a_statement_reads_a_void_day_where_the_operator_is(store, account, site, contract) -> None:
    """An invoice voided after midnight in Cairo still stood on the day before."""
    from datetime import timedelta

    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting.documents import statement
    from tests.support import _issued

    store.zone = "Africa/Cairo"
    billing = BillingService(store)
    _, invoice = _issued(store, account, site, contract, code="WO-ZS", technician_code="T-ZS")
    store.clock.advance(timedelta(hours=14, minutes=30))
    billing.void(invoice.id, reason="Raised in error")
    page = statement(store, account.id, as_of="2026-03-02")
    assert invoice.number in page


def test_an_invoice_voided_after_midnight_is_not_counted_on_the_day_before(
    store, account, site, contract
) -> None:
    """The balance as of a day is the balance where the operator's day ends."""
    from datetime import date, timedelta

    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting.money import aged_debt
    from tests.support import _issued

    store.zone = "Africa/Cairo"
    billing = BillingService(store)
    _, invoice = _issued(store, account, site, contract, code="WO-ZV", technician_code="T-ZV")
    store.clock.advance(timedelta(hours=14, minutes=30))
    billing.void(invoice.id, reason="Raised in error")
    assert aged_debt(store, as_of=date(2026, 3, 2)) != {}
    assert sum(aged_debt(store, as_of=date(2026, 3, 3)).values()) == 0
