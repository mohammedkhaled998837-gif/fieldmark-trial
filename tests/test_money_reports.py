"""Every list and every report that reads the money, checked against the book.

A window, a credit list, a payment list, an overdue list and a statement all
answer out of the same rows, so a rule one of them forgets shows up here.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date

import pytest

from tests.desk_day import advance_to
from tests.support import UTC_DAY, _credit, _invoice, _issued, _pay


def test_an_invoice_with_money_on_it_cannot_be_voided(store, account, site, contract) -> None:
    """Voiding would leave the customer's payment standing nowhere."""
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.errors import ConflictError

    technician = TechnicianRepository(store).create(code="T-93", name="Laila Hosny")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-914")
    billing.issue(invoice.id, issued_on=UTC_DAY)
    _pay(
        billing,
        invoice,
        amount=1_000,
        method="cash",
    )
    with pytest.raises(ConflictError):
        billing.void(invoice.id, "raised in error")
    assert billing.get(invoice.id).status == "part_paid"

    second = TechnicianRepository(store).create(code="T-94", name="Bassem Aly")
    other_billing, other = _invoice(store, account, site, contract, second, code="WO-915")
    other_billing.issue(other.id, issued_on=UTC_DAY)
    _credit(
        other_billing,
        other,
        number="CN-915",
        amount=300,
        reason="Goodwill",
    )
    with pytest.raises(ConflictError):
        other_billing.void(other.id, "raised in error")


def test_a_window_leaves_out_an_invoice_billed_before_it(store, account, site, contract) -> None:
    """The window is the question: what did the last N days earn, not the year."""
    from fieldmark.domain.reporting import profit_by_customer
    from fieldmark.domain.reporting.window import window
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-95", name="Nada Shawky")
    from tests.support import work_day

    with work_day(store, "2026-01-05"):
        billing, invoice = _invoice(store, account, site, contract, technician, code="WO-916")
    billing.issue(invoice.id, issued_on="2026-01-05")

    today = store.clock.now().date()
    narrow = window(store, days=7, until=today)
    rows = profit_by_customer(store, window=narrow)
    assert all(row.costs.billed_cents == 0 for row in rows)
    assert profit_by_customer(store)[0].costs.billed_cents > 0


def test_the_credit_list_shows_what_was_taken_off_and_why(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import credit_notes

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-917",
        technician_code="T-96",
        tax=1_900,
    )
    _credit(
        billing,
        invoice,
        number="CN-917",
        amount=1_500,
        reason="Filter returned",
    )

    listed = credit_notes(store)
    assert [row.number for row in listed.rows] == ["CN-917"]
    row = listed.rows[0]
    assert row.invoice_number == invoice.number
    assert row.customer_code == account.code
    assert row.amount_cents == 1_500
    assert row.tax_cents > 0
    assert row.reason == "Filter returned"
    assert listed.amount_cents == 1_500
    assert listed.tax_cents == row.tax_cents


def test_a_credit_on_a_void_invoice_is_not_listed(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import credit_notes

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-918",
        technician_code="T-97",
    )
    billing.void(invoice.id, "raised in error")

    assert credit_notes(store).rows == []


def test_the_payment_list_totals_what_arrived_by_method(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import payments

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-919",
        technician_code="T-98",
    )
    billing.record_payment(
        invoice.id, amount_cents=1_000, received_on=UTC_DAY, method="cash", reference="R-1"
    )
    _pay(
        billing,
        invoice,
        amount=500,
    )

    listed = payments(store)
    assert listed.total_cents == 1_500
    assert listed.by_method == {"cash": 1_000, "bank_transfer": 500}
    assert [row.invoice_number for row in listed.rows] == [invoice.number, invoice.number]
    assert {row.reference for row in listed.rows} == {"R-1", None}
    assert listed.rows[0].customer_code == account.code


