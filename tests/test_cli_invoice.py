"""Invoices through the command line."""

from __future__ import annotations

import json
from collections.abc import Callable

from tests.desk_day import complete_on

Run = Callable[..., tuple[int, str, str]]


def _billable_job(prepared: Run) -> None:
    """A completed job with an hour and a half on it."""
    prepared("technician", "add", "--code", "T-01", "--name", "Sam Rivera")
    status, _, err = prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-1",
        "--kind",
        "corrective",
        "--priority",
        "normal",
        "--summary",
        "Fan motor failed",
        "--reported",
        "2026-03-02T09:00:00Z",
    )
    assert status == 0, err
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-01",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:30:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")


def test_a_job_is_billed_and_issued(prepared: Run) -> None:
    _billable_job(prepared)
    status, out, err = prepared(
        "invoice", "workorder", "WO-1", "--number", "INV-1", "--tax-rate", "19"
    )
    assert status == 0, err
    assert "INV-1" in out
    status, out, _ = prepared("invoice", "issue", "INV-1", "--on", "2026-03-10")
    assert status == 0
    assert "2026-04-09" in out


def test_a_payment_moves_the_invoice_to_paid(prepared: Run) -> None:
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-2", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-2", "--on", "2026-03-10")
    status, out, err = prepared(
        "invoice",
        "pay",
        "INV-2",
        "--amount",
        "151.72",
        "--on",
        "2026-03-20",
        "--method",
        "bank_transfer",
    )
    assert status == 0, err
    assert "paid" in out


def test_the_invoice_shows_its_lines(prepared: Run) -> None:
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-3", "--tax-rate", "19")
    status, out, _ = prepared("invoice", "show", "INV-3")
    assert status == 0
    assert "labour" in out
    assert "outstanding" in out


def test_the_json_view_carries_the_totals(prepared: Run) -> None:
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-4", "--tax-rate", "19")
    status, out, _ = prepared("--json", "invoice", "show", "INV-4")
    assert status == 0
    payload = json.loads(out)["data"]
    assert payload["subtotal_cents"] == 12_750
    assert payload["tax_cents"] == 2_423
    assert payload["outstanding_cents"] == payload["total_cents"]


def test_a_contract_period_can_be_billed(prepared: Run) -> None:
    prepared(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-1",
        "--name",
        "Cover",
        "--coverage",
        "labour_only",
        "--cadence",
        "monthly",
        "--price",
        "450.00",
        "--labour-rate",
        "85.00",
        "--starts",
        "2026-03-01",
        "--ends",
        "2027-02-28",
        "--tax-rate",
        "19",
    )
    prepared("contract", "cover", "--customer", "ACME", "PM-1", "--site", "HQ", "--asset", "CH-01")
    prepared("contract", "activate", "--customer", "ACME", "PM-1")
    status, out, err = prepared(
        "invoice",
        "contract",
        "--customer",
        "ACME",
        "PM-1",
        "--number",
        "INV-5",
        "--from",
        "2026-03-01",
        "--to",
        "2026-04-01",
    )
    assert status == 0, err
    assert "INV-5" in out


def test_invoices_are_listed_for_an_account(prepared: Run) -> None:
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-6")
    status, out, _ = prepared("invoice", "list", "--customer", "ACME")
    assert status == 0
    assert "INV-6" in out


def test_a_void_invoice_is_reported(prepared: Run) -> None:
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-7")
    status, out, _ = prepared(
        "invoice", "void", "INV-7", "--reason", "raised against the wrong account"
    )
    assert status == 0
    assert "void" in out


def test_outstanding_is_reported(prepared: Run) -> None:
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-8")
    status, out, _ = prepared("invoice", "outstanding", "INV-8")
    assert status == 0
    assert "outstanding" in out


def test_an_unknown_invoice_is_reported(prepared: Run) -> None:
    status, _, err = prepared("invoice", "show", "NOPE")
    assert status == 2
    assert "FM-1200" in err


def test_money_can_be_handed_back_and_is_then_gone(prepared: Run) -> None:
    """A refund is recorded, and the invoice holds nothing more to give."""
    _billable_job(prepared)
    status, _, err = prepared(
        "invoice", "workorder", "WO-1", "--number", "INV-R", "--tax-rate", "19"
    )
    assert status == 0, err
    prepared("invoice", "issue", "INV-R", "--on", "2026-03-10")
    status, _, err = prepared(
        "invoice", "pay", "INV-R", "--amount", "10.00", "--on", "2026-03-11", "--method", "cash"
    )
    assert status == 0, err
    status, out, err = prepared(
        "invoice",
        "refund",
        "INV-R",
        "--amount",
        "10.00",
        "--on",
        "2026-03-12",
        "--method",
        "cash",
        "--reason",
        "charged twice",
    )
    assert status == 0, err
    assert "still held" in out
    status, _, err = prepared(
        "invoice",
        "refund",
        "INV-R",
        "--amount",
        "1.00",
        "--on",
        "2026-03-13",
        "--method",
        "cash",
        "--reason",
        "again",
    )
    assert status != 0
    assert "more than the invoice still holds" in err


def test_a_refund_says_what_the_invoice_still_holds(prepared: Run) -> None:
    """The figure a manager needs next is the money still there to give back."""
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-J", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-J", "--on", "2026-03-10")
    prepared(
        "invoice", "pay", "INV-J", "--amount", "30.00", "--on", "2026-03-11", "--method", "cash"
    )
    status, out, err = prepared(
        "--json",
        "invoice",
        "refund",
        "INV-J",
        "--amount",
        "10.00",
        "--on",
        "2026-03-12",
        "--method",
        "cash",
        "--reason",
        "overpaid",
    )
    assert status == 0, err
    payload = json.loads(out)["data"]
    assert payload["refunded_cents"] == 1_000
    assert payload["still_held_cents"] == 2_000


def test_an_invoice_shows_the_money_that_went_back(prepared: Run) -> None:
    """The record a manager opens has to show the refunds against it."""
    _billable_job(prepared)
    prepared("invoice", "workorder", "WO-1", "--number", "INV-SH", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-SH", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-SH", "--amount", "20.00", "--on", "2026-03-02", "--method", "cash"
    )
    prepared(
        "invoice",
        "refund",
        "INV-SH",
        "--amount",
        "5.00",
        "--on",
        "2026-03-03",
        "--method",
        "cash",
        "--reason",
        "overpaid",
    )
    status, out, err = prepared("invoice", "show", "INV-SH")
    assert status == 0, err
    assert "still held" in out
    assert "USD 15.00" in out
    status, out, err = prepared("--json", "invoice", "show", "INV-SH")
    assert status == 0, err
    payload = json.loads(out)["data"]
    assert payload["refundable_cents"] == 1_500
    assert len(payload["refunds"]) == 1
