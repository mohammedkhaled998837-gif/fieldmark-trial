"""The SLA report: only promised jobs count, and lateness is measured."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from fieldmark.domain.reporting import Reporter, measure
from fieldmark.money import format_money
from tests.desk_day import advance_to
from tests.support import _booked_job, _invoice, _issued, _job

UTC = timezone.utc


def test_an_answered_job_inside_its_promise_counts_as_met(store, contract, asset) -> None:
    order, lifecycle = _job(
        store, contract, asset, None, "WO-1", reported=datetime(2026, 3, 2, 9, tzinfo=UTC)
    )
    answered = lifecycle.start(order.id)
    result = measure(answered)
    assert result.response_met is True
    assert result.response_minutes_late == 0


def test_a_job_that_missed_its_promise_reports_the_lateness(store, contract, asset) -> None:
    order, _ = _job(
        store, contract, asset, None, "WO-2", reported=datetime(2026, 3, 2, 9, tzinfo=UTC)
    )
    late = measure(order)
    assert late.response_met is None
    assert late.resolution_met is None
    assert late.response_due_at.endswith("Z") or "+00:00" in late.response_due_at


def test_a_report_counts_promised_jobs_only(store, contract, asset) -> None:
    from fieldmark.domain.workorders import WorkOrderRepository

    _job(store, contract, asset, None, "WO-3", reported=datetime(2026, 3, 2, 9, tzinfo=UTC))
    WorkOrderRepository(store).create(
        code="WO-4",
        customer_id=contract.customer_id,
        site_id=asset.site_id,
        kind="corrective",
        priority="low",
        summary="No contract, no promise",
        reported_at=datetime(2026, 3, 2, 10, tzinfo=UTC),
    )
    report = Reporter(store).sla(contract.id)
    assert report.jobs == 1
    assert report.answered == 0
    assert report.response_rate == 0.0


def test_the_rate_ignores_jobs_still_waiting(store, contract, asset) -> None:

    first, lifecycle = _job(
        store, contract, asset, None, "WO-5", reported=datetime(2026, 3, 2, 9, tzinfo=UTC)
    )
    _job(store, contract, asset, None, "WO-6", reported=datetime(2026, 3, 2, 9, tzinfo=UTC))
    lifecycle.start(first.id)
    report = Reporter(store).sla(contract.id)
    assert report.jobs == 2
    assert report.answered == 1
    assert report.response_met == 1
    assert report.response_missed == 0
    assert report.response_rate == 1.0


def test_utilisation_measures_booked_time_against_capacity(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import utilisation
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-01", name="Sam Rivera")
    _booked_job(store, account, site, contract, technician, code="WO-7")
    measured = utilisation(store, technician.id, days=10)
    assert measured.booked_minutes == 120
    assert measured.capacity_minutes == technician.daily_capacity_minutes * 10
    assert measured.jobs == 1
    assert measured.billable_share == 1.0


def test_margin_subtracts_parts_and_labour_cost(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import margin
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-02", name="Alex Chen")
    TechnicianRepository(store).set_cost_rate(technician.id, cost_rate_cents=3_000)
    parts = InventoryRepository(store)
    part = parts.add_part(
        sku="FILT-1",
        name="Filter",
        category="consumable",
        unit_cost_cents=2_000,
        sell_price_cents=3_500,
    )
    shelf = parts.add_location(code="WH", name="Warehouse", kind="warehouse")
    parts.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=5)
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-8")
    parts.record_move(
        part_id=part.id, location_id=shelf.id, kind="issue", quantity=1, work_order_id=order.id
    )
    lifecycle.complete(order.id, resolution_note="Replaced the filter")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-1")
    advance_to(store, "2026-03-03")
    billing.issue(invoice.id, issued_on="2026-03-03")

    measured = margin(store, contract.id)
    assert measured.billed_cents == invoice.subtotal_cents
    assert measured.parts_cost_cents == 2_000
    assert measured.labour_cost_cents == 6_000
    assert measured.margin_cents == measured.billed_cents - 8_000
    assert measured.labour_minutes == 120


def test_the_monthly_pack_carries_all_three_sections(store, account, contract) -> None:
    from fieldmark.domain.reporting import monthly_pack

    pack = monthly_pack(store, account.id, month="2026-03")
    assert pack.startswith("# ACME Acme Ltd - 2026-03")
    assert "## Promises" in pack
    assert "## Money" in pack
    assert "## Overdue" in pack
    assert "## Time" in pack
    assert "PM-1" in pack


def test_an_unpaid_invoice_past_its_date_shows_as_overdue(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import overdue_invoices
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-09", name="Nadia Haddad")
    from tests.support import work_day

    with work_day(store, "2026-03-01"):
        order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-11")
        lifecycle.complete(order.id, resolution_note="Fixed the control board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-7")
    billing.issue(invoice.id, issued_on="2026-03-01")
    found = overdue_invoices(store, account.id, as_of=datetime(2026, 4, 1, tzinfo=UTC).date())
    assert [item.number for item in found] == ["INV-7"]
    assert found[0].days_late >= 1
    assert found[0].outstanding_cents == invoice.total_cents


def test_an_invoice_not_yet_due_is_not_overdue(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import overdue_invoices
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-10", name="Omar Faruk")
    from tests.support import work_day

    with work_day(store, "2026-03-01"):
        order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-12")
        lifecycle.complete(order.id, resolution_note="Fixed the control board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-8")
    billing.issue(invoice.id, issued_on="2026-03-01")
    assert overdue_invoices(store, account.id, as_of=datetime(2026, 3, 2, tzinfo=UTC).date()) == []


def test_promises_can_be_read_priority_by_priority(store, account, site, contract) -> None:
    from fieldmark.domain.reporting import Reporter
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-11", name="Hana Yusuf")
    _booked_job(store, account, site, contract, technician, code="WO-20")
    reports = Reporter(store).sla_by_priority(contract.id)
    assert list(reports) == ["high"]
    assert reports["high"].jobs == 1
    assert reports["high"].response_met == 1


def test_parts_consumed_lists_what_the_jobs_took(store, account, site, contract) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import parts_consumed
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-12", name="Rami Said")
    parts = InventoryRepository(store)
    part = parts.add_part(
        sku="FILT-20",
        name="Filter",
        category="consumable",
        unit_cost_cents=2_000,
        sell_price_cents=3_500,
    )
    shelf = parts.add_location(code="WH-9", name="Warehouse", kind="warehouse")
    parts.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=6)
    order, _lifecycle = _booked_job(store, account, site, contract, technician, code="WO-30")
    parts.record_move(
        part_id=part.id, location_id=shelf.id, kind="issue", quantity=3, work_order_id=order.id
    )
    consumed = parts_consumed(store, contract.id)
    assert [(item.sku, item.quantity, item.cost_cents) for item in consumed] == [
        ("FILT-20", 3, 6_000)
    ]


def test_job_cost_compares_billed_work_with_the_parts_it_used(
    store, account, site, contract
) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting import job_cost
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-13", name="Lina Fahmy")
    parts = InventoryRepository(store)
    part = parts.add_part(
        sku="FILT-40",
        name="Filter",
        category="consumable",
        unit_cost_cents=1_500,
        sell_price_cents=2_500,
    )
    shelf = parts.add_location(code="WH-10", name="Warehouse", kind="warehouse")
    parts.record_move(part_id=part.id, location_id=shelf.id, kind="receipt", quantity=4)
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-40")
    parts.record_move(
        part_id=part.id, location_id=shelf.id, kind="issue", quantity=2, work_order_id=order.id
    )
    lifecycle.complete(order.id, resolution_note="Swapped both filters")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-40")
    advance_to(store, "2026-03-03")
    billing.issue(invoice.id, issued_on="2026-03-03")
    costed = job_cost(store, order.id)
    assert costed.parts_cost_cents == 3_000
    assert costed.labour_value_cents == 17_000
    assert costed.billed_cents == invoice.subtotal_cents
    assert costed.margin_cents == costed.billed_cents - 3_000


def test_aged_debt_puts_late_money_in_the_right_bucket(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import aged_debt
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-14", name="Ola Nagy")
    from tests.support import work_day

    with work_day(store, "2026-01-01"):
        order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-50")
        lifecycle.complete(order.id, resolution_note="Fixed the control board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-50")
    billing.issue(invoice.id, issued_on="2026-01-01")
    totals = aged_debt(store, customer_id=account.id)
    assert sum(totals.values()) == invoice.total_cents
    assert totals["not due"] == 0
    assert totals["1-30 days late"] == invoice.total_cents
    assert totals["31-60 days late"] == 0


def test_quote_conversion_counts_only_decided_value(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.reporting import quote_conversion, quote_summary

    quotes = Quotes(store)
    accepted = quotes.raise_quote(
        number="Q-100",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Strip down", 2, 8_500)],
    )
    declined = quotes.raise_quote(
        number="Q-101",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Strip down", 1, 8_500)],
    )
    quotes.raise_quote(
        number="Q-102",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Strip down", 3, 8_500)],
    )
    quotes.accept(accepted.id, code="WO-Q100")
    quotes.decline(declined.id, reason="too dear")
    summary = quote_summary(store)
    assert summary["accepted"] == (1, 17_000)
    assert summary["declined"] == (1, 8_500)
    assert summary["draft"] == (1, 25_500)
    assert quote_conversion(summary) == pytest.approx(17_000 / 25_500)


def test_a_statement_runs_a_balance_from_billed_to_paid(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import statement
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-15", name="Dina Adel")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-60")
    lifecycle.complete(order.id, resolution_note="Fixed the board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-60")
    billing.issue(invoice.id, issued_on="2026-03-02")
    advance_to(store, "2026-03-05")
    billing.record_payment(
        invoice.id,
        amount_cents=5_000,
        received_on="2026-03-05",
        method="bank_transfer",
        reference="TRX-1",
    )
    page = statement(store, account.id)
    assert "statement of account" in page
    assert "invoice INV-60" in page
    assert "payment for INV-60" in page
    assert f"Balance due: {format_money(invoice.total_cents - 5_000)}" in page


def test_a_statement_shows_a_credit_note(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import statement
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-16", name="Hoda Sami")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-70")
    lifecycle.complete(order.id, resolution_note="Fixed the board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-70")
    billing.issue(invoice.id, issued_on="2026-03-02")
    billing.credit(invoice.id, number="CN-70", amount_cents=1_000, reason="late arrival")
    page = statement(store, account.id)
    assert "credit CN-70 on INV-70" in page
    assert f"Balance due: {format_money(invoice.total_cents - 1_000)}" in page


def test_a_credit_reduces_what_the_contract_billed(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import job_cost, margin
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-17", name="Sara Kamal")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-80")
    lifecycle.complete(order.id, resolution_note="Fixed the board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-80")
    billing.issue(invoice.id, issued_on="2026-03-02")
    before = margin(store, contract.id).billed_cents
    billing.credit(invoice.id, number="CN-80", amount_cents=2_000, reason="late arrival")
    assert margin(store, contract.id).billed_cents == before - 2_000
    assert job_cost(store, order.id).billed_cents == invoice.subtotal_cents - 2_000


def test_revenue_lines_up_the_months(store, account, site, contract) -> None:
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import revenue_by_month
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-18", name="Amr Zaki")
    order, lifecycle = _booked_job(store, account, site, contract, technician, code="WO-90")
    lifecycle.complete(order.id, resolution_note="Fixed the board")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-90")
    billing.issue(invoice.id, issued_on="2026-03-02")
    advance_to(store, "2026-03-10")
    billing.record_payment(invoice.id, amount_cents=1_000, received_on="2026-03-10", method="cash")
    rows = revenue_by_month(store, months=3)
    assert [row.month for row in rows] == ["2026-03"]
    assert rows[0].billed_cents == invoice.total_cents
    assert rows[0].collected_cents == 1_000
    assert rows[0].net_cents == invoice.total_cents


def test_the_monthly_pack_carries_the_money_that_went_back(store, account, contract) -> None:
    """The customer's page has to show the refund, or it explains the wrong balance."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.reporting import monthly_pack

    billing = BillingService(store)
    invoice = billing.invoice_contract_period(
        contract.id, number="INV-MP1", first="2026-03-01", last="2026-03-31"
    )
    billing.issue(invoice.id, issued_on="2026-03-02")
    advance_to(store, "2026-03-04")
    billing.record_payment(invoice.id, amount_cents=10_000, received_on="2026-03-03", method="cash")
    billing.record_refund(
        invoice.id, amount_cents=2_500, paid_on="2026-03-04", method="cash", reason="overpaid"
    )

    pack = monthly_pack(store, account.id, month="2026-03")
    assert "Money back" in pack
    assert "USD 25.00" in pack
    assert "overpaid" in pack


