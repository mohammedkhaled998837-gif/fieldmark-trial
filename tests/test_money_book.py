"""One book, every case at once: the reports have to agree with each other.

Each test here asks several reports about the same book and checks they answer
out of the same figures, including after a random run of payments, credits,
reversals, voids and refunds.
"""

from __future__ import annotations

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.desk_day import advance_to
from tests.support import BOOK_OPS, SERIAL, UTC_DAY, _credit, _issued, _pay


def _a_book_with_every_case(store, account, site, contract) -> dict:
    """One book carrying every case: paid, part paid, credited, reversed, void.

    Returns the service, the invoices and the figures the reports should agree
    on, so a test can ask its own question without rebuilding the book.
    """
    billing, settled = _issued(
        store, account, site, contract, code="WO-960", technician_code="T-960", tax=1_900
    )
    settled_total = billing.get(settled.id).total_cents
    _pay(billing, settled, amount=settled_total, method="bank_transfer")

    _, part = _issued(
        store, account, site, contract, code="WO-961", technician_code="T-961", tax=1_900
    )
    part_total = billing.get(part.id).total_cents
    _pay(billing, part, amount=500, method="cash")

    _, credited = _issued(
        store, account, site, contract, code="WO-962", technician_code="T-962", tax=1_900
    )
    credited_total = billing.get(credited.id).total_cents
    _credit(billing, credited, number="CN-962", amount=600, reason="Goodwill")

    _, reversed_invoice = _issued(
        store, account, site, contract, code="WO-963", technician_code="T-963", tax=1_900
    )
    reversed_total = billing.get(reversed_invoice.id).total_cents
    note = _credit(billing, reversed_invoice, number="CN-963", amount=700, reason="In error")
    billing.reverse_credit(note.id, reason="The customer was right")

    _, voided = _issued(
        store, account, site, contract, code="WO-964", technician_code="T-964", tax=1_900
    )
    billing.void(voided.id, "raised against the wrong contract")

    billed = settled_total + part_total + credited_total + reversed_total
    collected = settled_total + 500
    credited_back = 600
    owed = billed - collected - credited_back

    return {
        "billing": billing,
        "invoices": (settled, part, credited, reversed_invoice, voided),
        "billed": billed,
        "collected": collected,
        "credited": credited_back,
        "owed": owed,
    }


def test_the_book_agrees_on_every_case_at_once(store, account, site, contract) -> None:
    """One book carrying every case: paid, part paid, credited, reversed, void.

    Each report asks the book its own question, and they all have to answer out
    of the same figures. A case that one report counts and another forgets shows
    up here as a disagreement rather than as a number nobody checked.
    """
    from fieldmark.domain.reporting import (
        account_report,
        aged_debt,
        credit_notes,
        payments,
        revenue_by_month,
        statement,
    )

    book = _a_book_with_every_case(store, account, site, contract)
    billing = book["billing"]
    owed = book["owed"]
    billed = book["billed"]
    collected = book["collected"]
    credited_back = book["credited"]

    accounts = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert accounts[account.id].owed_cents == owed
    assert sum(aged_debt(store).values()) == owed
    assert f"Balance due: USD {owed / 100:.2f}" in statement(store, account.id)

    assert payments(store).total_cents == collected
    assert [row.number for row in credit_notes(store).rows] == ["CN-962"]

    months = {row.month: row for row in revenue_by_month(store, months=12)}
    assert months["2026-03"].billed_cents == billed
    assert months["2026-03"].collected_cents == collected
    assert months["2026-03"].credited_cents == credited_back

    from fieldmark.domain.billing_reads import status_for_balance
    from fieldmark.domain.checks import run_checks

    for invoice in book["invoices"]:
        found = billing.get(invoice.id)
        if found.status == "void":
            continue
        assert found.status == status_for_balance(
            found.total_cents, billing.outstanding_cents(found.id)
        )

    money_rules = {
        "invoice with no lines",
        "invoice settled above its total",
        "contract period billed twice",
        "credit notes above what was billed",
    }
    flagged = {finding.rule for finding in run_checks(store).findings} & money_rules
    assert flagged == set()


