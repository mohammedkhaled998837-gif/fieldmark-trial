"""The rules that catch records which cannot be right."""

from __future__ import annotations

import pytest

from tests.desk_day import advance_to


def _job(store, account, site, contract, *, code: str):
    """A work order on the contract, ready for whatever the test does to it."""
    from fieldmark.domain.workorders import WorkOrderRepository

    return WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )


def _closed_job(store, account, site, contract, *, code: str):
    """A job that was started and closed without any labour on it."""
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    job = _job(store, account, site, contract, code=code)
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(job.id)
    lifecycle.complete(job.id, resolution_note="Done")
    return job


def test_a_clean_book_has_no_findings(store) -> None:
    from fieldmark.domain.checks import run_checks

    assert run_checks(store).findings == []


def test_a_closed_job_without_labour_is_found(store, account, site, contract) -> None:
    from fieldmark.domain.checks import run_checks

    _closed_job(store, account, site, contract, code="WO-800")
    report = run_checks(store)
    findings = [item for item in report.findings if item.rule == "closed job with no labour"]
    assert [finding.reference for finding in findings] == ["WO-800"]
    assert report.rules["closed job with no labour"] == 1


def test_an_active_contract_covering_nothing_is_found(store, account, contract) -> None:
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.contract_coverage import ContractCoverage

    coverage = ContractCoverage(store)
    covered = coverage.covered_assets(contract.id)
    assert covered
    coverage.uncover_asset(contract.id, covered[0].id)
    findings = run_checks(store).findings
    assert any(finding.rule == "active contract covering nothing" for finding in findings)


def test_an_active_technician_with_no_skill_is_found(store) -> None:
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.technicians import TechnicianRepository

    TechnicianRepository(store).create(code="T-70", name="Amira Fouad")
    findings = run_checks(store).findings
    assert [finding.reference for finding in findings] == ["T-70"]
    assert findings[0].rule == "active technician with no skill"


def test_the_limit_stops_the_list(store) -> None:
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.technicians import TechnicianRepository

    technicians = TechnicianRepository(store)
    technicians.create(code="T-71", name="A")
    technicians.create(code="T-72", name="B")
    report = run_checks(store, limit=1)
    assert len(report.findings) == 1


def test_a_limit_of_zero_is_refused(store) -> None:
    from fieldmark.domain.checks import run_checks

    with pytest.raises(ValueError, match="at least one"):
        run_checks(store, limit=0)


def _invoice_with_a_payment(store, account, site, contract):
    """One issued invoice, ready to be corrupted the way an old book can be."""
    from datetime import datetime, timezone

    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    technician = TechnicianRepository(store).create(code="T-70", name="Hala Zaki")
    order = _job(store, account, site, contract, code="WO-700")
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
    lifecycle.complete(order.id, resolution_note="Fixed")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-700")
    billing.issue(invoice.id, issued_on="2026-03-02")
    return billing, invoice


def test_an_invoice_settled_above_its_total_is_found(store, account, site, contract) -> None:
    """A book written before the guard existed can still hold an overpayment."""
    from fieldmark.domain.checks import run_checks

    billing, invoice = _invoice_with_a_payment(store, account, site, contract)
    total = billing.get(invoice.id).total_cents
    store.execute(
        "INSERT INTO payments (id, invoice_id, amount_cents, received_on, method, reference,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "pay_01KJPRZB00K01KNJA6YD1YMGMB",
            invoice.id,
            total + 500,
            "2026-03-03",
            "cash",
            None,
            "2026-03-03T00:00:00Z",
        ),
    )

    rules = run_checks(store).rules
    assert rules.get("invoice settled above its total") == 1


def test_credit_notes_above_the_total_are_found(store, account, site, contract) -> None:
    from fieldmark.domain.checks import run_checks

    billing, invoice = _invoice_with_a_payment(store, account, site, contract)
    total = billing.get(invoice.id).total_cents
    store.execute(
        "INSERT INTO credit_notes (id, number, invoice_id, customer_id, amount_cents,"
        " tax_cents, reason, issued_on, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "crn_01KJPRZB00K01KNJA6YD1YMGMB",
            "CN-700",
            invoice.id,
            account.id,
            total + 1,
            0,
            "too much",
            "2026-03-03",
            "2026-03-03T00:00:00Z",
        ),
    )

    assert run_checks(store).rules.get("credit notes above what was billed") == 1


def test_a_period_billed_twice_is_found(store, account, asset) -> None:
    """The guard stops a new duplicate; the check has to see an old one."""
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    contracts = ContractRepository(store)
    drafted = contracts.create(
        customer_id=account.id,
        code="PM-70",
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
    billing.invoice_contract_period(
        drafted.id, number="INV-710", first="2026-03-01", last="2026-03-31"
    )
    second = billing.invoice_contract_period(
        drafted.id, number="INV-711", first="2026-04-01", last="2026-04-30"
    )
    store.execute(
        "INSERT INTO invoice_periods"
        " (id, invoice_id, contract_id, period_start, period_end, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            "inp_01KJPRZB00K01KNJA6YD1YMGMB",
            second.id,
            drafted.id,
            "2026-03-01",
            "2026-04-01",
            "2026-04-01T00:00:00Z",
        ),
    )

    assert run_checks(store).rules.get("contract period billed twice")