def test_the_accounts_gather_under_the_month_they_last_bought() -> None:
    """Accounts whose last invoice falls in one month left together, not one at a time."""
    from fieldmark.domain.reporting.retention import (
        AccountSilence,
        RetentionReport,
        retention_by_month,
    )

    report = RetentionReport(
        as_of="2026-12-31",
        window_days=365,
        rows=[
            AccountSilence(
                code="ACME",
                name="Acme",
                last_invoice_on="2026-03-02",
                days_since=300,
                billed_cents=10000,
                state="dormant",
            ),
            AccountSilence(
                code="BETA",
                name="Beta",
                last_invoice_on="2026-03-19",
                days_since=280,
                billed_cents=4000,
                state="dormant",
            ),
            AccountSilence(
                code="GAMMA",
                name="Gamma",
                last_invoice_on="2026-08-01",
                days_since=150,
                billed_cents=7000,
                state="quiet",
            ),
            AccountSilence(
                code="NEVER",
                name="Never bought",
                last_invoice_on=None,
                days_since=None,
                billed_cents=0,
                state="active",
            ),
        ],
    )

    months = retention_by_month(report)

    assert [row.month for row in months] == ["2026-03", "2026-08"]
    assert months[0].accounts == 2
    assert months[0].billed_cents == 14000
    assert months[1].accounts == 1
    assert sum(row.accounts for row in months) == 3