def _make_moves(billing, invoice, steps, *, serial: int, day: str):
    """Make the moves in the order they came, and say what the book should hold.

    A refused move is skipped: the test is about what the book says after the
    moves it took, not about which ones were refused.
    """
    from fieldmark.errors import UnusableInputError

    total = billing.get(invoice.id).total_cents
    paid = 0
    credited = 0
    standing: list[tuple[str, int]] = []
    for kind, amount in steps:
        current = billing.get(invoice.id)
        outstanding = max(0, total - paid - credited)
        try:
            if kind == "pay":
                if current.status not in ("issued", "part_paid") or amount > outstanding:
                    raise UnusableInputError("refused")
                billing.record_payment(
                    invoice.id, amount_cents=amount, received_on=day, method="cash"
                )
                paid += amount
            elif kind == "credit":
                if amount > outstanding:
                    raise UnusableInputError("refused")
                note = billing.credit(
                    invoice.id,
                    number=f"CN-R{serial}-{len(standing)}-{amount}",
                    amount_cents=amount,
                    reason="goodwill",
                    issued_on=day,
                )
                credited += amount
                standing.append((note.id, amount))
            elif kind == "reverse":
                if not standing:
                    raise UnusableInputError("refused")
                note_id, note_amount = standing.pop(0)
                billing.reverse_credit(note_id, reason="entered in error")
                credited -= note_amount
            else:
                if current.status == "paid" or paid + credited:
                    raise UnusableInputError("refused")
                billing.void(invoice.id, "wrong contract")
        except UnusableInputError:
            continue

    return paid, credited


@given(
    steps=st.lists(
        st.tuples(st.sampled_from(BOOK_OPS), st.integers(min_value=1, max_value=120_000)),
        min_size=1,
        max_size=8,
    )
)
@settings(
    max_examples=25,
    deadline=None,
    # The database is deliberately kept between examples: each one writes its
    # own invoice under its own number and the book-wide checks sum every live
    # invoice, so an earlier example's rows are part of the book being checked
    # rather than leftover state that changes the answer.
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_any_order_of_payments_credits_and_voids_leaves_one_book(
    store, account, site, contract, steps
) -> None:
    """Whatever order money and credits arrive in, every report reads one book.

    A fixed case only covers the order somebody thought of. This walks random
    sequences of payments, credits, reversals and voids on one invoice and
    checks the same invariants after every one of them: the status is what the
    balance says, the balance is what the ledger says, and the book-wide totals
    are the sum of the invoices rather than a number of their own.
    """
    from fieldmark.domain.billing_reads import status_for_balance
    from fieldmark.domain.reporting import account_report, aged_debt, credit_notes, payments

    serial = next(SERIAL)
    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code=f"WO-R{serial}",
        technician_code=f"T-R{serial}",
        tax=1_900,
    )
    day = UTC_DAY
    total = billing.get(invoice.id).total_cents

    paid, credited = _make_moves(billing, invoice, steps, serial=serial, day=day)
    total = billing.get(invoice.id).total_cents
    found = billing.get(invoice.id)
    if found.status == "void":
        assert billing.outstanding_cents(invoice.id) == 0
    else:
        assert paid + credited <= total
        assert billing.paid_cents(invoice.id) == paid
        assert billing.credited_cents(invoice.id) == credited
        assert billing.outstanding_cents(invoice.id) == total - paid - credited
        assert found.status == status_for_balance(total, total - paid - credited)

    live = [billing.outstanding_cents(row.id) for row in billing.list_all() if row.status != "void"]
    accounts = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert sum(aged_debt(store).values()) == sum(live)
    assert accounts[account.id].owed_cents <= sum(live)
    assert payments(store).total_cents == sum(row.amount_cents for row in payments(store).rows)
    assert all(row.amount_cents > 0 for row in credit_notes(store).rows)


def test_a_void_invoice_owes_nothing_when_the_service_is_asked(
    store, account, site, contract
) -> None:
    """The Python balance rule and `not_void_sql` have to say the same thing.

    Every report leaves a void invoice out, but the service's own balance
    answered with the whole total, so anything asking it directly got a figure
    the reports would never show.
    """
    billing, invoice = _issued(
        store, account, site, contract, code="WO-990", technician_code="T-990"
    )
    billing.void(invoice.id, "raised against the wrong contract")
    assert billing.outstanding_cents(invoice.id) == 0
    assert billing.get(invoice.id).status == "void"


def test_a_refund_cannot_be_more_than_the_invoice_still_holds(
    store, account, site, contract
) -> None:
    """Money back is money that came in, less money already handed back."""
    from fieldmark.errors import ConflictError

    billing, invoice = _issued(
        store, account, site, contract, code="WO-991", technician_code="T-991", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=2_000, method="cash")
    assert billing.refundable_cents(invoice.id) == 2_000

    billing.record_refund(
        invoice.id, amount_cents=2_000, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )
    assert billing.refundable_cents(invoice.id) == 0
    assert billing.refunds(invoice.id)[0].amount_cents == 2_000
    with pytest.raises(ConflictError):
        billing.record_refund(
            invoice.id, amount_cents=1, paid_on=UTC_DAY, method="cash", reason="again"
        )
    assert billing.get(invoice.id).total_cents == total