def test_one_rule_can_be_asked_for_on_its_own(store) -> None:
    """After a fix a person wants the rule they fixed, not the whole book."""
    from fieldmark.domain.checks import rule_names, run_checks

    name = rule_names()[0]
    report = run_checks(store, rule=name)
    assert set(report.rules) <= {name}


def test_a_rule_nobody_has_is_refused_with_the_list(store) -> None:
    """A typo in a rule name is a question, and the answer is the names."""
    from fieldmark.domain.checks import run_checks

    with pytest.raises(ValueError, match="no rule called nope"):
        run_checks(store, rule="nope")


def test_a_payment_dated_before_its_invoice_is_found(store, account, site, contract) -> None:
    """Money cannot arrive before the bill it settles went out."""
    from fieldmark.domain.checks import run_checks

    _, invoice = _invoice_with_a_payment(store, account, site, contract)
    store.execute(
        "INSERT INTO payments (id, invoice_id, amount_cents, received_on, method, reference,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "pay_01KJPRZB00K01KNJA6YD1YMGM9",
            invoice.id,
            1_000,
            "2026-02-20",
            "cash",
            None,
            "2026-03-03T00:00:00Z",
        ),
    )

    assert run_checks(store).rules.get("payment dated before its invoice") == 1


def test_a_credit_note_dated_before_its_invoice_is_found(store, account, site, contract) -> None:
    """A note written against a bill that did not exist yet is a wrong date."""
    from fieldmark.domain.checks import run_checks

    _, invoice = _invoice_with_a_payment(store, account, site, contract)
    store.execute(
        "INSERT INTO credit_notes (id, number, invoice_id, customer_id, amount_cents,"
        " tax_cents, reason, issued_on, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "crn_01KJPRZB00K01KNJA6YD1YMGM8",
            "CN-701",
            invoice.id,
            account.id,
            500,
            0,
            "wrong day",
            "2026-02-20",
            "2026-03-03T00:00:00Z",
        ),
    )

    assert run_checks(store).rules.get("credit note dated before its invoice") == 1


def test_a_refund_on_a_void_invoice_is_found(store, account, site, contract) -> None:
    """A void invoice took no money, so it has none to hand back."""
    from fieldmark.domain.checks import run_checks

    _, invoice = _invoice_with_a_payment(store, account, site, contract)
    store.execute(
        "INSERT INTO refunds (id, invoice_id, amount_cents, paid_on, method, reference, reason,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "rfd_01KJPRZB00K01KNJA6YD1YMGM7",
            invoice.id,
            500,
            "2026-03-04",
            "cash",
            None,
            "wrong",
            "2026-03-04T00:00:00Z",
        ),
    )
    store.execute("UPDATE invoices SET status = 'void' WHERE id = ?", (invoice.id,))

    assert run_checks(store).rules.get("refund on a void invoice") == 1


def test_a_closed_job_with_nothing_billed_is_found(store, account, site, contract) -> None:
    """The work was done and the customer had it; the bill is what is missing."""
    from fieldmark.domain.checks import run_checks

    _, invoice = _invoice_with_a_payment(store, account, site, contract)
    store.execute("DELETE FROM invoice_lines WHERE invoice_id = ?", (invoice.id,))

    assert run_checks(store).rules.get("closed job with nothing billed") == 1


def test_an_invoice_old_and_unpaid_is_found(store, account, site, contract) -> None:
    """Nothing collected after a month means the bill fell out of the run.

    The rule reads the clock, because age is the whole point of it: an invoice
    issued this morning is not late, and the same invoice in six weeks is.
    """
    from fieldmark.domain.checks import run_checks

    billing, invoice = _invoice_with_a_payment(store, account, site, contract)

    advance_to(store, "2026-04-03")
    rules = run_checks(store).rules
    assert rules.get("invoice over thirty days old with nothing collected") == 1

    billing.record_payment(
        invoice.id,
        amount_cents=billing.get(invoice.id).total_cents,
        received_on="2026-03-20",
        method="bank_transfer",
    )

    rules = run_checks(store).rules
    assert rules.get("invoice over thirty days old with nothing collected") is None


def test_an_invoice_issued_today_is_not_yet_late(store, account, site, contract) -> None:
    """The day a bill goes out it is owed, not overdue, so the rule stays quiet."""
    from datetime import datetime, timezone

    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.technicians import TechnicianRepository
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle

    technician = TechnicianRepository(store).create(code="T-71", name="Omar Fathy")
    order = _job(store, account, site, contract, code="WO-701")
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
    lifecycle.complete(order.id, resolution_note="Fixed")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number="INV-701")
    billing.issue(invoice.id, issued_on=store.today().isoformat())

    rules = run_checks(store).rules
    assert rules.get("invoice over thirty days old with nothing collected") is None