def test_a_ranking_row_carries_its_money_as_numbers(store, account, site, contract) -> None:
    """The page is read by a person and by a script: JSON gets figures, not cells."""
    from dataclasses import asdict

    from fieldmark.cli.report.books.rankings import _ranking_line
    from fieldmark.domain.reporting import profit_by_customer

    _issued(store, account, site, contract, code="WO-RK", technician_code="T-RK")

    rows = profit_by_customer(store)
    assert rows, "the issued invoice should leave a profit row"

    line = _ranking_line(
        f"{rows[0].code}", rows[0].costs, rows[0].margin_cents, rows[0].margin_share
    )
    carried = asdict(line)

    assert set(carried) == {
        "subject",
        "billed_cents",
        "credited_cents",
        "parts_cost_cents",
        "labour_cost_cents",
        "margin_cents",
        "margin_bp",
    }
    assert isinstance(carried["billed_cents"], int)
    assert carried["billed_cents"] > 0
    assert carried["margin_bp"] == round(rows[0].margin_share * 10_000)


def test_the_profitability_page_answers_a_script(store, account, site, contract, run) -> None:
    """A page whose rows were tuples crashed the JSON reader; the figures now come out."""
    import json

    _issued(store, account, site, contract, code="WO-RJ", technician_code="T-RJ")

    status, out, err = run("--json", "report", "profitability")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["ok"] is True
    assert payload["data"], "the issued invoice should leave one account on the page"
    row = payload["data"][0]
    assert row["billed_cents"] > 0
    assert (
        row["margin_cents"]
        == row["billed_cents"] - row["parts_cost_cents"] - row["labour_cost_cents"]
    )