def test_a_credit_note_cannot_fund_a_refund(store, account, site, contract) -> None:
    """Crediting a wrong bill is not money in the till, so it is not money back."""
    from fieldmark.errors import ConflictError

    billing, invoice = _issued(
        store, account, site, contract, code="WO-992", technician_code="T-992", tax=1_900
    )
    _credit(billing, invoice, number="CN-992", amount=5_000, reason="wrong labour")
    assert billing.refundable_cents(invoice.id) == 0
    with pytest.raises(ConflictError):
        billing.record_refund(
            invoice.id, amount_cents=5_000, paid_on=UTC_DAY, method="cash", reason="wrong labour"
        )


def test_handing_money_back_opens_the_balance_again(store, account, site, contract) -> None:
    """A refund is money the invoice no longer holds, so it owes it again.

    The invoice was paid in full and then ten pounds went back to the customer.
    They have paid ten pounds less than the bill, so the balance, the status and
    every report have to say ten pounds again; leaving it marked paid with
    nothing owed was the book claiming money it had given away.
    """
    from fieldmark.domain.reporting import account_report, aged_debt, statement

    billing, invoice = _issued(
        store, account, site, contract, code="WO-993", technician_code="T-993", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="bank_transfer")
    billing.record_refund(
        invoice.id, amount_cents=1_000, paid_on=UTC_DAY, method="bank_transfer", reason="goodwill"
    )
    found = billing.get(invoice.id)
    assert found.status == "part_paid"
    assert billing.outstanding_cents(invoice.id) == 1_000
    accounts = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert accounts[account.id].owed_cents == 1_000
    assert sum(aged_debt(store).values()) == 1_000
    assert "Balance due: USD 10.00" in statement(store, account.id)


def test_the_refund_list_totals_what_went_back_by_method(store, account, site, contract) -> None:
    """Money out is listed the way money in is, and a void bill has none."""
    from fieldmark.domain.reporting import refunds

    billing, first = _issued(
        store, account, site, contract, code="WO-994", technician_code="T-994", tax=1_900
    )
    total = billing.get(first.id).total_cents
    _pay(billing, first, amount=total, method="bank_transfer")
    billing.record_refund(
        first.id, amount_cents=1_500, paid_on=UTC_DAY, method="bank_transfer", reason="overpaid"
    )
    billing.record_refund(
        first.id, amount_cents=500, paid_on=UTC_DAY, method="cash", reason="price promise"
    )
    listed = refunds(store)
    assert listed.amount_cents == 2_000
    assert listed.by_method == {"bank_transfer": 1_500, "cash": 500}
    assert [row.invoice_number for row in listed.rows] == [first.number, first.number]

    _, second = _issued(
        store, account, site, contract, code="WO-995", technician_code="T-995", tax=1_900
    )
    _pay(billing, second, amount=billing.get(second.id).total_cents, method="cash")
    billing.record_refund(
        second.id, amount_cents=1_000, paid_on=UTC_DAY, method="cash", reason="wrong job"
    )
    store.execute("UPDATE invoices SET status = 'void' WHERE id = ?", (second.id,))
    assert [row.invoice_number for row in refunds(store).rows] == [first.number, first.number]


def test_a_refund_cannot_be_dated_before_the_invoice_went_out(
    store, account, site, contract
) -> None:
    """Money cannot go back before the bill it came from was sent.

    A statement for a day between the two would show a refund against an invoice
    that was not in the window yet: money leaving an account that had nothing
    on it.
    """
    from fieldmark.errors import ValidationError

    billing, invoice = _issued(
        store, account, site, contract, code="WO-996", technician_code="T-996", tax=1_900
    )
    advance_to(store, "2026-03-10")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-03-10")
    with pytest.raises(ValidationError) as raised:
        billing.record_refund(
            invoice.id, amount_cents=500, paid_on="2026-03-01", method="cash", reason="early"
        )
    assert raised.value.context["field"] == "paid_on"


def test_a_refund_dated_before_its_invoice_is_flagged(store, account, site, contract) -> None:
    """An old book can hold the case the rule now refuses, and the checks say so."""
    from fieldmark.domain.checks import run_checks

    billing, invoice = _issued(
        store, account, site, contract, code="WO-997", technician_code="T-997", tax=1_900
    )
    advance_to(store, "2026-03-10")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-03-10")
    billing.record_refund(
        invoice.id, amount_cents=500, paid_on="2026-03-10", method="cash", reason="overpaid"
    )
    # The rule refuses this now, so the only way to hold one is an older book.
    store.execute("UPDATE refunds SET paid_on = '2026-03-01' WHERE invoice_id = ?", (invoice.id,))
    flagged = {finding.rule for finding in run_checks(store).findings}
    assert "refund dated before its invoice" in flagged