def test_the_contract_ranking_agrees_with_the_contract_margin(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting import margin, profit_by_contract

    _billing, _invoice_row = _issued(
        store,
        account,
        site,
        contract,
        code="WO-920",
        technician_code="T-99",
        part=True,
    )

    ranked = profit_by_contract(store)
    assert [row.code for row in ranked] == [contract.code]
    assert ranked[0].margin_cents == margin(store, contract.id).margin_cents
    assert ranked[0].costs.parts_cost_cents > 0


def test_one_customer_two_invoices_and_every_report_agreeing(
    store, account, site, contract
) -> None:
    """Credit one invoice down, pay the other in part: four reports, one balance."""
    from fieldmark.domain.reporting import account_report, aged_debt, statement
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-100", name="Fady Nabil")
    billing, settled = _invoice(store, account, site, contract, technician, code="WO-921")
    billing.issue(settled.id, issued_on=UTC_DAY)
    settled_total = billing.get(settled.id).total_cents
    _credit(
        billing,
        settled,
        number="CN-921",
        amount=700,
        reason="Goodwill",
    )
    _pay(
        billing,
        settled,
        amount=settled_total - 700,
    )
    assert billing.get(settled.id).status == "paid"

    second = TechnicianRepository(store).create(code="T-101", name="Ghada Amin")
    open_billing, open_invoice = _invoice(store, account, site, contract, second, code="WO-922")
    open_billing.issue(open_invoice.id, issued_on=UTC_DAY)
    open_total = open_billing.get(open_invoice.id).total_cents
    _pay(
        open_billing,
        open_invoice,
        amount=1_000,
        method="cash",
    )

    owed = open_total - 1_000
    rows = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert rows[account.id].owed_cents == owed
    assert sum(aged_debt(store).values()) == owed
    assert f"Balance due: USD {owed / 100:.2f}" in statement(store, account.id)


def test_the_account_report_reads_the_balance_as_it_stood_that_day(
    store, account, site, contract
) -> None:
    """Money that arrived later does not settle a debt owed on the report's day."""
    from fieldmark.domain.reporting import account_report
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-102", name="Amira Youssef")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-923")
    billing.issue(invoice.id, issued_on="2026-03-02")
    total = billing.get(invoice.id).total_cents
    advance_to(store, "2026-05-20")
    _pay(billing, invoice, amount=total, method="cash", day="2026-05-20")

    as_of_march = {
        row.customer_id: row
        for row in account_report(store, days=365, until=date(2026, 3, 31)).rows
    }
    as_of_june = {
        row.customer_id: row
        for row in account_report(store, days=365, until=date(2026, 6, 30)).rows
    }
    assert as_of_march[account.id].owed_cents == total
    assert as_of_june[account.id].owed_cents == 0


def test_aged_debt_can_be_read_as_it_stood_that_day(store, account, site, contract) -> None:
    """A debt owed in March is still owed in March, even if it was paid in May."""
    from fieldmark.domain.reporting import aged_debt
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-103", name="Kamal Farid")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-924")
    billing.issue(invoice.id, issued_on="2026-03-02")
    total = billing.get(invoice.id).total_cents
    advance_to(store, "2026-05-20")
    _pay(billing, invoice, amount=total, method="cash", day="2026-05-20")

    march = aged_debt(store, as_of=date(2026, 3, 31))
    june = aged_debt(store, as_of=date(2026, 6, 30))
    assert sum(march.values()) == total
    assert sum(june.values()) == 0


def test_overdue_reads_the_book_as_it_stood_that_day(store, account, site, contract) -> None:
    """An invoice late in March stays late in March, whatever happened in May."""
    from fieldmark.domain.reporting import overdue_invoices
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-104", name="Rasha Hamdy")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-925")
    billing.issue(invoice.id, issued_on="2026-03-02")
    total = billing.get(invoice.id).total_cents
    advance_to(store, "2026-05-20")
    _pay(billing, invoice, amount=total, method="cash", day="2026-05-20")

    due = date.fromisoformat(billing.get(invoice.id).due_on or "2026-04-01")
    before_payment = overdue_invoices(store, account.id, as_of=date(2026, 5, 1))
    after_payment = overdue_invoices(store, account.id, as_of=date(2026, 6, 30))
    assert due < date(2026, 5, 1)
    assert [item.number for item in before_payment] == [invoice.number]
    assert before_payment[0].outstanding_cents == total
    assert after_payment == []


def test_a_payment_on_a_void_invoice_is_not_collected_revenue(
    store, account, site, contract
) -> None:
    """Money recorded against an invoice that never stood is not income."""
    from fieldmark.domain.reporting import revenue_by_month
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-105", name="Hany Sobhy")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-926")
    billing.issue(invoice.id, issued_on=UTC_DAY)
    billing.void(invoice.id, "raised in error")
    store.execute(
        "INSERT INTO payments (id, invoice_id, amount_cents, received_on, method, reference,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "pay_01KJPRZB00K01KNJA6YD1YMGMC",
            invoice.id,
            500,
            UTC_DAY,
            "cash",
            None,
            f"{UTC_DAY}T00:00:00Z",
        ),
    )

    months = {row.month: row for row in revenue_by_month(store, months=12)}
    assert months.get("2026-03") is None