def test_a_job_reported_after_its_contract_ended_bills_no_markup(
    store, account, site, contract
) -> None:
    """An agreement that had ended is not one the customer is holding.

    The term ran out at the end of February and the contract still says active,
    which is how a book usually looks. The job was reported in March, so the
    shelf price stands on its own and the contract's tenth is not added.
    """
    from fieldmark.domain.contracts import ContractRepository
    from fieldmark.domain.technicians import TechnicianRepository

    lapsed = ContractRepository(store).create(
        customer_id=account.id,
        code="PM-OLD",
        name="Old cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=45_000,
        labour_rate_cents=8_500,
        tax_rate_bp=1_900,
        parts_markup_bp=1_000,
        starts_on="2025-03-01",
        ends_on="2026-03-01",
    )
    store.execute("UPDATE service_contracts SET status = 'active' WHERE id = ?", (lapsed.id,))
    technician = TechnicianRepository(store).create(code="T-71", name="Sami Fawzi")
    billing, invoice = _invoice(store, account, site, lapsed, technician, code="WO-71", part=True)
    parts_lines = [line for line in billing.lines(invoice.id) if line.kind == "parts"]
    assert parts_lines
    assert parts_lines[0].amount_cents == 4_000


def test_the_default_window_ends_on_the_operator_day(store) -> None:
    """The clock reads UTC; a report run after midnight in Cairo is the new day."""
    from datetime import datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.reporting.window import window

    store.clock = FrozenClock(instant=datetime(2026, 3, 2, 22, 30, tzinfo=timezone.utc))
    assert window(store, days=1).end.isoformat() == "2026-03-02"
    store.zone = "Africa/Cairo"
    assert window(store, days=1).end.isoformat() == "2026-03-03"