def test_a_void_invoice_takes_no_refund(store, account, site, contract) -> None:
    """A bill that never stood never held money, so nothing can go back off it."""
    from fieldmark.errors import ConflictError

    billing, invoice = _issued(
        store, account, site, contract, code="WO-998", technician_code="T-998", tax=1_900
    )
    advance_to(store, "2026-03-10")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-03-10")
    store.execute("UPDATE invoices SET status = 'void' WHERE id = ?", (invoice.id,))
    with pytest.raises(ConflictError):
        billing.record_refund(
            invoice.id, amount_cents=500, paid_on="2026-03-10", method="cash", reason="wrong"
        )


def test_a_book_that_holds_a_payment_on_a_void_invoice_is_flagged(
    store, account, site, contract
) -> None:
    """Voiding refuses an invoice that took money, so only an old book can hold one."""
    from fieldmark.domain.checks import run_checks

    billing, invoice = _issued(
        store, account, site, contract, code="WO-999", technician_code="T-999", tax=1_900
    )
    advance_to(store, "2026-03-10")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-03-10")
    store.execute("UPDATE invoices SET status = 'void' WHERE id = ?", (invoice.id,))
    flagged = {finding.rule for finding in run_checks(store).findings}
    assert "payment on a void invoice" in flagged


def test_a_refund_above_the_money_received_is_flagged(store, account, site, contract) -> None:
    """A refund can never exceed what came in, and the checks say when a book does."""
    from fieldmark.domain.checks import run_checks

    billing, invoice = _issued(
        store, account, site, contract, code="WO-1000", technician_code="T-1000", tax=1_900
    )
    advance_to(store, "2026-03-10")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-03-10")
    billing.record_refund(
        invoice.id, amount_cents=500, paid_on="2026-03-10", method="cash", reason="overpaid"
    )
    store.execute("UPDATE refunds SET amount_cents = 5000 WHERE invoice_id = ?", (invoice.id,))
    flagged = {finding.rule for finding in run_checks(store).findings}
    assert "refund above the money received" in flagged


def test_a_refund_cannot_be_dated_before_the_money_arrived(store, account, site, contract) -> None:
    """Money cannot go back on a day before it came in."""
    from fieldmark.errors import ValidationError

    billing, invoice = _issued(
        store, account, site, contract, code="WO-993", technician_code="T-993"
    )
    advance_to(store, "2026-03-10")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-03-10")
    with pytest.raises(ValidationError):
        billing.record_refund(
            invoice.id, amount_cents=500, paid_on="2026-03-09", method="cash", reason="overpaid"
        )
    billing.record_refund(
        invoice.id, amount_cents=500, paid_on="2026-03-10", method="cash", reason="overpaid"
    )
    assert billing.refundable_cents(invoice.id) == 500


def test_an_invoice_with_a_credit_note_cannot_be_voided(store, account, site, contract) -> None:
    """A credit note counts in the tax filing; a void invoice counts in neither half."""
    from fieldmark.errors import ConflictError

    billing, invoice = _issued(
        store, account, site, contract, code="WO-994", technician_code="T-994", tax=1_900
    )
    _credit(billing, invoice, number="CN-994", amount=1_000, reason="wrong travel")
    with pytest.raises(ConflictError):
        billing.void(invoice.id, "raised against the wrong contract")


def test_an_exempt_account_is_charged_no_tax(store, account, site, contract) -> None:
    """The certificate covers every bill, whatever the contract or the caller asks for."""
    store.execute("UPDATE customers SET tax_exempt = 1 WHERE id = ?", (account.id,))
    billing, invoice = _issued(
        store, account, site, contract, code="WO-995", technician_code="T-995", tax=1_900
    )
    billed = billing.get(invoice.id)
    assert billed.tax_cents == 0
    assert billed.total_cents == billed.subtotal_cents
    assert {line.tax_rate_bp for line in billing.lines(invoice.id)} == {0}


def test_a_credit_raised_after_midnight_takes_the_operator_day(
    store, account, site, contract
) -> None:
    """A note with no day given is dated where the operator is, not in UTC."""
    from datetime import timedelta

    from fieldmark.domain.billing import BillingService

    store.zone = "Africa/Cairo"
    billing = BillingService(store)
    _, invoice = _issued(store, account, site, contract, code="WO-ZN", technician_code="T-ZN")
    store.clock.advance(timedelta(hours=14, minutes=30))
    note = billing.credit(
        invoice.id, number="CN-ZN", amount_cents=100, reason="Goodwill", issued_on=None
    )
    assert note.issued_on == "2026-03-03"
