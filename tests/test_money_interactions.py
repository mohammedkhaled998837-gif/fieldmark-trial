"""Money rules that only show themselves when two or three features meet.

A payment, a credit note and a void are each simple alone. These tests put them
together on one invoice and check that every report closes on the same figure.
"""

from __future__ import annotations

from datetime import date

import pytest

from tests.desk_day import advance_to
from tests.support import UTC_DAY, _an_asset, _credit, _invoice, _issued, _pay


def test_a_credit_and_a_payment_together_settle_the_invoice(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import aged_debt, statement

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-900",
        technician_code="T-80",
    )
    total = billing.get(invoice.id).total_cents

    advance_to(store, "2026-03-04")
    billing.credit(
        invoice.id,
        number="CN-900",
        amount_cents=2_000,
        reason="One hour not used",
        issued_on="2026-03-03",
    )
    assert billing.outstanding_cents(invoice.id) == total - 2_000
    billing.record_payment(
        invoice.id, amount_cents=total - 2_000, received_on="2026-03-04", method="bank_transfer"
    )

    settled = billing.get(invoice.id)
    assert settled.status == "paid"
    assert billing.outstanding_cents(invoice.id) == 0
    assert billing.settled_cents(invoice.id) == total
    assert aged_debt(store)["1-30 days late"] == 0
    document = statement(store, account.id)
    assert "Balance due: USD 0.00" in document


def test_a_payment_cannot_exceed_what_the_credit_left(store, account, site, contract) -> None:
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.errors import ConflictError

    technician = TechnicianRepository(store).create(code="T-81", name="Amr Said")
    billing, invoice = _invoice(store, account, site, contract, technician, code="WO-901")
    billing.issue(invoice.id, issued_on=UTC_DAY)
    total = billing.get(invoice.id).total_cents
    _credit(
        billing,
        invoice,
        number="CN-901",
        amount=1_000,
        reason="Goodwill",
    )
    with pytest.raises(ConflictError):
        _pay(
            billing,
            invoice,
            amount=total,
            method="cash",
        )


def test_a_credit_that_covers_the_invoice_marks_it_settled(store, account, site, contract) -> None:
    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-902",
        technician_code="T-82",
    )
    total = billing.get(invoice.id).total_cents
    _credit(
        billing,
        invoice,
        number="CN-902",
        amount=total,
        reason="Billed in error",
    )
    assert billing.get(invoice.id).status == "paid"
    assert billing.outstanding_cents(invoice.id) == 0


def test_a_void_invoice_is_not_debt_and_its_credit_is_not_revenue(
    store, account, site, contract
) -> None:
    from fieldmark.domain.reporting import aged_debt, revenue_by_month

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-903",
        technician_code="T-83",
    )
    billing.void(invoice.id, "Sent to the wrong account")

    assert aged_debt(store)["1-30 days late"] == 0
    months = {row.month: row for row in revenue_by_month(store, months=12)}
    assert "2026-03" not in months


def test_billing_stops_at_the_contract_end(store, account, site, asset) -> None:
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    contracts = ContractRepository(store)
    drafted = contracts.create(
        customer_id=account.id,
        code="PM-30",
        name="Short cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=30_000,
        labour_rate_cents=7_000,
        starts_on="2026-01-01",
        ends_on="2026-02-28",
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    ContractLifecycle(store).activate(drafted.id)

    periods = contracts.billing_periods(drafted.id, first="2026-01-01", last="2026-12-31")
    assert periods
    assert all(start <= date(2026, 2, 28) for start, _ in periods)
    assert all(start < date(2026, 3, 1) for start, _ in periods)


def test_one_credit_on_a_two_line_invoice_is_counted_once(store, account, site, contract) -> None:
    """A credit joins the invoice, not each line on it."""
    from fieldmark.domain.reporting import job_cost, margin

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-904",
        technician_code="T-84",
        part=True,
    )
    assert len(billing.lines(invoice.id)) == 2
    gross = billing.get(invoice.id).total_cents
    _credit(
        billing,
        invoice,
        number="CN-904",
        amount=1_500,
        reason="Filter returned",
    )

    assert margin(store, contract.id).billed_cents == gross - 1_500
    from fieldmark.domain.workorders import WorkOrderRepository

    order = WorkOrderRepository(store).find_by_code("WO-904")
    assert order is not None
    assert job_cost(store, order.id).billed_cents == gross - 1_500