def test_a_report_with_no_day_named_is_the_operator_day(store) -> None:
    """The default day is read where the operator is, not where UTC is."""
    from datetime import datetime, timezone

    from fieldmark.cli.report.helpers import day
    from fieldmark.clock import FrozenClock

    store.clock = FrozenClock(instant=datetime(2026, 3, 2, 22, 30, tzinfo=timezone.utc))
    assert day(store, None).isoformat() == "2026-03-02"
    store.zone = "Africa/Cairo"
    assert day(store, None).isoformat() == "2026-03-03"
    assert day(store, "2026-01-04").isoformat() == "2026-01-04"


def test_a_window_opens_and_closes_at_the_operators_midnight(store) -> None:
    """The edges a time-boxed report counts between are local midnights."""
    from datetime import date

    from fieldmark.domain.reporting.window import instants

    store.zone = "Africa/Cairo"
    opens, closes = instants(store, date(2026, 3, 2), date(2026, 3, 2))
    assert opens == "2026-03-01T22:00:00Z"
    assert closes == "2026-03-02T22:00:00Z"


def test_a_narrowed_window_compares_instants_when_it_is_given_moments(store) -> None:
    """A column holding an instant is narrowed by the two local midnights."""
    from datetime import date

    from fieldmark.domain.reporting.window import Window, instants, narrow

    store.zone = "Africa/Cairo"
    span = Window(start=date(2026, 3, 2), end=date(2026, 3, 2))
    statement, parameters = narrow(
        "SELECT 1 FROM work_order_labour l WHERE 1 = 1",
        (),
        span,
        column="l.started_at",
        moments=instants(store, span.start, span.end),
    )
    assert "l.started_at >= ? AND l.started_at < ?" in statement
    assert parameters == ("2026-03-01T22:00:00Z", "2026-03-02T22:00:00Z")


def test_a_write_off_is_dated_where_the_shelf_is(store, account) -> None:
    """Stock taken off a shelf after midnight in Cairo went missing that day."""
    from datetime import datetime, timezone

    from fieldmark.clock import format_instant
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting.shrinkage import shrinkage

    store.zone = "Africa/Cairo"
    catalogue = InventoryRepository(store)
    part = catalogue.add_part(
        sku="FLT-9",
        name="Filter",
        category="Consumable",
        unit_cost_cents=1_000,
        sell_price_cents=1_500,
    )
    shelf = catalogue.add_location(code="A1", name="Shelf A1", kind="warehouse")
    store.execute(
        "INSERT INTO stock_moves (id, part_id, location_id, kind, quantity,"
        " unit_cost_cents, note, recorded_at, created_at)"
        " VALUES ('mv-zone', ?, ?, 'adjustment', -1, 1000, 'lost', ?, ?)",
        (
            part.id,
            shelf.id,
            format_instant(datetime(2026, 3, 1, 22, 30, tzinfo=timezone.utc)),
            format_instant(datetime(2026, 3, 1, 22, 30, tzinfo=timezone.utc)),
        ),
    )
    report = shrinkage(store)
    assert [row.recorded_on for row in report.rows] == ["2026-03-02"]