def test_a_statement_stops_at_the_day_it_was_sent(store, account, site, contract) -> None:
    """What happened after the statement belongs on the next one."""
    from fieldmark.domain.reporting import statement
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-106", name="Sahar Lotfy")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-927")
    billing.issue(invoice.id, issued_on="2026-03-02")
    total = billing.get(invoice.id).total_cents
    advance_to(store, "2026-05-20")
    _pay(billing, invoice, amount=1_000, method="cash", day="2026-05-20")

    march = statement(store, account.id, as_of="2026-03-31")
    june = statement(store, account.id, as_of="2026-06-30")
    assert f"Balance due: USD {total / 100:.2f}" in march
    assert f"Balance due: USD {(total - 1_000) / 100:.2f}" in june
    assert "2026-05-20" not in march
    assert "2026-05-20" in june


def test_every_money_report_agrees_on_one_book(store, account, site, contract) -> None:
    """The whole money surface read at once: one invoice paid, one credited, one void."""
    from fieldmark.domain.reporting import (
        account_report,
        aged_debt,
        credit_notes,
        overdue_invoices,
        payments,
        profit_by_contract,
        profit_by_customer,
        statement,
        tax_by_quarter,
    )

    paid_billing, paid = _issued(
        store, account, site, contract, code="WO-930", technician_code="T-110", tax=1_900
    )
    paid_total = paid_billing.get(paid.id).total_cents
    _pay(paid_billing, paid, amount=paid_total, method="bank_transfer")

    credit_billing, credited = _issued(
        store, account, site, contract, code="WO-931", technician_code="T-111"
    )
    credited_total = credit_billing.get(credited.id).total_cents
    _credit(credit_billing, credited, number="CN-931", amount=600, reason="Goodwill")

    void_billing, voided = _issued(
        store, account, site, contract, code="WO-932", technician_code="T-112"
    )
    void_billing.void(voided.id, "raised in error")

    owed = credited_total - 600
    accounts = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert accounts[account.id].owed_cents == owed
    assert sum(aged_debt(store).values()) == owed
    assert sum(item.outstanding_cents for item in overdue_invoices(store, account.id)) in {0, owed}
    assert f"Balance due: USD {owed / 100:.2f}" in statement(store, account.id)
    assert [row.invoice_number for row in payments(store).rows] == [paid.number]
    assert [row.number for row in credit_notes(store).rows] == ["CN-931"]
    assert tax_by_quarter(store, year=2026).quarters[0].invoices == 2
    net_billed = paid_billing.get(paid.id).subtotal_cents + credited_total
    assert profit_by_customer(store)[0].costs.billed_cents == net_billed
    assert [row.code for row in profit_by_contract(store)] == [contract.code]


def test_hours_on_a_cancelled_job_used_the_day_but_are_not_billable(
    store, account, site, contract
) -> None:
    """The time was spent, so it is booked; nothing can be billed for it."""
    from datetime import datetime, timezone

    from fieldmark.domain.reporting import utilisation
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = TechnicianRepository(store).create(code="T-120", name="Iman Galal")
    order = WorkOrderRepository(store).create(
        code="WO-940",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=datetime(2026, 3, 2, 9, tzinfo=timezone.utc),
        ended_at=datetime(2026, 3, 2, 11, tzinfo=timezone.utc),
        rate_cents=8_500,
        billable=True,
    )
    lifecycle.cancel(order.id, "customer withdrew the request")

    measured = utilisation(store, technician.id, days=7)
    assert measured.booked_minutes == 120
    assert measured.billable_minutes == 0