def test_the_account_balance_agrees_with_the_statement(store, account, site, contract) -> None:
    """Owed on the account report, aged debt and the statement are one figure."""
    from fieldmark.domain.reporting import account_report, aged_debt, statement

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-905",
        technician_code="T-85",
    )
    total = billing.get(invoice.id).total_cents
    _credit(
        billing,
        invoice,
        number="CN-905",
        amount=1_000,
        reason="Late arrival",
    )
    _pay(billing, invoice, amount=1_000, method="cash")

    owed = total - 2_000
    rows = {row.customer_id: row for row in account_report(store, days=365).rows}
    assert rows[account.id].owed_cents == owed
    assert sum(aged_debt(store).values()) == owed
    assert f"Balance due: USD {owed / 100:.2f}" in statement(store, account.id)


def test_the_sql_balance_and_the_service_balance_agree(store, account, site, contract) -> None:
    """The rule is written twice by necessity - once per language - and must match.

    The number is worked out here from the records themselves, so a balance that
    forgets the credit notes fails on the arithmetic rather than on a missing
    import.
    """
    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-906",
        technician_code="T-86",
    )
    _credit(
        billing,
        invoice,
        number="CN-906",
        amount=700,
        reason="Rounding",
    )
    _pay(
        billing,
        invoice,
        amount=300,
        method="cash",
    )

    total = billing.get(invoice.id).total_cents
    credited = sum(note.amount_cents for note in billing.credits(invoice.id))
    paid = sum(payment.amount_cents for payment in billing.payments(invoice.id))
    expected = total - credited - paid
    assert credited == 700
    assert paid == 300
    assert billing.outstanding_cents(invoice.id) == expected

    from fieldmark.domain.billing_reads import balance_sql

    row = store.query_one(
        balance_sql("SELECT {balance} AS outstanding FROM invoices i WHERE i.id = ?"),
        (invoice.id,),
    )
    assert row is not None
    assert row.integer("outstanding") == expected


def test_a_quote_cannot_be_billed_twice(store, account, site) -> None:
    """The same accepted quote must not become two invoices."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.quotes import Quotes
    from fieldmark.errors import ConflictError

    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-900",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    quotes.send(quote.id)
    quotes.accept(quote.id, code="WO-920")
    billing = BillingService(store)
    first = billing.invoice_quote(quote.id, number="INV-910")
    with pytest.raises(ConflictError):
        billing.invoice_quote(quote.id, number="INV-911")
    billing.void(first.id, "wrong account")
    assert billing.invoice_quote(quote.id, number="INV-912").total_cents == 9_000


def test_a_contract_period_cannot_be_billed_twice(store, account, asset) -> None:
    """Two invoices for the same month of cover is money charged twice."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.errors import ConflictError

    contracts = ContractRepository(store)
    drafted = contracts.create(
        customer_id=account.id,
        code="PM-40",
        name="Cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=30_000,
        labour_rate_cents=7_000,
        starts_on="2026-01-01",
        ends_on="2026-12-31",
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    ContractLifecycle(store).activate(drafted.id)
    billing = BillingService(store)
    first = billing.invoice_contract_period(
        drafted.id, number="INV-920", first="2026-03-01", last="2026-03-31"
    )
    with pytest.raises(ConflictError):
        billing.invoice_contract_period(
            drafted.id, number="INV-921", first="2026-03-01", last="2026-03-31"
        )
    billing.void(first.id, "duplicate")
    assert (
        billing.invoice_contract_period(
            drafted.id, number="INV-922", first="2026-03-01", last="2026-03-31"
        ).total_cents
        == 30_000
    )


def test_the_tax_report_charges_tax_and_gives_it_back(store, account, site, contract) -> None:
    """Output tax and the tax a credit hands back come off the same records."""
    from fieldmark.domain.reporting import tax_by_quarter

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-907",
        technician_code="T-87",
        tax=1_900,
    )
    issued = billing.get(invoice.id)
    assert issued.tax_cents > 0
    _credit(
        billing,
        invoice,
        number="CN-907",
        amount=2_000,
        reason="Goodwill",
    )

    report = tax_by_quarter(store, year=2026)
    assert [row.quarter for row in report.quarters] == [
        "2026-Q1",
        "2026-Q2",
        "2026-Q3",
        "2026-Q4",
    ]
    first = report.quarters[0]
    credited_tax = billing.credits(invoice.id)[0].tax_cents
    assert first.invoices == 1
    assert first.charged_cents == issued.tax_cents
    assert first.credited_cents == 2_000
    assert first.credited_tax_cents == credited_tax
    assert first.due_cents == issued.tax_cents - credited_tax
    assert report.quarters[1].due_cents == 0