def test_an_open_quote_is_dated_where_the_customer_is(store, account, site) -> None:
    """A quote raised after midnight in Cairo is one day old, not two."""
    from datetime import datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.quotes import Quotes
    from fieldmark.domain.reporting.quote_age import open_quotes

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 22, 30, tzinfo=timezone.utc))
    Quotes(store).raise_quote(
        number="Q-901",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Swap the chiller", 1, 9_000)],
    )
    row = open_quotes(store).rows[0]
    assert row.raised_on == "2026-03-02"
    assert row.age_days == 0


def test_given_away_months_are_where_the_hours_were_worked(store, account, site) -> None:
    """An hour worked just after midnight on the first is that month's."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.reporting.given_away import given_away_by_month
    from fieldmark.domain.reporting.window import Window
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc))
    technician = TechnicianRepository(store).create(code="T-90", name="Sherif Adel")
    order = WorkOrderRepository(store).create(
        code="WO-90",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 2, 28, 20, 0, tzinfo=timezone.utc),
    )
    WorkOrderLabour(store).add(
        order.id,
        technician_id=technician.id,
        started_at=datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc),
        ended_at=datetime(2026, 2, 28, 23, 30, tzinfo=timezone.utc),
        rate_cents=9_000,
        billable=False,
    )
    window = Window(start=date(2026, 2, 1), end=date(2026, 3, 31))
    months = given_away_by_month(store, window=window)
    assert [row.month for row in months] == ["2026-03"]


def test_stock_turns_gather_under_the_month_the_shelf_is_in(store) -> None:
    """An issue booked after midnight on the first is that month's consumption."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import format_instant
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting.stock_turns import turns_by_month
    from fieldmark.domain.reporting.window import Window

    store.zone = "Africa/Cairo"
    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="BLT-9",
        name="Belt",
        category="Consumable",
        unit_cost_cents=2_000,
        sell_price_cents=3_000,
    )
    shelf = inventory.add_location(code="WH-9", name="Warehouse", kind="warehouse")
    moment = format_instant(datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc))
    store.execute(
        "INSERT INTO stock_moves (id, part_id, location_id, kind, quantity,"
        " unit_cost_cents, note, recorded_at, created_at)"
        " VALUES ('mv-turns', ?, ?, 'issue', -2, 2000, '', ?, ?)",
        (part.id, shelf.id, moment, moment),
    )
    window = Window(start=date(2026, 2, 1), end=date(2026, 3, 31))
    months = turns_by_month(store, window=window)
    assert [(row.month, row.moves, row.quantity) for row in months] == [("2026-03", 1, 2)]


def test_callbacks_gather_under_the_month_the_call_came_in(store, account, site) -> None:
    """A call logged after midnight on the first is that month's work."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.reporting.callbacks import callbacks_by_month
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc))
    WorkOrderRepository(store).create(
        code="WO-M",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc),
    )
    months = callbacks_by_month(store, days=90, until=date(2026, 3, 2))
    assert [(row.month, row.jobs) for row in months] == [("2026-03", 1)]


def test_receipts_gather_under_the_month_the_shelf_is_in(store) -> None:
    """A receipt booked after midnight on the first is that month's buying."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import format_instant
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.reporting.prices import prices_by_month
    from fieldmark.domain.reporting.window import Window

    store.zone = "Africa/Cairo"
    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="FLT-7",
        name="Filter",
        category="Consumable",
        unit_cost_cents=1_000,
        sell_price_cents=1_500,
    )
    shelf = inventory.add_location(code="WH-7", name="Warehouse", kind="warehouse")
    moment = format_instant(datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc))
    store.execute(
        "INSERT INTO stock_moves (id, part_id, location_id, kind, quantity,"
        " unit_cost_cents, note, recorded_at, created_at)"
        " VALUES ('mv-prices', ?, ?, 'receipt', 4, 1000, '', ?, ?)",
        (part.id, shelf.id, moment, moment),
    )
    window = Window(start=date(2026, 2, 1), end=date(2026, 3, 31))
    months = prices_by_month(store, window=window)
    assert [(row.month, row.receipts, row.units) for row in months] == [("2026-03", 1, 4)]