def test_a_credit_note_entered_in_error_can_be_taken_back_out(
    store, account, site, contract
) -> None:
    """A wrong credit note leaves the balance, the reports and the status behind."""
    from fieldmark.domain.reporting import aged_debt, credit_notes, tax_by_quarter
    from fieldmark.domain.technicians import TechnicianRepository

    TechnicianRepository(store).create(code="T-121", name="Osama Kamel")
    billing, invoice = _issued(
        store, account, site, contract, code="WO-941", technician_code="T-121b", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    note = _credit(billing, invoice, number="CN-941", amount=800, reason="Wrong customer")
    assert billing.outstanding_cents(invoice.id) == total - 800

    billing.reverse_credit(note.id, reason="credited the wrong invoice")

    assert billing.outstanding_cents(invoice.id) == total
    assert sum(aged_debt(store).values()) == total
    assert credit_notes(store).rows == []
    assert tax_by_quarter(store, year=2026).quarters[0].credited_tax_cents == 0
    assert billing.get(invoice.id).status == "issued"


def test_a_credit_that_settled_an_invoice_gives_it_back_when_reversed(
    store, account, site, contract
) -> None:
    """The invoice was marked paid by the credit; reversing it must undo that."""
    from fieldmark.domain.technicians import TechnicianRepository

    TechnicianRepository(store).create(code="T-122", name="Nabil Shawki")
    billing, invoice = _issued(
        store, account, site, contract, code="WO-942", technician_code="T-122b"
    )
    total = billing.get(invoice.id).total_cents
    note = _credit(billing, invoice, number="CN-942", amount=total, reason="Billed in error")
    assert billing.get(invoice.id).status == "paid"

    billing.reverse_credit(note.id, reason="the invoice was right after all")

    assert billing.get(invoice.id).status == "issued"
    assert billing.outstanding_cents(invoice.id) == total


def test_a_void_invoice_leaves_every_list_that_reads_the_rule(
    store, account, site, contract
) -> None:
    """One rule, ten queries: the lists that read it must all agree it is gone."""
    from fieldmark.domain.billing_reads import not_void_sql
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.reporting import credit_notes, payments, revenue_by_month

    billing, kept = _issued(
        store,
        account,
        site,
        contract,
        code="WO-930",
        technician_code="T-930",
        tax=1_900,
    )
    _pay(billing, kept, amount=1_000, method="cash")
    _credit(billing, kept, number="CN-930", amount=500, reason="Goodwill")
    _, dropped = _issued(
        store,
        account,
        site,
        contract,
        code="WO-931",
        technician_code="T-931",
        tax=1_900,
    )
    billing.void(dropped.id, "Billed to the wrong contract")

    assert [row.invoice_number for row in payments(store).rows] == [kept.number]
    assert [row.invoice_number for row in credit_notes(store).rows] == [kept.number]
    months = {row.month: row for row in revenue_by_month(store, months=12)}
    assert months["2026-03"].billed_cents == billing.get(kept.id).total_cents
    assert all(finding.reference != dropped.number for finding in run_checks(store).findings)
    assert not_void_sql("j") == "j.status <> 'void'"


def test_a_reversed_credit_is_not_money_on_the_overdue_list(store, account, site, contract) -> None:
    """A credit entered in error and taken out again never settled anything."""
    from fieldmark.domain.reporting import overdue_invoices

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-940",
        technician_code="T-940",
        issued_on="2026-03-02",
    )
    note = _credit(billing, invoice, number="CN-940", amount=1_000, reason="Wrong account")
    billing.reverse_credit(note.id, reason="The customer was right")
    store.execute("UPDATE invoices SET due_on = '2026-03-10' WHERE id = ?", (invoice.id,))

    rows = overdue_invoices(store, account.id, as_of=date(2026, 3, 20))
    assert len(rows) == 1
    assert rows[0].paid_cents == 0
    assert rows[0].outstanding_cents == rows[0].total_cents


def test_a_reversed_credit_does_not_cut_a_margin(store, account, site, contract) -> None:
    """A note entered in error and taken out again never reduced what was billed."""
    from fieldmark.domain.reporting import job_cost, margin

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-941",
        technician_code="T-941",
    )
    note = _credit(billing, invoice, number="CN-941", amount=1_000, reason="Wrong account")
    billing.reverse_credit(note.id, reason="The customer was right")

    total = billing.get(invoice.id).total_cents
    assert margin(store, contract.id).billed_cents == billing.get(invoice.id).subtotal_cents
    order = store.query_one(
        "SELECT work_order_id FROM invoice_lines"
        " WHERE invoice_id = ? AND work_order_id IS NOT NULL",
        (invoice.id,),
    )
    assert order is not None
    assert job_cost(store, order.text("work_order_id")).billed_cents == total