def test_a_void_invoice_owes_no_tax(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import tax_by_quarter

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-908",
        technician_code="T-88",
        tax=1_900,
    )
    billing.void(invoice.id, "raised against the wrong contract")

    first = tax_by_quarter(store, year=2026).quarters[0]
    assert first.charged_cents == 0
    assert first.credited_tax_cents == 0
    assert first.due_cents == 0


def test_tax_through_a_day_counts_only_what_had_happened(store, account, site, contract) -> None:
    """A part-year filing must not include a sale or a credit made after it."""
    from fieldmark.domain.reporting import tax_by_quarter

    billing, in_quarter = _issued(
        store,
        account,
        site,
        contract,
        code="WO-921",
        technician_code="T-921",
        tax=1_900,
        issued_on="2026-02-10",
    )
    advance_to(store, "2026-06-01")
    _issued(
        store,
        account,
        site,
        contract,
        code="WO-922",
        technician_code="T-922",
        tax=2_100,
        issued_on="2026-05-10",
    )
    _credit(billing, in_quarter, number="CN-921", amount=2_000, reason="Goodwill", day="2026-06-01")

    whole = tax_by_quarter(store, year=2026)
    assert [row.quarter for row in whole.quarters] == [
        "2026-Q1",
        "2026-Q2",
        "2026-Q3",
        "2026-Q4",
    ]

    filed = tax_by_quarter(store, year=2026, until=date(2026, 3, 31))
    assert [row.quarter for row in filed.quarters] == ["2026-Q1"]
    assert filed.quarters[0].invoices == 1
    assert filed.charged_cents == billing.get(in_quarter.id).tax_cents
    assert filed.credited_tax_cents == 0
    assert whole.charged_cents > filed.charged_cents


def test_customer_profit_uses_the_same_rule_as_contract_margin(
    store, account, site, contract
) -> None:
    """One customer's margin and their contract's margin are the same arithmetic."""
    from fieldmark.domain.reporting import margin, profit_by_customer

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-909",
        technician_code="T-89",
        part=True,
        tax=1_900,
    )
    _credit(
        billing,
        invoice,
        number="CN-909",
        amount=1_200,
        reason="Goodwill",
    )

    rows = profit_by_customer(store)
    assert len(rows) == 1
    row = rows[0]
    contract_margin = margin(store, contract.id)
    assert row.costs.billed_cents - row.costs.credited_cents == contract_margin.billed_cents
    assert row.costs.parts_cost_cents == contract_margin.parts_cost_cents
    assert row.costs.labour_cost_cents == contract_margin.labour_cost_cents
    assert row.margin_cents == contract_margin.margin_cents