def test_cover_gathers_under_the_month_the_machine_is_in(store, account, site) -> None:
    """A visit closed after midnight on the first is that month's cover."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.reporting.contract_cover import coverage_by_month
    from fieldmark.domain.reporting.window import Window
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc))
    order = WorkOrderRepository(store).create(
        code="WO-CV",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 2, 28, 20, 0, tzinfo=timezone.utc),
    )
    from fieldmark.clock import format_instant

    store.execute(
        "UPDATE work_orders SET completed_at = ? WHERE id = ?",
        (format_instant(datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc)), order.id),
    )
    window = Window(start=date(2026, 2, 1), end=date(2026, 3, 31))
    months = coverage_by_month(store, window=window)
    assert [(row.month, row.visits) for row in months] == [("2026-03", 1)]


def test_crew_hours_gather_under_the_month_they_were_worked(store, account, site) -> None:
    """An hour booked just after midnight on the first is that month's hours."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.reporting.crew import crew_by_month
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 1, 23, 0, tzinfo=timezone.utc))
    technician = TechnicianRepository(store).create(code="T-91", name="Hoda Amin")
    order = WorkOrderRepository(store).create(
        code="WO-91",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 2, 28, 20, 0, tzinfo=timezone.utc),
    )
    WorkOrderLabour(store).add(
        order.id,
        technician_id=technician.id,
        started_at=datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc),
        ended_at=datetime(2026, 2, 28, 23, 30, tzinfo=timezone.utc),
        rate_cents=8_000,
    )
    months = crew_by_month(store, days=90, until=date(2026, 3, 2))
    assert [(row.month, row.minutes, row.visits) for row in months] == [("2026-03", 60, 1)]


def test_fixes_gather_under_the_month_the_job_was_closed(store, account, site) -> None:
    """A job closed after midnight on the first is that month's work."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import format_instant
    from fieldmark.domain.reporting.fixes import fixes_by_month
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    order = WorkOrderRepository(store).create(
        code="WO-FX",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 2, 28, 20, 0, tzinfo=timezone.utc),
    )
    store.execute(
        "INSERT INTO audit_log (recorded_at, actor, action, entity, entity_id, detail)"
        " VALUES (?, 'trial', 'work_order.completed', 'work_order', ?, '{}')",
        (
            format_instant(datetime(2026, 2, 28, 22, 30, tzinfo=timezone.utc)),
            order.id,
        ),
    )
    months = fixes_by_month(store, days=90, until=date(2026, 3, 2))
    assert [(row.month, row.closed) for row in months] == [("2026-03", 1)]


def test_a_closed_job_is_dated_where_the_work_happens(store) -> None:
    """The day a job closed is the day there, not the day part of the UTC text."""
    from fieldmark.domain.reporting.window import day_of

    store.zone = "Africa/Cairo"
    assert day_of(store, "2026-02-28T22:30:00Z") == "2026-03-01"
    assert day_of(store, "2026-03-02T09:00:00Z") == "2026-03-02"
    assert day_of(store, None) is None
    assert day_of(store, "") is None


def test_crew_month_value_is_worked_out_over_the_month_not_the_row(store, account, site) -> None:
    """Minutes at a rate are divided by the hour once, not once per visit."""
    from datetime import date, datetime, timezone

    from fieldmark.clock import FrozenClock
    from fieldmark.domain.reporting.crew import crew_by_month
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    store.clock = FrozenClock(datetime(2026, 3, 2, 9, 0, tzinfo=timezone.utc))
    technician = TechnicianRepository(store).create(code="T-92", name="Hoda Amin")
    labour = WorkOrderLabour(store)
    for start_hour, code in ((9, "WO-92"), (12, "WO-93"), (15, "WO-94")):
        order = WorkOrderRepository(store).create(
            code=code,
            customer_id=account.id,
            site_id=site.id,
            kind="corrective",
            priority="high",
            summary="Chiller tripped",
            reported_at=datetime(2026, 3, 2, 8, tzinfo=timezone.utc),
        )
        labour.add(
            order.id,
            technician_id=technician.id,
            started_at=datetime(2026, 3, 2, start_hour, 0, tzinfo=timezone.utc),
            ended_at=datetime(2026, 3, 2, start_hour, 50, tzinfo=timezone.utc),
            rate_cents=6_000,
        )
    months = crew_by_month(store, days=30, until=date(2026, 3, 2))
    # Three visits of fifty minutes at 6000 an hour: 150 minutes, so 15000 cents.
    assert months[0].value_cents == 15_000