def test_a_technician_booked_twice_at_once_is_found(store, account, site, contract) -> None:
    """One pair of hands cannot be on two jobs in the same hour."""
    from datetime import datetime, timezone

    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(code="T-80", name="Sherif Kamel")
    first = _job(store, account, site, contract, code="WO-800")
    second = _job(store, account, site, contract, code="WO-801")
    for order, start, end in (
        (
            first,
            datetime(2026, 3, 2, 9, tzinfo=timezone.utc),
            datetime(2026, 3, 2, 11, tzinfo=timezone.utc),
        ),
        (
            second,
            datetime(2026, 3, 2, 10, tzinfo=timezone.utc),
            datetime(2026, 3, 2, 12, tzinfo=timezone.utc),
        ),
    ):
        store.execute(
            "INSERT INTO work_order_labour (id, work_order_id, technician_id, started_at,"
            " ended_at, minutes, rate_cents, billable, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (
                f"lab_01KJPRZB00K01KNJA6YD1YMG{order.code[-3:]}",
                order.id,
                technician.id,
                start.isoformat().replace("+00:00", "Z"),
                end.isoformat().replace("+00:00", "Z"),
                120,
                8_500,
                "2026-03-02T00:00:00Z",
            ),
        )
    assert run_checks(store).rules.get("technician booked twice at once") == 1


def test_an_invoice_due_before_it_was_issued_is_found(store, account, site, contract) -> None:
    """A due date before the bill existed means the terms were worked out wrong."""
    from fieldmark.domain.checks import run_checks

    _, invoice = _invoice_with_a_payment(store, account, site, contract)
    store.execute("UPDATE invoices SET due_on = '2026-02-20' WHERE id = ?", (invoice.id,))

    assert run_checks(store).rules.get("invoice due before it was issued") == 1


def test_parts_fitted_to_a_cancelled_job_are_found(store, account, site, contract) -> None:
    """A cancelled job used the parts, so the shelf and the job disagree."""
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.inventory import InventoryRepository

    inventory = InventoryRepository(store)
    part = inventory.add_part(
        sku="SEAL-1",
        name="Seal",
        category="part",
        unit_cost_cents=500,
        sell_price_cents=900,
    )
    shelf = inventory.add_location(code="WH-9", name="Store", kind="warehouse")
    order = _job(store, account, site, contract, code="WO-802")
    store.execute(
        "INSERT INTO stock_moves (id, part_id, location_id, kind, quantity, work_order_id,"
        " recorded_at, created_at) VALUES (?, ?, ?, 'issue', -1, ?, ?, ?)",
        (
            "mov_01KJPRZB00K01KNJA6YD1YMG902",
            part.id,
            shelf.id,
            order.id,
            "2026-03-02T10:00:00Z",
            "2026-03-02T10:00:00Z",
        ),
    )
    store.execute("UPDATE work_orders SET status = 'cancelled' WHERE id = ?", (order.id,))

    assert run_checks(store).rules.get("parts fitted to a cancelled job") == 1


def test_a_machine_under_two_live_contracts_is_found(store, account, asset) -> None:
    """Two live agreements covering one machine means one of them is wrong."""
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    contracts = ContractRepository(store)
    covering = ContractCoverage(store)
    lifecycle = ContractLifecycle(store)
    for code in ("C-1", "C-2"):
        contract = contracts.create(
            customer_id=account.id,
            code=code,
            name=code,
            coverage="labour_only",
            billing_cadence="monthly",
            price_cents=10_000,
            labour_rate_cents=7_000,
            starts_on="2026-01-01",
            ends_on="2027-01-01",
        )
        covering.cover_asset(contract.id, asset.id, covered_from="2026-01-01")
        lifecycle.activate(contract.id)

    assert run_checks(store).rules.get("machine under two live contracts") == 1


def test_a_contract_active_past_its_end_date_is_found(store, account, asset) -> None:
    """A contract still active after its last covered day is a book nobody closed."""
    from fieldmark.domain.checks import run_checks
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    contracts = ContractRepository(store)
    contract = contracts.create(
        customer_id=account.id,
        code="C-9",
        name="Old",
        coverage="labour_only",
        billing_cadence="monthly",
        price_cents=10_000,
        labour_rate_cents=7_000,
        starts_on="2025-01-01",
        ends_on="2025-12-31",
    )
    ContractCoverage(store).cover_asset(contract.id, asset.id, covered_from="2025-01-01")
    ContractLifecycle(store).activate(contract.id)

    assert run_checks(store).rules.get("contract still active after its end date") == 1


def test_an_unknown_rule_is_refused_the_same_way_by_both_commands(run, tmp_path) -> None:
    assert run("init")[0] == 0
    target = tmp_path / "check.csv"
    looked = run("check", "--rule", "no-such-rule")
    exported = run("export", "check", "--rule", "no-such-rule", "--out", str(target))
    assert looked == exported
    assert exported[0] in {1, 2}
    assert "no rule called no-such-rule; the rules are: " in exported[2]
    assert not target.exists()