def test_a_void_invoice_leaves_no_profit_behind(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import profit_by_customer

    billing, invoice = _issued(
        store,
        account,
        site,
        contract,
        code="WO-910",
        technician_code="T-90",
    )
    billing.void(invoice.id, "raised in error")

    rows = profit_by_customer(store)
    assert rows == [] or rows[0].costs.billed_cents == 0


def test_a_credit_hands_its_tax_back_in_the_quarter_it_was_issued(
    store, account, site, contract
) -> None:
    """The tax leaves the book when the credit note is written, not before."""
    from fieldmark.domain.reporting import tax_by_quarter
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-91", name="Salma Fathi")
    billing, invoice = _invoice(
        store, account, site, contract, technician, code="WO-911", tax=1_900
    )
    advance_to(store, "2026-04-02")
    billing.issue(invoice.id, issued_on="2026-03-10")
    billing.credit(
        invoice.id, number="CN-911", amount_cents=1_900, reason="Refund", issued_on="2026-04-02"
    )
    credited_tax = billing.credits(invoice.id)[0].tax_cents

    report = tax_by_quarter(store, year=2026)
    first, second = report.quarters[0], report.quarters[1]
    assert first.credited_tax_cents == 0
    assert first.due_cents == billing.get(invoice.id).tax_cents
    assert second.credited_tax_cents == credited_tax
    assert second.due_cents == -credited_tax
    assert report.due_cents == billing.get(invoice.id).tax_cents - credited_tax


def test_profitability_sums_a_customers_contracts_and_ignores_payments(
    store, account, site, contract
) -> None:
    """Cash received is not profit, and a second contract is part of the account."""
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.reporting import profit_by_customer
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-92", name="Wael Naguib")
    contracts = ContractRepository(store)
    second = contracts.create(
        customer_id=account.id,
        code="PM-41",
        name="Second cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=20_000,
        labour_rate_cents=7_000,
        starts_on="2026-01-01",
        ends_on="2026-12-31",
    )
    ContractCoverage(store).cover_asset(second.id, _an_asset(store, site))
    ContractLifecycle(store).activate(second.id)

    billing, first_invoice = _invoice(store, account, site, contract, technician, code="WO-912")
    billing.issue(first_invoice.id, issued_on=UTC_DAY)
    _pay(
        billing,
        first_invoice,
        amount=billing.get(first_invoice.id).total_cents,
        method="cash",
    )
    period_invoice = billing.invoice_contract_period(
        second.id, number="INV-913", first="2026-03-01", last="2026-03-31"
    )
    billing.issue(period_invoice.id, issued_on=UTC_DAY)

    row = profit_by_customer(store)[0]
    assert row.costs.billed_cents == (billing.get(first_invoice.id).total_cents + 20_000)
    assert row.margin_cents > 0


def test_three_short_stints_add_up_to_the_hour_they_make(store, account, site, contract) -> None:
    """Rounding each stint and adding them loses the cents the hour holds.

    Three stints of twenty minutes at 1.00 an hour are one hour, so the job is
    worth 1.00. Rounded one stint at a time it is 33 + 33 + 33, which is 0.99.
    """
    from datetime import datetime, timezone

    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    technician = TechnicianRepository(store).create(code="T-R1", name="Rounding Rivera")
    order = WorkOrderRepository(store).create(
        code="WO-R1",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="normal",
        summary="Three short stints",
    )
    WorkOrderLifecycle(store).start(order.id)
    labour = WorkOrderLabour(store)
    for hour in (9, 10, 11):
        labour.add(
            work_order_id=order.id,
            technician_id=technician.id,
            started_at=datetime(2026, 3, 2, hour, 0, tzinfo=timezone.utc),
            ended_at=datetime(2026, 3, 2, hour, 20, tzinfo=timezone.utc),
            rate_cents=100,
            billable=True,
        )
    assert labour.value_cents(order.id) == 100