def test_a_reversed_credit_is_not_credited_in_the_revenue_months(
    store, account, site, contract
) -> None:
    """The month-by-month report counts credits that stand, and only those."""
    from fieldmark.domain.reporting import revenue_by_month

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-942",
        technician_code="T-942",
    )
    note = _credit(billing, invoice, number="CN-942", amount=1_000, reason="Wrong account")
    billing.reverse_credit(note.id, reason="The customer was right")

    months = {row.month: row for row in revenue_by_month(store, months=12)}
    assert months["2026-03"].credited_cents == 0
    assert months["2026-03"].billed_cents == billing.get(invoice.id).total_cents


def test_the_whole_surface_agrees_with_a_reversed_credit_on_the_book(
    store, account, site, contract
) -> None:
    """One book, one note entered in error: every report must read the same book.

    The reversed note is the case that broke four reports one at a time, so the
    surface is read whole: nothing may count it, and every figure that says
    what is owed has to agree with the rest.
    """
    from fieldmark.domain.reporting import (
        account_report,
        aged_debt,
        credit_notes,
        margin,
        payments,
        revenue_by_month,
        statement,
        tax_by_quarter,
    )

    billing, invoice = _issued(
        store, account, site, contract, code="WO-950", technician_code="T-950", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    note = _credit(billing, invoice, number="CN-950", amount=1_500, reason="Wrong account")
    billing.reverse_credit(note.id, reason="The customer was right")
    _pay(billing, invoice, amount=1_000, method="cash")

    owed = total - 1_000
    accounts = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert accounts[account.id].owed_cents == owed
    assert sum(aged_debt(store).values()) == owed
    assert f"Balance due: USD {owed / 100:.2f}" in statement(store, account.id)
    assert [row.invoice_number for row in payments(store).rows] == [invoice.number]
    assert credit_notes(store).rows == []
    months = {row.month: row for row in revenue_by_month(store, months=12)}
    assert months["2026-03"].credited_cents == 0
    assert months["2026-03"].billed_cents == total
    assert months["2026-03"].collected_cents == 1_000
    assert margin(store, contract.id).billed_cents == billing.get(invoice.id).subtotal_cents
    assert tax_by_quarter(store, year=2026).quarters[0].credited_tax_cents == 0


def test_the_payment_list_says_what_it_kept_after_refunds(store, account, site, contract) -> None:
    """Money out belongs beside money in, or the total reads better than it is."""
    from fieldmark.domain.reporting import payments

    billing, invoice = _issued(
        store, account, site, contract, code="WO-941", technician_code="T-941", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash")
    billing.record_refund(
        invoice.id, amount_cents=2_000, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )

    listed = payments(store)
    assert listed.total_cents == total
    assert listed.refunded_cents == 2_000
    assert listed.net_cents == total - 2_000


def test_the_refund_list_can_be_read_for_one_customer(store, account, site, contract) -> None:
    """One customer's money back, without the rest of the book in the way."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.reporting import refunds

    other = CustomerRepository(store).create(code="OTHER", name="Other Ltd", payment_terms_days=30)
    billing, mine = _issued(
        store, account, site, contract, code="WO-942", technician_code="T-942", tax=1_900
    )
    _pay(billing, mine, amount=1_000, method="cash")
    billing.record_refund(
        mine.id, amount_cents=400, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )
    assert refunds(store, customer_id=account.id).amount_cents == 400
    assert refunds(store, customer_id=other.id).amount_cents == 0
    assert refunds(store).amount_cents == 400


def test_a_statement_shows_the_money_that_went_back(store, account, site, contract) -> None:
    """The statement has to explain the balance, and a refund is part of it."""
    from fieldmark.domain.reporting import statement

    billing, invoice = _issued(
        store, account, site, contract, code="WO-943", technician_code="T-943", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="bank_transfer")
    billing.record_refund(
        invoice.id, amount_cents=2_500, paid_on=UTC_DAY, method="bank_transfer", reason="overpaid"
    )

    lines = statement(store, account.id).splitlines()
    assert any(f"refund on {invoice.number}" in line for line in lines)
    assert f"Balance due: USD {2_500 / 100:.2f}" in lines


def test_the_refund_list_can_be_read_by_method(store, account, site, contract, prepared) -> None:
    """The bank sees one total per method, so the list says one per method."""
    billing, invoice = _issued(
        store, account, site, contract, code="WO-944", technician_code="T-944", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash")
    billing.record_refund(
        invoice.id, amount_cents=1_200, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )
    billing.record_refund(
        invoice.id, amount_cents=300, paid_on=UTC_DAY, method="bank_transfer", reason="goodwill"
    )
    status, out, err = prepared("report", "refunds")
    assert status == 0, err
    assert "Refunded: USD 15.00" in out
    assert "cash: USD 12.00" in out
    assert "bank_transfer: USD 3.00" in out


def test_the_refund_list_can_be_read_for_one_method(store, account, site, contract) -> None:
    """One way back at a time, which is how a bank line is reconciled."""
    from fieldmark.domain.reporting import refunds

    billing, invoice = _issued(
        store, account, site, contract, code="WO-945", technician_code="T-945", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash")
    billing.record_refund(
        invoice.id, amount_cents=1_000, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )
    billing.record_refund(
        invoice.id, amount_cents=400, paid_on=UTC_DAY, method="bank_transfer", reason="goodwill"
    )
    assert refunds(store, method="cash").amount_cents == 1_000
    assert refunds(store, method="card").amount_cents == 0
    assert refunds(store).amount_cents == 1_400


def test_the_payment_list_can_be_read_for_one_customer_and_one_method(
    store, account, site, contract
) -> None:
    """A receipt question is about one account and one way it arrived."""
    from fieldmark.domain.customers import CustomerRepository
    from fieldmark.domain.reporting import payments

    other = CustomerRepository(store).create(code="OTHER2", name="Other Two", payment_terms_days=30)
    billing, mine = _issued(
        store, account, site, contract, code="WO-946", technician_code="T-946", tax=1_900
    )
    _pay(billing, mine, amount=1_000, method="cash")
    _pay(billing, mine, amount=500, method="card")
    assert payments(store, customer_id=account.id).total_cents == 1_500
    assert payments(store, customer_id=other.id).total_cents == 0
    assert payments(store, method="cash").total_cents == 1_000
    assert payments(store, method="cash", customer_id=account.id).total_cents == 1_000


def test_the_credit_list_can_show_the_notes_that_were_taken_back_out(
    store, account, site, contract
) -> None:
    """A month being reconciled may need the note that was reversed, and why."""
    from fieldmark.domain.reporting import credit_notes

    billing, invoice = _issued(
        store, account, site, contract, code="WO-947", technician_code="T-947", tax=1_900
    )
    note = _credit(billing, invoice, number="CN-947", amount=700, reason="entered wrong")
    billing.reverse_credit(note.id, reason="the customer was right")

    assert credit_notes(store).rows == []
    shown = credit_notes(store, include_reversed=True).rows
    assert [row.number for row in shown] == ["CN-947"]
    assert credit_notes(store, customer_id=account.id, include_reversed=True).amount_cents == 700


def test_cash_says_what_moved_and_what_it_kept(store, account, site, contract) -> None:
    """Money in and money out in the month the bank saw them."""
    from fieldmark.domain.reporting import cash_by_month

    billing, invoice = _issued(
        store, account, site, contract, code="WO-948", technician_code="T-948", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash")
    billing.record_refund(
        invoice.id, amount_cents=2_000, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )
    month = {row.month: row for row in cash_by_month(store, months=6)}["2026-03"]
    assert month.in_cents == total
    assert month.out_cents == 2_000
    assert month.net_cents == total - 2_000


def test_cash_leaves_out_a_void_invoice(store, account, site, contract) -> None:
    """A bill that never stood moved no money, whatever the old rows say."""
    from fieldmark.domain.reporting import cash_by_month

    billing, invoice = _issued(
        store, account, site, contract, code="WO-949", technician_code="T-949", tax=1_900
    )
    _pay(billing, invoice, amount=1_000, method="cash")
    store.execute("UPDATE invoices SET status = 'void' WHERE id = ?", (invoice.id,))
    assert cash_by_month(store, months=6) == []


def test_a_money_report_keeps_its_net_in_the_json(store, account, site, contract) -> None:
    """A figure the table shows has to be in the record a script reads."""
    from fieldmark.domain.reporting import cash_by_month, revenue_by_month

    billing, invoice = _issued(
        store, account, site, contract, code="WO-950", technician_code="T-950", tax=1_900
    )
    total = billing.get(invoice.id).total_cents
    _pay(billing, invoice, amount=total, method="cash")
    billing.record_refund(
        invoice.id, amount_cents=1_000, paid_on=UTC_DAY, method="cash", reason="overpaid"
    )

    cash = asdict(cash_by_month(store, months=3)[0])
    assert cash["net_cents"] == total - 1_000
    revenue = asdict(revenue_by_month(store, months=3)[0])
    assert revenue["cash_cents"] == total - 1_000
