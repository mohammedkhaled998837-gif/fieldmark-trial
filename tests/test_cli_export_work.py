"""The rest of the commands through the CLI: rota, purchasing, reports."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.desk_day import complete_on
from tests.support import _reported_job

Run = Callable[..., tuple[int, str, str]]


def _today() -> str:
    """Today as the book reads it: a UTC day, never the machine's local date."""
    from tests.desk_day import OPENING

    return OPENING.date().isoformat()


def test_the_rota_can_find_room_for_a_visit(prepared: Run) -> None:
    prepared("technician", "add", "--code", "T-90", "--name", "Sam Rivera")
    status, out, err = prepared("rota", "find", "--date", "2026-03-09", "--minutes", "60")
    assert status == 0, err
    assert "T-90" in out
    status, out, err = prepared("rota", "find", "--date", "2026-03-09", "--minutes", "600")
    assert status == 0, err
    assert "nobody has 600 minutes free" in out


def test_the_job_report_shows_cost_against_billed(prepared: Run) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-95",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
    )
    status, out, err = prepared("report", "job", "WO-95")
    assert status == 0, err
    assert "billed USD 0.00" in out
    assert "margin USD 0.00" in out


def test_the_aged_report_shows_every_bucket(prepared: Run) -> None:
    status, out, err = prepared("report", "aged")
    assert status == 0, err
    assert "not due" in out
    assert "91+ days late" in out


def test_a_quote_is_raised_and_accepted(prepared: Run) -> None:
    status, out, err = prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-1",
        "--line",
        "labour:Strip down:2:85.00",
        "--line",
        "parts:Bearing:1:42.00",
        "--valid-until",
        "2099-04-01",
    )
    assert status == 0, err
    assert "raised Q-1 for USD 212.00" in out
    prepared("quote", "send", "Q-1")
    status, out, err = prepared("quote", "accept", "Q-1", "--work-order", "WO-Q1")
    assert status == 0, err
    assert "Q-1 accepted; WO-Q1 is drafted" in out
    status, out, err = prepared("quote", "show", "Q-1")
    assert status == 0, err
    assert "total USD 212.00" in out


def test_a_statement_can_be_written_for_a_customer(prepared: Run, tmp_path: Path) -> None:
    destination = tmp_path / "statement.md"
    status, out, err = prepared(
        "report", "statement", "--customer", "ACME", "--out", str(destination)
    )
    assert status == 0, err
    assert "wrote the statement for ACME" in out
    page = destination.read_text(encoding="utf-8")
    assert "statement of account" in page
    assert "Balance due: USD 0.00" in page


def test_an_accepted_quote_becomes_an_invoice(prepared: Run) -> None:
    prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-9",
        "--line",
        "labour:Strip down:1:85.00",
    )
    prepared("quote", "accept", "Q-9", "--work-order", "WO-Q9")
    status, out, err = prepared("invoice", "from-quote", "Q-9", "--number", "INV-Q9")
    assert status == 0, err
    assert "drafted INV-Q9 for USD 85.00 from Q-9" in out


def test_an_invoice_can_be_credited(prepared: Run) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-C1",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
        "--asset",
        "CH-01",
    )
    prepared("technician", "add", "--code", "T-C1", "--name", "Sam Rivera")
    prepared(
        "workorder", "schedule", "WO-C1", "--technician", "T-C1", "--at", "2026-03-02T09:00:00Z"
    )
    prepared("workorder", "start", "WO-C1")
    prepared(
        "workorder",
        "hours",
        "WO-C1",
        "--technician",
        "T-C1",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    prepared("workorder", "complete", "WO-C1", "--note", "Replaced the fan motor")
    prepared("invoice", "workorder", "WO-C1", "--number", "INV-C1")
    prepared("invoice", "issue", "INV-C1")
    status, out, err = prepared(
        "invoice",
        "credit",
        "INV-C1",
        "--credit-number",
        "CN-C1",
        "--amount",
        "20.00",
        "--reason",
        "late arrival",
    )
    assert status == 0, err
    assert "credited USD 20.00 on INV-C1" in out
    assert "still owed" in out


def test_the_revenue_report_has_a_row_per_month(prepared: Run) -> None:
    status, out, err = prepared("report", "revenue", "--months", "3")
    assert status == 0, err
    assert "nothing billed yet" in out


def test_the_dispatch_board_prints_both_tables(prepared: Run) -> None:
    status, out, err = prepared("report", "dispatch")
    assert status == 0, err
    assert "board for" in out
    assert "no active technician" in out
    assert "nothing waiting" in out
    status, out, err = prepared("report", "dispatch", "--on", "31-12-2026")
    assert status == 2
    assert "YYYY-MM-DD" in err


def test_the_renewal_report_says_when_nothing_ends(prepared: Run) -> None:
    status, out, err = prepared("report", "renewals", "--days", "30")
    assert status == 0, err
    assert "nothing ending in the window" in out
    status, out, err = prepared("report", "renewals", "--days", "-2")
    assert status == 2


def test_the_repeat_offenders_gather_under_the_site(prepared: Run) -> None:
    """Six machines failing twice is a building; one failing twelve times is a machine."""
    for code, reported in (("WO-11", "2026-03-02T09:00:00Z"), ("WO-12", "2026-03-04T09:00:00Z")):
        status, _, err = prepared(
            "workorder",
            "open",
            "--customer",
            "ACME",
            "--site",
            "HQ",
            "--asset",
            "CH-01",
            "--code",
            code,
            "--kind",
            "corrective",
            "--priority",
            "high",
            "--summary",
            "Chiller tripped",
            "--reported",
            reported,
        )
        assert status == 0, err
        status, _, err = prepared("workorder", "start", code)
        assert status == 0, err
        status, _, err = prepared("workorder", "complete", code, "--note", "belt swapped")
        assert status == 0, err

    status, out, err = prepared("--json", "report", "trouble", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "trouble", "--days", "3650", "--by-site")
    assert status == 0, err
    sites = json.loads(out)

    assert sum(row["assets"] for row in sites["data"]) == len(plain["data"])
    assert sum(row["jobs"] for row in sites["data"]) == sum(row["jobs"] for row in plain["data"])
    assert sites["data"][0]["site_code"] == "HQ"


def test_the_trouble_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "trouble")
    assert status == 0, err
    assert "no repeat offenders in the window" in out
    status, out, err = prepared("report", "trouble", "--days", "0")
    assert status == 2


def test_the_crew_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "crew")
    assert status == 0, err
    assert "no labour booked in the window" in out
    status, out, err = prepared("report", "crew", "--days", "0")
    assert status == 2


def test_the_stock_value_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "stock-value")
    assert status == 0, err
    assert "nothing in stock" in out
    assert "cost" in out


def test_the_response_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "response")
    assert status == 0, err
    assert "no work reported in the window" in out
    status, out, err = prepared("report", "response", "--days", "0")
    assert status == 2


def test_the_uncovered_report_lists_equipment_without_a_contract(prepared: Run) -> None:
    status, out, err = prepared("report", "uncovered")
    assert status == 0, err
    assert "uncovered" in out
    status, out, err = prepared("report", "uncovered", "--critical-only")
    assert status == 0, err


def test_the_plan_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "plan")
    assert status == 0, err
    assert "no planned visits in the window" in out
    status, out, err = prepared("report", "plan", "--days", "0")
    assert status == 2


def test_the_backlog_report_prints_its_bands(prepared: Run) -> None:
    status, out, err = prepared("report", "backlog")
    assert status == 0, err
    assert "this week" in out
    status, out, err = prepared("report", "backlog", "--on", "31-12-2026")
    assert status == 2


def test_the_accounts_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "accounts")
    assert status == 0, err
    assert "CUSTOMER" in out
    assert "owed" in out
    status, out, err = prepared("report", "accounts", "--days", "0")
    assert status == 2


def test_the_fix_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "fixes")
    assert status == 0, err
    assert "nothing closed in the window" in out
    status, out, err = prepared("report", "fixes", "--days", "0")
    assert status == 2


def test_the_dispatch_board_accepts_a_skill_filter(prepared: Run) -> None:
    status, out, err = prepared("report", "dispatch", "--skill", "refrigeration", "--level", "3")
    assert status == 0, err
    assert "board for" in out


def test_the_certificate_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "certificates")
    assert status == 0, err
    assert "nothing expiring in the window" in out
    status, out, err = prepared("report", "certificates", "--days", "-1")
    assert status == 2


def test_a_stocktake_can_be_recorded_from_the_cli(prepared: Run) -> None:
    prepared(
        "stock",
        "add-part",
        "--sku",
        "BLT-1",
        "--name",
        "Belt",
        "--category",
        "belts",
        "--cost",
        "20.00",
        "--price",
        "35.00",
    )
    prepared(
        "stock", "add-location", "--code", "WH-1", "--name", "Main store", "--kind", "warehouse"
    )
    status, out, err = prepared(
        "stock", "count", "--part", "BLT-1", "--location", "WH-1", "--counted", "4"
    )
    assert status == 0, err
    assert "adjusted by 4" in out


def test_the_variance_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "variance")
    assert status == 0, err
    assert "no adjustments in the window" in out
    status, out, err = prepared("report", "variance", "--days", "0")
    assert status == 2


def test_customers_and_assets_can_be_exported(prepared: Run, tmp_path) -> None:
    customers = tmp_path / "customers.csv"
    status, _, err = prepared("export", "customers", "--out", str(customers))
    assert status == 0, err
    header = customers.read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("code,name,billing_email")
    assets = tmp_path / "assets.csv"
    status, _, err = prepared("export", "assets", "--out", str(assets))
    assert status == 0, err
    assert assets.read_text(encoding="utf-8").splitlines()[0].startswith("code,name,category")
    assert "ACME" in customers.read_text(encoding="utf-8")


def test_invoices_and_contracts_can_be_exported(prepared: Run, tmp_path) -> None:
    invoices = tmp_path / "invoices.csv"
    status, _, err = prepared("export", "invoices", "--out", str(invoices))
    assert status == 0, err
    assert invoices.read_text(encoding="utf-8").splitlines()[0].startswith("number,customer_id")
    contracts = tmp_path / "contracts.csv"
    status, _, err = prepared("export", "contracts", "--out", str(contracts))
    assert status == 0, err
    assert contracts.read_text(encoding="utf-8").splitlines()[0].startswith("code,name,customer_id")


def test_the_promise_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "promises")
    assert status == 0, err
    assert "no resolution promises in the window" in out
    status, out, err = prepared("report", "promises", "--days", "0")
    assert status == 2


def test_the_warranty_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "warranty")
    assert status == 0, err
    assert "nothing coming out of cover in the window" in out
    status, out, err = prepared("report", "warranty", "--days", "-1")
    assert status == 2


def test_an_asset_history_can_be_read_from_the_cli(prepared: Run) -> None:
    status, out, err = prepared("asset", "history", "--customer", "ACME", "--site", "HQ", "CH-01")
    assert status == 0, err
    assert "nothing recorded against CH-01 yet" in out


def test_the_callback_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "callbacks")
    assert status == 0, err
    assert "no return visits in the window" in out
    status, out, err = prepared("report", "callbacks", "--days", "0")
    assert status == 2


def test_a_quote_can_be_revised_from_the_cli(prepared: Run) -> None:
    prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-500",
        "--line",
        "labour:Two hours:2:85.00",
    )
    status, out, err = prepared("quote", "revise", "Q-500", "--number", "Q-501")
    assert status == 0, err
    assert "revises Q-500" in out


def test_the_revision_report_prints_its_empty_state(prepared: Run) -> None:
    status, out, err = prepared("report", "revisions")
    assert status == 0, err
    assert "no quote has been revised yet" in out


MONEY_REPORTS: tuple[tuple[str, ...], ...] = (
    ("report", "accounts"),
    ("report", "aged"),
    ("report", "overdue", "--customer", "ACME"),
    ("report", "revenue"),
    ("report", "tax"),
    ("report", "payments"),
    ("report", "credits"),
    ("report", "margins"),
    ("report", "profitability"),
    ("report", "stock-value"),
    ("report", "stock-moves"),
    ("report", "backlog"),
    ("report", "promises"),
)


@pytest.mark.parametrize("argv", MONEY_REPORTS)
def test_every_money_report_runs_on_a_book_with_a_customer(
    prepared: Run, argv: tuple[str, ...]
) -> None:
    """A report that cannot run on an ordinary book is not a report."""
    status, out, err = prepared(*argv)
    assert status == 0, err
    assert out.strip()


def test_refunds_can_be_written_out_for_a_spreadsheet(prepared: Run, tmp_path: Path) -> None:
    """The money that went back is a ledger too, and a ledger belongs in a file."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-01", "--name", "Sam Rivera")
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
    prepared("invoice", "workorder", "WO-1", "--number", "INV-RF", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-RF", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-RF", "--amount", "20.00", "--on", "2026-03-02", "--method", "cash"
    )
    prepared(
        "invoice",
        "refund",
        "INV-RF",
        "--amount",
        "5.00",
        "--on",
        "2026-03-03",
        "--method",
        "cash",
        "--reason",
        "overpaid",
    )
    destination = tmp_path / "refunds.csv"
    status, out, err = prepared(
        "export", "refunds", "--out", str(destination), "--customer", "ACME"
    )
    assert status == 0, err
    assert "wrote 1 refunds" in out
    text = destination.read_text(encoding="utf-8")
    assert "INV-RF" in text
    assert "overpaid" in text


def test_payments_and_credits_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """Both ledgers the reports read can be handed to a spreadsheet."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-02", "--name", "Alex Kim")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-02",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "80.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fixed")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-PC", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-PC", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-PC", "--amount", "10.00", "--on", "2026-03-02", "--method", "cash"
    )
    prepared(
        "invoice",
        "credit",
        "INV-PC",
        "--credit-number",
        "CN-PC",
        "--amount",
        "2.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-02",
    )

    payments_file = tmp_path / "payments.csv"
    status, out, err = prepared("export", "payments", "--out", str(payments_file))
    assert status == 0, err
    assert "wrote 1 payments" in out
    assert "INV-PC" in payments_file.read_text(encoding="utf-8")

    credits_file = tmp_path / "credits.csv"
    status, out, err = prepared("export", "credits", "--out", str(credits_file))
    assert status == 0, err
    assert "wrote 1 credit notes" in out
    assert "CN-PC" in credits_file.read_text(encoding="utf-8")


def test_a_money_list_keeps_its_totals_in_the_json(prepared: Run) -> None:
    """The figure under a list of receipts is the reason the list was read."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-03", "--name", "Nadia Hassan")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-03",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:30:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-J", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-J", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-J", "--amount", "40.00", "--on", "2026-03-02", "--method", "cash"
    )
    prepared(
        "invoice",
        "refund",
        "INV-J",
        "--amount",
        "15.00",
        "--on",
        "2026-03-03",
        "--method",
        "cash",
        "--reason",
        "overpaid",
    )
    prepared(
        "invoice",
        "credit",
        "INV-J",
        "--credit-number",
        "CN-J",
        "--amount",
        "10.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-04",
    )

    status, out, err = prepared("--json", "report", "payments")
    assert status == 0, err
    totals = json.loads(out)["totals"]
    assert totals["received_cents"] == 4000
    assert totals["refunded_cents"] == 1500
    assert totals["net_cents"] == 2500
    assert totals["by_method"] == {"cash": 4000}

    status, out, err = prepared("--json", "report", "refunds")
    assert status == 0, err
    assert json.loads(out)["totals"]["refunded_cents"] == 1500

    status, out, err = prepared("--json", "report", "credits")
    assert status == 0, err
    assert json.loads(out)["totals"]["credited_cents"] == 1000


def test_a_money_report_carries_its_figures_and_its_sentence(prepared: Run) -> None:
    """The line under a money table is a figure a script needs, not prose."""
    status, out, err = prepared("--json", "report", "accounts")
    assert status == 0, err
    payload = json.loads(out)
    assert set(payload["totals"]) == {"billed_cents", "owed_cents", "since"}
    assert "billed" in payload["summary"]
    assert "notes" not in payload

    status, out, err = prepared("--json", "report", "tax")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["due_cents"] == 0
    assert payload["summary"] == "Tax due: USD 0.00"


def test_backlog_stock_and_cash_carry_their_totals(prepared: Run) -> None:
    """Each of these ends with a figure the reader came for."""
    status, out, err = prepared("--json", "report", "backlog")
    assert status == 0, err
    payload = json.loads(out)
    assert set(payload["totals"]) == {"jobs", "oldest_days", "as_of"}
    assert "open as of" in payload["summary"]

    status, out, err = prepared("--json", "report", "stock-value")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"] == {"cost_cents": 0, "retail_cents": 0}

    status, out, err = prepared("--json", "report", "cash")
    assert status == 0, err
    payload = json.loads(out)
    assert set(payload["totals"]) == {"in_cents", "out_cents", "net_cents"}
    assert payload["totals"]["net_cents"] == 0


def test_check_and_find_count_what_they_found(prepared: Run) -> None:
    """The number of findings is the answer; the list is the evidence."""
    status, out, err = prepared("--json", "check")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["findings"] == 0
    assert payload["summary"] == "0 findings"

    status, out, err = prepared("--json", "find", "ACME")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["matches"] == len(payload["data"])


def test_the_service_reports_carry_their_counts(prepared: Run) -> None:
    """A rate or a count under a service table is the figure the reader wants."""
    expected = {
        "promises": {"promised", "missed", "at_risk", "kept_bp", "since"},
        "callbacks": {"callbacks", "jobs", "rate_bp", "since"},
        "revisions": {"revisions", "original_cents", "revised_cents"},
        "plan": {"due", "overdue", "adherence_bp", "since"},
        "fixes": {"closed", "reopened", "stuck_bp", "since"},
    }
    for command, keys in expected.items():
        status, out, err = prepared("--json", "report", command)
        assert status == 0, err
        payload = json.loads(out)
        assert set(payload["totals"]) == keys, command
        assert payload["summary"], command


def test_arrears_quotes_and_stock_moves_carry_their_figures(prepared: Run) -> None:
    """What is owed, what was accepted and what moved are the reasons to look."""
    status, out, err = prepared("--json", "report", "aged")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["outstanding_cents"] == sum(payload["totals"]["buckets"].values())

    status, out, err = prepared("--json", "report", "quotes")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["conversion_bp"] == 0
    assert payload["totals"]["states"] == {"accepted": 0, "declined": 0, "draft": 0, "sent": 0}

    status, out, err = prepared("--json", "report", "stock-moves")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"] == {"moves": 0, "quantity": 0, "cost_cents": 0}


def test_invoices_payments_and_credits_can_be_narrowed(prepared: Run, tmp_path: Path) -> None:
    """A reconciliation is one customer or one window, not the whole book."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-04", "--name", "Omar Fathi")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-04",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    status, _, err = prepared(
        "invoice", "workorder", "WO-1", "--number", "INV-N", "--tax-rate", "19"
    )
    assert status == 0, err
    status, _, err = prepared("invoice", "issue", "INV-N", "--on", "2026-03-02")
    assert status == 0, err
    prepared(
        "invoice", "pay", "INV-N", "--amount", "10.00", "--on", "2026-03-02", "--method", "cash"
    )
    prepared(
        "invoice",
        "credit",
        "INV-N",
        "--credit-number",
        "CN-N",
        "--amount",
        "2.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-03",
    )

    for name, marker in (("invoices", "INV-N"), ("payments", "INV-N"), ("credits", "CN-N")):
        destination = tmp_path / f"{name}.csv"
        status, _out, err = prepared(
            "export", name, "--out", str(destination), "--customer", "ACME", "--days", "3650"
        )
        assert status == 0, err
        assert marker in destination.read_text(encoding="utf-8"), name
        status, _, err = prepared("export", name, "--out", str(destination), "--customer", "NOBODY")
        assert status != 0, name


def test_a_zero_in_an_export_is_a_zero(prepared: Run, tmp_path: Path) -> None:
    """An empty cell and a zero are different answers to a spreadsheet."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-05", "--name", "Salma Adel")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-05",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-Z", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-Z", "--on", "2026-03-02")

    destination = tmp_path / "invoices.csv"
    status, _out, err = prepared("export", "invoices", "--out", str(destination))
    assert status == 0, err
    rows = destination.read_text(encoding="utf-8").splitlines()
    header = rows[0].split(",")
    cells = rows[1].split(",")
    tax = cells[header.index("tax_cents")]
    assert tax == "0", rows[1]


def test_work_orders_can_be_narrowed_to_one_customer(prepared: Run, tmp_path: Path) -> None:
    """A month's jobs for one account is the file a review asks for."""
    _reported_job(prepared)
    destination = tmp_path / "workorders.csv"
    status, _, err = prepared(
        "export", "workorders", "--out", str(destination), "--customer", "ACME", "--days", "3650"
    )
    assert status == 0, err
    assert "WO-1" in destination.read_text(encoding="utf-8")
    open_only = tmp_path / "open.csv"
    status, _out, err = prepared("export", "workorders", "--out", str(open_only), "--open-only")
    assert status == 0, err
    assert "WO-1" in open_only.read_text(encoding="utf-8")


def test_stock_reports_can_be_read_one_location_or_one_kind(prepared: Run) -> None:
    """A warehouse manager asks about their own shelves, not the whole company."""
    prepared("stock", "add-location", "--code", "WH-A", "--name", "Main", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-9",
        "--name",
        "Filter",
        "--category",
        "filter",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "FILT-9", "--location", "WH-A", "--quantity", "4"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "stock-value", "--location", "WH-A")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    assert payload["totals"]["cost_cents"] == 4000

    status, out, err = prepared("--json", "report", "stock-value", "--location", "NOPE")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["cost_cents"] == 0

    status, out, err = prepared("--json", "report", "stock-moves", "--kind", "receipt")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["moves"] == 1
    assert all(row["kind"] == "receipt" for row in payload["data"])


def test_the_callback_report_can_be_read_by_account(prepared: Run, tmp_path: Path) -> None:
    """The same return visits, gathered under the account that paid for them."""
    status, out, err = prepared("report", "callbacks")
    assert status == 0, err
    assert "no return visits in the window" in out

    status, out, err = prepared("--json", "report", "callbacks", "--by-customer")
    assert status == 0, err
    assert json.loads(out)["data"] == []

    machines = tmp_path / "callbacks.csv"
    status, _, err = prepared("export", "callbacks", "--out", str(machines))
    assert status == 0, err
    assert machines.read_text(encoding="utf-8").splitlines()[0] == (
        "code,name,jobs,callbacks,rate_bp"
    )

    accounts = tmp_path / "callback-accounts.csv"
    status, _, err = prepared("export", "callbacks", "--out", str(accounts), "--by-customer")
    assert status == 0, err
    assert accounts.read_text(encoding="utf-8").splitlines()[0] == (
        "code,name,jobs,callbacks,assets,rate_bp"
    )


def test_the_traffic_can_be_read_by_the_shelf_it_crossed(prepared: Run, tmp_path: Path) -> None:
    """A movement happens somewhere, and where it happened is a manager's question."""
    prepared("stock", "add-location", "--code", "WH-A", "--name", "Main", "--kind", "warehouse")
    prepared("stock", "add-location", "--code", "VAN-1", "--name", "Van one", "--kind", "van")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-9",
        "--name",
        "Filter",
        "--category",
        "filter",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    status, _, err = prepared(
        "stock", "receive", "--part", "FILT-9", "--location", "WH-A", "--quantity", "4"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "stock-moves")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "stock-moves", "--by-location")
    assert status == 0, err
    places = json.loads(out)

    assert sum(row["moves"] for row in places["data"]) == plain["totals"]["moves"]
    assert sum(row["cost_cents"] for row in places["data"]) == plain["totals"]["cost_cents"]
    assert {row["code"] for row in places["data"]} == {"WH-A"}

    sheet = tmp_path / "places.csv"
    status, _, err = prepared("export", "stock-moves", "--out", str(sheet), "--by-location")
    assert status == 0, err
    assert sheet.read_text(encoding="utf-8").splitlines()[0] == (
        "code,name,kind,moves,quantity,cost_cents"
    )
    assert "WH-A" in sheet.read_text(encoding="utf-8")

    kinds = tmp_path / "kinds.csv"
    status, _, err = prepared("export", "stock-moves", "--out", str(kinds))
    assert status == 0, err
    assert kinds.read_text(encoding="utf-8").splitlines()[0] == ("kind,moves,quantity,cost_cents")


def test_a_report_with_rows_still_answers_in_json(prepared: Run) -> None:
    """The JSON of a report used to break the moment it had a row to print.

    Four reports asked for the row object itself rather than its fields, so an
    empty book parsed and a real one raised "Object of type ... is not JSON
    serializable".
    """
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-06", "--name", "Huda Kamal")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-06",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-R", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-R", "--on", "2026-03-02")
    prepared("stock", "add-location", "--code", "WH-B", "--name", "Back", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-8",
        "--name",
        "Filter",
        "--category",
        "filter",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "FILT-8", "--location", "WH-B", "--quantity", "3"
    )
    assert status == 0, err

    for argv in (
        ("report", "tax"),
        ("report", "aged"),
        ("report", "quotes"),
        ("report", "stock-moves"),
        ("report", "stock-value"),
    ):
        status, out, err = prepared("--json", *argv)
        assert status == 0, err
        payload = json.loads(out)
        assert payload["data"], argv


def test_stock_can_be_read_one_part_at_a_time(prepared: Run) -> None:
    """The shelf view answers "how much is here", the part view "where is it"."""
    prepared("stock", "add-location", "--code", "WH-C", "--name", "Front", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "BELT-1",
        "--name",
        "Belt",
        "--category",
        "belt",
        "--cost",
        "12.00",
        "--price",
        "20.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "BELT-1", "--location", "WH-C", "--quantity", "5"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "stock-value", "--parts")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    line = payload["data"][0]
    assert line["sku"] == "BELT-1"
    assert line["location_code"] == "WH-C"
    assert line["quantity"] == 5
    assert line["cost_cents"] == 6000
    assert line["retail_cents"] == 10000
    assert payload["totals"] == {"units": 5, "cost_cents": 6000, "retail_cents": 10000}

    status, out, err = prepared("--json", "report", "stock-value", "--parts", "--location", "WH-C")
    assert status == 0, err
    assert len(json.loads(out)["data"]) == 1
    status, out, err = prepared("--json", "report", "stock-value", "--parts", "--location", "NOPE")
    assert status == 0, err
    assert json.loads(out)["data"] == []


def test_stock_can_be_written_out_for_a_spreadsheet(prepared: Run, tmp_path: Path) -> None:
    """A stocktake is reconciled in a spreadsheet, not on a screen."""
    prepared("stock", "add-location", "--code", "WH-D", "--name", "Back", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "HOSE-1",
        "--name",
        "Hose",
        "--category",
        "hose",
        "--cost",
        "8.00",
        "--price",
        "13.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "HOSE-1", "--location", "WH-D", "--quantity", "2"
    )
    assert status == 0, err

    destination = tmp_path / "stock.csv"
    status, out, err = prepared("export", "stock", "--out", str(destination))
    assert status == 0, err
    assert "wrote 1 stock lines" in out
    text = destination.read_text(encoding="utf-8")
    assert "HOSE-1" in text
    assert "WH-D" in text
    assert ",1600,2600" in text


def test_overdue_can_be_read_across_the_whole_book(prepared: Run) -> None:
    """A credit controller asks which invoices are late anywhere, not one by one."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-07", "--name", "Rania Said")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-07",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-L", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-L", "--on", "2026-03-02")

    status, out, err = prepared("--json", "report", "overdue", "--until", "2026-04-30")
    assert status == 0, err
    payload = json.loads(out)
    assert [row["number"] for row in payload["data"]] == ["INV-L"]
    assert payload["data"][0]["customer_code"] == "ACME"
    assert payload["data"][0]["days_late"] == 29
    assert payload["totals"]["customers"] == 1
    assert payload["totals"]["outstanding_cents"] > 0

    status, out, err = prepared("--json", "report", "overdue", "--until", "2026-03-02")
    assert status == 0, err
    assert json.loads(out)["data"] == []

    status, out, err = prepared(
        "--json", "report", "overdue", "--customer", "ACME", "--until", "2026-04-30"
    )
    assert status == 0, err
    assert len(json.loads(out)["data"]) == 1


def test_an_invoice_shows_the_notes_credited_against_it(prepared: Run) -> None:
    """An invoice view that hides the credit notes explains the wrong balance."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-08", "--name", "Mona Farid")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-08",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-C", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-C", "--on", "2026-03-02")
    prepared(
        "invoice",
        "credit",
        "INV-C",
        "--credit-number",
        "CN-C",
        "--amount",
        "25.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-05",
    )

    status, out, err = prepared("--json", "invoice", "show", "INV-C")
    assert status == 0, err
    payload = json.loads(out)["data"]
    assert [note["number"] for note in payload["credits"]] == ["CN-C"]
    assert payload["credited_cents"] == 2500
    assert payload["outstanding_cents"] > 0

    status, out, err = prepared("invoice", "show", "INV-C")
    assert status == 0, err
    assert "CN-C" in out
    assert "credited: USD 25.00" in out


def test_supplier_spend_says_where_the_money_went(prepared: Run) -> None:
    """Purchasing is the other half of the money: who was paid, and for what."""
    status, _, err = prepared(
        "purchase",
        "add-supplier",
        "--code",
        "SUP-A",
        "--name",
        "Parts Co",
        "--email",
        "orders@parts.example",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "FAN-1",
        "--name",
        "Fan",
        "--category",
        "fan",
        "--cost",
        "30.00",
        "--price",
        "45.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-A", "--number", "PO-1", "--line", "FAN-1:4:30.00"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "suppliers", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["code"] == "SUP-A"
    assert row["orders"] == 1
    assert row["ordered_cents"] == 12000
    assert row["received_cents"] == 0
    assert row["outstanding_cents"] == 12000
    assert payload["totals"]["open_orders"] == 1
    assert "ordered USD 120.00" in payload["summary"]


def test_turnover_says_what_moved_and_what_is_still_sitting(prepared: Run) -> None:
    """Money on a shelf that never moves is the cost this report exists for."""
    prepared("stock", "add-location", "--code", "WH-T", "--name", "Store", "--kind", "warehouse")
    for sku, name in (("FAST-1", "Fast"), ("SLOW-1", "Slow")):
        status, _, err = prepared(
            "stock",
            "add-part",
            "--sku",
            sku,
            "--name",
            name,
            "--category",
            "filter",
            "--cost",
            "10.00",
            "--price",
            "15.00",
        )
        assert status == 0, err
        status, _, err = prepared(
            "stock", "receive", "--part", sku, "--location", "WH-T", "--quantity", "10"
        )
        assert status == 0, err
    status, _, err = prepared(
        "stock",
        "adjust",
        "--part",
        "FAST-1",
        "--location",
        "WH-T",
        "--quantity",
        "-4",
        "--note",
        "used",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "turnover", "--days", "30")
    assert status == 0, err
    payload = json.loads(out)
    by_sku = {row["sku"]: row for row in payload["data"]}
    assert by_sku["SLOW-1"]["on_hand"] == 10
    assert by_sku["SLOW-1"]["tied_cents"] == 10000
    assert payload["totals"]["still"] == 2
    assert payload["totals"]["tied_cents"] == 16000

    status, out, err = prepared("--json", "report", "turnover", "--days", "30", "--still")
    assert status == 0, err
    payload = json.loads(out)
    assert {row["sku"] for row in payload["data"]} == {"FAST-1", "SLOW-1"}


def test_suppliers_and_orders_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """Both halves of the buying ledger belong in a spreadsheet."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-B", "--name", "Bearings Ltd"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "BRG-1",
        "--name",
        "Bearing",
        "--category",
        "bearing",
        "--cost",
        "5.00",
        "--price",
        "9.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-B", "--number", "PO-9", "--line", "BRG-1:2:5.00"
    )
    assert status == 0, err

    suppliers = tmp_path / "suppliers.csv"
    status, _, err = prepared("export", "suppliers", "--out", str(suppliers))
    assert status == 0, err
    assert "SUP-B" in suppliers.read_text(encoding="utf-8")

    orders = tmp_path / "orders.csv"
    status, _, err = prepared(
        "export", "purchase-orders", "--out", str(orders), "--status", "draft"
    )
    assert status == 0, err
    assert "PO-9" in orders.read_text(encoding="utf-8")

    received = tmp_path / "received.csv"
    status, _out, err = prepared(
        "export", "purchase-orders", "--out", str(received), "--status", "received"
    )
    assert status == 0, err
    assert "PO-9" not in received.read_text(encoding="utf-8")


def test_the_promises_gather_into_bands(prepared: Run) -> None:
    """How much of the promise book is kept at all is what makes a resolution time honest."""
    status, out, err = prepared("--json", "report", "promises", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_response_gathers_into_bands(prepared: Run) -> None:
    """How much of the work is answered outside the promise is what a penalty reads."""
    status, out, err = prepared("--json", "report", "response", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_supplier_spend_gathers_into_bands(prepared: Run) -> None:
    """How much of the month's buying is carried on a promise rather than a shelf."""
    status, out, err = prepared("--json", "report", "suppliers", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_backlog_gathers_by_priority(prepared: Run) -> None:
    """Whether the promise being broken is the one with a penalty on it is a count."""
    _reported_job(prepared)
    status, out, err = prepared("--json", "report", "backlog", "--by-priority")
    assert status == 0, err
    levels = json.loads(out)
    by_priority = {row["priority"]: row for row in levels["data"]}
    assert by_priority["high"]["jobs"] == 1
    assert levels["totals"]["jobs"] == 1


def test_the_overdue_invoices_gather_by_age(prepared: Run) -> None:
    """How much of the money owed has been owed too long is what a provision is made from."""
    status, out, err = prepared("--json", "report", "overdue", "--by-age")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["bands"] == 0
    assert payload["totals"]["invoices"] == 0


def test_the_price_list_gathers_into_bands(prepared: Run) -> None:
    """How much of the shelf is sold too thin is where a price review starts."""
    status, out, err = prepared("--json", "report", "price-list", "--by-band")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_contract_margins_gather_into_bands(prepared: Run) -> None:
    """How much of the contract book is losing money is a count, not a name."""
    status, out, err = prepared("--json", "report", "margins", "--by-band")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_worked_days_gather_into_bands(prepared: Run) -> None:
    """How much of the capacity the book uses at all is the question behind hiring."""
    status, out, err = prepared(
        "--json", "report", "technician-days", "--by-band", "--days", "3650"
    )
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_billing_gaps_gather_under_the_account(prepared: Run) -> None:
    """One contract with a year of missing bills is a call, not a line in a list."""
    status, out, err = prepared("--json", "report", "gaps", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["accounts"] == 0
    assert payload["totals"]["missing"] == 0


def test_the_cover_gathers_into_bands(prepared: Run) -> None:
    """How much of the money in the store will not move this quarter is a count."""
    status, out, err = prepared("--json", "report", "turnover", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_quote_wins_gather_into_bands(prepared: Run) -> None:
    """Whether the pricing wins the work at all is a question about the price list."""
    status, out, err = prepared("--json", "report", "quote-win", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_price_moves_gather_into_bands(prepared: Run) -> None:
    """Whether the shelf carries a general rise or a handful of lines is a count."""
    status, out, err = prepared("--json", "report", "prices", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_supplier_scores_gather_into_bands(prepared: Run) -> None:
    """How much of the buying rests on a promise that holds is a count."""
    status, out, err = prepared("--json", "report", "supplier-score", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_parts_markup_gathers_into_bands(prepared: Run) -> None:
    """Whether the parts carry the job at all is the question behind an old price list."""
    status, out, err = prepared("--json", "report", "parts-per-job", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_revisions_gather_by_state(prepared: Run) -> None:
    """Whether prices are moved up before an acceptance or down to win one is a count."""
    status, out, err = prepared("--json", "report", "revisions", "--by-status")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["states"] == 0


def test_the_uncovered_machines_gather_by_criticality(prepared: Run) -> None:
    """Whether the estate without a contract is the equipment that matters is a count."""
    status, out, err = prepared("--json", "report", "uncovered", "--by-criticality")
    assert status == 0, err
    levels = json.loads(out)
    assert sum(row["machines"] for row in levels["data"]) == levels["totals"]["uncovered"]


def test_the_turns_gather_into_bands(prepared: Run) -> None:
    """How much of the money in stock is standing still is the shelf's real question."""
    status, out, err = prepared("--json", "report", "stock-turn", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_given_away_time_gathers_into_bands(prepared: Run) -> None:
    """How much of the day is given away in the trade is a pricing decision."""
    status, out, err = prepared("--json", "report", "given-away", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0
    assert empty["totals"]["given_minutes"] == 0


def test_the_lead_times_gather_into_slippage_bands(prepared: Run) -> None:
    """Whether the lead times in the system are worth planning against is a count."""
    status, out, err = prepared("--json", "report", "lead-times", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_closures_gather_into_bands(prepared: Run) -> None:
    """How much of the closing record is solid is a number, not a feeling."""
    status, out, err = prepared("--json", "report", "fixes", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0
    assert empty["totals"]["closed"] == 0


def test_the_scorecard_gathers_into_billable_bands(prepared: Run) -> None:
    """The owner asks whether the day is written down as it is worked, not who billed most."""
    status, out, err = prepared("--json", "report", "scorecard", "--by-band", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["bands"] == 0


def test_the_margins_gather_into_bands(prepared: Run) -> None:
    """A ranked list says which account to look at; the bands say how much of the book is losing."""
    status, out, err = prepared("--json", "report", "profitability", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["bands"] == 0

    status, out, err = prepared("--json", "report", "profitability", "--by-band")
    assert status == 0, err
    bands = json.loads(out)
    assert bands["totals"]["accounts"] == sum(row["accounts"] for row in bands["data"])


def test_the_open_orders_gather_under_the_supplier(prepared: Run, tmp_path: Path) -> None:
    """One supplier with four late orders is a call, not four entries in a list."""
    for code, name, lead in (("SUP-D", "Slow Co", "3"), ("SUP-E", "Steady Co", "10")):
        status, _, err = prepared(
            "purchase", "add-supplier", "--code", code, "--name", name, "--lead-days", lead
        )
        assert status == 0, err
    for sku, cost in (("SEAL-9", "4.00"), ("BELT-9", "9.00")):
        status, _, err = prepared(
            "stock",
            "add-part",
            "--sku",
            sku,
            "--name",
            sku.title(),
            "--category",
            "part",
            "--cost",
            cost,
            "--price",
            cost,
        )
        assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-D", "--number", "PO-11", "--line", "SEAL-9:5:4.00"
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-D", "--number", "PO-12", "--line", "BELT-9:2:9.00"
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-E", "--number", "PO-13", "--line", "SEAL-9:1:4.00"
    )
    assert status == 0, err
    for number, day in (("PO-11", "2026-03-01"), ("PO-12", "2026-03-01"), ("PO-13", "2026-03-09")):
        status, _, err = prepared("purchase", "send", number, "--on", day)
        assert status == 0, err

    status, out, err = prepared("--json", "report", "orders", "--on", "2026-03-10")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "orders", "--on", "2026-03-10", "--by-supplier")
    assert status == 0, err
    suppliers = json.loads(out)

    assert sum(row["orders"] for row in suppliers["data"]) == len(plain["data"])
    assert sum(row["value_cents"] for row in suppliers["data"]) == plain["totals"]["value_cents"]
    assert suppliers["data"][0]["supplier_code"] == "SUP-D"
    assert suppliers["data"][0]["late"] == 2

    sheet = tmp_path / "supplier-orders.csv"
    status, _, err = prepared("export", "open-orders", "--out", str(sheet), "--by-supplier")
    assert status == 0, err
    assert sheet.read_text(encoding="utf-8").splitlines()[0] == (
        "supplier_code,supplier_name,orders,late,worst_days_late,value_cents"
    )


def test_orders_says_what_is_late_and_what_it_is_worth(prepared: Run) -> None:
    """An order nobody chased is stock the work is waiting for."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-C", "--name", "Slow Co", "--lead-days", "3"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SEAL-1",
        "--name",
        "Seal",
        "--category",
        "seal",
        "--cost",
        "4.00",
        "--price",
        "7.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-C", "--number", "PO-7", "--line", "SEAL-1:5:4.00"
    )
    assert status == 0, err
    status, _, err = prepared("purchase", "send", "PO-7", "--on", "2026-03-01")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "orders", "--on", "2026-03-10")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["number"] == "PO-7"
    assert row["expected_on"] == "2026-03-04"
    assert row["days_late"] == 6
    assert row["value_cents"] == 2000
    assert payload["totals"]["late"] == 1
    assert payload["totals"]["value_cents"] == 2000

    status, out, err = prepared("--json", "report", "orders", "--on", "2026-03-02")
    assert status == 0, err
    assert json.loads(out)["totals"]["late"] == 0


def test_turnover_and_open_orders_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """A stock review and a chasing list both start as a file."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-D", "--name", "Fast Co", "--lead-days", "2"
    )
    assert status == 0, err
    prepared("stock", "add-location", "--code", "WH-E", "--name", "Store", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "CAP-1",
        "--name",
        "Cap",
        "--category",
        "cap",
        "--cost",
        "2.00",
        "--price",
        "4.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "CAP-1", "--location", "WH-E", "--quantity", "6"
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-D", "--number", "PO-4", "--line", "CAP-1:3:2.00"
    )
    assert status == 0, err

    turnover = tmp_path / "turnover.csv"
    status, _, err = prepared("export", "turnover", "--out", str(turnover), "--days", "30")
    assert status == 0, err
    assert "CAP-1" in turnover.read_text(encoding="utf-8")

    open_file = tmp_path / "open.csv"
    status, _out, err = prepared("export", "open-orders", "--out", str(open_file))
    assert status == 0, err
    assert "PO-4" in open_file.read_text(encoding="utf-8")


def test_aged_debt_can_be_read_one_account_at_a_time(prepared: Run) -> None:
    """The buckets answer "how late is the money", the accounts "who owes it"."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-09", "--name", "Aya Nabil")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-09",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-AG", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-AG", "--on", "2026-03-02")

    status, out, err = prepared("--json", "report", "aged", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["code"] == "ACME"
    assert row["owed_cents"] == payload["totals"]["owed_cents"]
    assert sum(row["buckets"].values()) == row["owed_cents"]
    assert payload["totals"]["customers"] == 1


def test_prices_say_which_parts_got_dearer(prepared: Run) -> None:
    """A supplier raises a price on the receipt, not in a letter."""
    prepared("stock", "add-location", "--code", "WH-P", "--name", "Store", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "PMP-1",
        "--name",
        "Pump",
        "--category",
        "pump",
        "--cost",
        "100.00",
        "--price",
        "150.00",
    )
    assert status == 0, err
    for day, cost in (("2026-03-01", "100.00"), ("2026-03-20", "125.00")):
        status, _, err = prepared(
            "stock",
            "receive",
            "--part",
            "PMP-1",
            "--location",
            "WH-P",
            "--quantity",
            "1",
            "--cost",
            cost,
            "--on",
            day,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "prices", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["first_cents"] == 10000
    assert row["last_cents"] == 12500
    assert row["change_cents"] == 2500
    assert row["change_bp"] == 2500
    assert payload["totals"]["dearer"] == 1

    status, out, err = prepared("--json", "report", "prices", "--days", "3650", "--dearer")
    assert status == 0, err
    assert len(json.loads(out)["data"]) == 1


def test_a_job_that_lost_money_is_named(prepared: Run) -> None:
    """The work was done, the parts went out, and nobody raised the invoice."""
    _reported_job(prepared)
    status, _, err = prepared(
        "stock", "add-location", "--code", "WH-L", "--name", "Store", "--kind", "warehouse"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "MTR-1",
        "--name",
        "Motor",
        "--category",
        "motor",
        "--cost",
        "90.00",
        "--price",
        "140.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "MTR-1", "--location", "WH-L", "--quantity", "2"
    )
    assert status == 0, err
    prepared("technician", "add", "--code", "T-10", "--name", "Sherif Adel")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-10",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    status, out, err = prepared(
        "--json",
        "stock",
        "reserve",
        "--work-order",
        "WO-1",
        "--part",
        "MTR-1",
        "--location",
        "WH-L",
        "--quantity",
        "1",
    )
    assert status == 0, err
    reservation = json.loads(out)["data"]
    reservation_id = reservation.get("id") or reservation.get("reservation_id")
    assert reservation_id, reservation
    status, _, err = prepared("stock", "issue", reservation_id)
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "motor replaced")

    status, out, err = prepared("--json", "report", "losses", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["jobs"] >= 1
    assert payload["totals"]["lost_cents"] > 0
    assert payload["data"][0]["code"] == "WO-1"
    assert payload["data"][0]["billed_cents"] == 0


def test_write_offs_say_what_went_missing_and_why(prepared: Run) -> None:
    """An adjustment is the book admitting the shelf and the record disagree."""
    prepared("stock", "add-location", "--code", "WH-W", "--name", "Store", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "BLT-1",
        "--name",
        "Belt",
        "--category",
        "belt",
        "--cost",
        "12.00",
        "--price",
        "18.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "BLT-1", "--location", "WH-W", "--quantity", "10"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "adjust",
        "--part",
        "BLT-1",
        "--location",
        "WH-W",
        "--quantity",
        "-3",
        "--note",
        "damaged in the van",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "write-offs", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"] == {
        "write_offs": 1,
        "units": 3,
        "cost_cents": 3600,
        "reasons": {"damaged in the van": 3600},
    }
    assert payload["data"][0]["reason"] == "damaged in the van"
    assert payload["data"][0]["cost_cents"] == 3600


def test_losses_and_write_offs_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """Both are money the manager has to explain, and both belong in a file."""
    prepared("stock", "add-location", "--code", "WH-X", "--name", "Store", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "FUS-1",
        "--name",
        "Fuse",
        "--category",
        "fuse",
        "--cost",
        "3.00",
        "--price",
        "6.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "FUS-1", "--location", "WH-X", "--quantity", "5"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "adjust",
        "--part",
        "FUS-1",
        "--location",
        "WH-X",
        "--quantity",
        "-1",
        "--note",
        "broken",
    )
    assert status == 0, err

    write_offs = tmp_path / "write-offs.csv"
    status, _, err = prepared("export", "write-offs", "--out", str(write_offs), "--days", "3650")
    assert status == 0, err
    assert "FUS-1" in write_offs.read_text(encoding="utf-8")

    losses = tmp_path / "losses.csv"
    status, _, err = prepared("export", "losses", "--out", str(losses), "--days", "3650")
    assert status == 0, err
    assert losses.read_text(encoding="utf-8").splitlines()[0].startswith("code,customer_code")


def test_retention_says_which_accounts_went_quiet(prepared: Run) -> None:
    """A customer who stopped buying is the quietest thing in the book."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-11", "--name", "Nour Amin")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-11",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-RT", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-RT", "--on", "2026-03-02")
    prepared("customer", "add", "--code", "NEWB", "--name", "Newcomer")

    status, out, err = prepared("--json", "report", "retention", "--until", "2026-04-01")
    assert status == 0, err
    payload = json.loads(out)
    by_code = {row["code"]: row for row in payload["data"]}
    assert by_code["ACME"]["last_invoice_on"] == "2026-03-02"
    assert by_code["ACME"]["days_since"] == 30
    assert by_code["ACME"]["state"] == "active"
    assert by_code["NEWB"]["last_invoice_on"] is None
    assert by_code["NEWB"]["state"] == "never"
    assert payload["totals"]["accounts"] == 2

    status, out, err = prepared("--json", "report", "retention", "--quiet", "--until", "2026-06-30")
    assert status == 0, err
    assert {row["code"] for row in json.loads(out)["data"]} == {"ACME", "NEWB"}

    status, out, err = prepared("--json", "report", "retention", "--until", "2026-09-30")
    assert status == 0, err
    by_code = {row["code"]: row for row in json.loads(out)["data"]}
    assert by_code["ACME"]["state"] == "dormant"


def test_the_state_totals_match_the_plain_report(prepared: Run) -> None:
    """Grouping must not lose or invent money: the states add up to the plain rows."""
    _reported_job(prepared)
    prepared("customer", "add", "--code", "NEWB", "--name", "Newcomer")
    prepared("customer", "add", "--code", "OLDER", "--name", "Older Timer")

    status, out, err = prepared("--json", "report", "retention", "--until", "2026-04-01")
    assert status == 0, err
    plain = json.loads(out)["data"]
    status, out, err = prepared(
        "--json", "report", "retention", "--by-state", "--until", "2026-04-01"
    )
    assert status == 0, err
    gathered = json.loads(out)["data"]

    assert sum(row["accounts"] for row in gathered) == len(plain)
    assert sum(row["billed_cents"] for row in gathered) == sum(row["billed_cents"] for row in plain)
    assert {row["state"] for row in gathered} == {row["state"] for row in plain}


def test_a_state_row_carries_the_quietest_account_in_it(prepared: Run) -> None:
    """The worst silence in a state is the number that decides whether to call."""
    _reported_job(prepared)
    prepared("customer", "add", "--code", "NEWB", "--name", "Newcomer")

    status, out, err = prepared(
        "--json", "report", "retention", "--by-state", "--until", "2026-04-01"
    )
    assert status == 0, err
    never = next(row for row in json.loads(out)["data"] if row["state"] == "never")
    assert never["quietest_days"] is None
    assert never["billed_cents"] == 0


def test_the_state_table_prints_a_summary(prepared: Run) -> None:
    """The table is the same numbers in a shape a manager reads down, with the count on top."""
    _reported_job(prepared)

    status, out, err = prepared("report", "retention", "--by-state", "--until", "2026-04-01")
    assert status == 0, err
    assert out.splitlines()[0].startswith("STATE")
    assert "accounts across" in out


def test_the_call_sheet_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """The retention rows go to a spreadsheet, and the states go out the same way."""
    _reported_job(prepared)
    prepared("customer", "add", "--code", "NEWB", "--name", "Newcomer")

    sheet = tmp_path / "retention.csv"
    status, _, err = prepared("export", "retention", "--out", str(sheet), "--until", "2026-04-01")
    assert status == 0, err
    header = sheet.read_text(encoding="utf-8").splitlines()[0]
    assert header == "code,name,last_invoice_on,days_since,billed_cents,state"
    assert "NEWB" in sheet.read_text(encoding="utf-8")

    states = tmp_path / "states.csv"
    status, _, err = prepared(
        "export", "retention", "--out", str(states), "--until", "2026-04-01", "--by-state"
    )
    assert status == 0, err
    lines = states.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "state,accounts,billed_cents,quietest_days"
    assert len(lines) == 2


def test_the_quiet_filter_carries_into_the_sheet(prepared: Run, tmp_path: Path) -> None:
    """A sheet of names worth a call should hold only those names."""
    _reported_job(prepared)

    sheet = tmp_path / "quiet.csv"
    status, _, err = prepared("export", "retention", "--out", str(sheet), "--until", "2026-06-30")
    assert status == 0, err
    assert "ACME" in sheet.read_text(encoding="utf-8")

    quiet = tmp_path / "quiet-only.csv"
    status, _, err = prepared(
        "export", "retention", "--out", str(quiet), "--until", "2026-06-30", "--quiet"
    )
    assert status == 0, err
    written = quiet.read_text(encoding="utf-8").splitlines()[1:]
    assert {line.rsplit(",", 1)[-1] for line in written} <= {"quiet", "dormant", "never"}


def test_a_closed_job_nobody_billed_is_named(prepared: Run) -> None:
    """The work is done and the customer has had it; only the bill is missing."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-12", "--name", "Amr Sabry")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-12",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")

    status, out, err = prepared("--json", "report", "unbilled", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert [row["code"] for row in payload["data"]] == ["WO-1"]
    assert payload["data"][0]["labour_value_cents"] == 17000
    assert payload["totals"]["jobs"] == 1
    assert payload["totals"]["at_stake_cents"] == 17000

    prepared("invoice", "workorder", "WO-1", "--number", "INV-UB", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-UB", "--on", "2026-03-02")
    status, out, err = prepared("--json", "report", "unbilled", "--days", "3650")
    assert status == 0, err
    assert json.loads(out)["data"] == []


def test_a_contract_period_that_was_never_billed_is_named(prepared: Run) -> None:
    """A period that came due and was never invoiced is money nobody asked for."""
    _reported_job(prepared)
    status, _, err = prepared(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-1",
        "--name",
        "Chiller",
        "--category",
        "chiller",
    )
    assert status == 0, err
    status, _, err = prepared(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-1",
        "--name",
        "Planned care",
        "--coverage",
        "parts_and_labour",
        "--cadence",
        "monthly",
        "--price",
        "300.00",
        "--labour-rate",
        "85.00",
        "--starts",
        "2026-01-01",
        "--ends",
        "2026-12-31",
    )
    assert status == 0, err
    status, _, err = prepared(
        "contract", "cover", "--customer", "ACME", "PM-1", "--site", "HQ", "--asset", "CH-1"
    )
    assert status == 0, err
    status, _, err = prepared("contract", "activate", "--customer", "ACME", "PM-1")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "gaps", "--on", "2026-04-15")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["code"] == "PM-1"
    assert row["due"] == 4
    assert row["billed"] == 0
    assert row["missing"] == 4
    assert row["oldest_missing"] == "2026-01-01"
    assert payload["totals"]["missing"] == 4


def test_unbilled_and_gaps_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """Both lists end up in a spreadsheet somebody works through."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-13", "--name", "Rami Fouad")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-13",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    prepared("workorder", "complete", "WO-1", "--note", "fan replaced")

    unbilled = tmp_path / "unbilled.csv"
    status, _, err = prepared("export", "unbilled", "--out", str(unbilled), "--days", "3650")
    assert status == 0, err
    assert "WO-1" in unbilled.read_text(encoding="utf-8")

    gaps = tmp_path / "gaps.csv"
    status, _, err = prepared("export", "gaps", "--out", str(gaps))
    assert status == 0, err
    assert gaps.read_text(encoding="utf-8").splitlines()[0].startswith("code,customer_code")


def test_cash_can_be_read_one_method_at_a_time(prepared: Run) -> None:
    """A bank statement is reconciled one way of paying at a time."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-14", "--name", "Laila Hosny")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-14",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-M", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-M", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-M", "--amount", "50.00", "--on", "2026-03-02", "--method", "cash"
    )
    prepared(
        "invoice", "pay", "INV-M", "--amount", "30.00", "--on", "2026-03-03", "--method", "card"
    )
    prepared(
        "invoice",
        "refund",
        "INV-M",
        "--amount",
        "10.00",
        "--on",
        "2026-03-04",
        "--method",
        "cash",
        "--reason",
        "overpaid",
    )

    status, out, err = prepared("--json", "report", "methods", "--months", "24")
    assert status == 0, err
    payload = json.loads(out)
    by_method = {row["method"]: row for row in payload["data"]}
    assert by_method["cash"]["in_cents"] == 5000
    assert by_method["cash"]["out_cents"] == 1000
    assert by_method["cash"]["net_cents"] == 4000
    assert by_method["card"]["net_cents"] == 3000
    assert payload["totals"]["in_cents"] == 8000
    assert payload["totals"]["net_cents"] == 7000


def test_the_money_in_can_be_read_by_month(prepared: Run, tmp_path: Path) -> None:
    """The list says who paid; the months say whether the money arriving is steady."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-17", "--name", "Omar Adel")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-17",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-PM", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-PM", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-PM", "--amount", "40.00", "--on", "2026-03-10", "--method", "cash"
    )
    prepared(
        "invoice", "pay", "INV-PM", "--amount", "20.00", "--on", "2026-04-02", "--method", "cash"
    )

    status, out, err = prepared("--json", "report", "payments", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "payments", "--days", "3650", "--by-month")
    assert status == 0, err
    months = json.loads(out)

    assert sum(row["amount_cents"] for row in months["data"]) == plain["totals"]["received_cents"]
    assert sum(row["payments"] for row in months["data"]) == len(plain["data"])
    assert [row["month"] for row in months["data"]] == ["2026-04", "2026-03"]
    assert months["data"][1]["average_cents"] == 4000

    sheet = tmp_path / "payment-months.csv"
    status, _, err = prepared("export", "payments", "--out", str(sheet), "--by-month")
    assert status == 0, err
    assert sheet.read_text(encoding="utf-8").splitlines()[0] == (
        "month,payments,amount_cents,average_cents"
    )


def test_the_refunds_can_be_read_by_the_way_the_money_left(prepared: Run, tmp_path: Path) -> None:
    """A card refund and a cash refund are the same loss and a different morning's work."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-16", "--name", "Nadia Kamal")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-16",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-RM", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-RM", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-RM", "--amount", "60.00", "--on", "2026-03-03", "--method", "cash"
    )
    for amount, method in (("10.00", "cash"), ("5.00", "cash"), ("4.00", "card")):
        prepared(
            "invoice",
            "refund",
            "INV-RM",
            "--amount",
            amount,
            "--on",
            "2026-03-05",
            "--method",
            method,
            "--reason",
            "overpaid",
        )

    status, out, err = prepared("--json", "report", "refunds", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "refunds", "--days", "3650", "--by-method")
    assert status == 0, err
    ways = json.loads(out)

    assert sum(row["amount_cents"] for row in ways["data"]) == plain["totals"]["refunded_cents"]
    assert sum(row["refunds"] for row in ways["data"]) == len(plain["data"])
    by_method = {row["method"]: row for row in ways["data"]}
    assert by_method["cash"]["amount_cents"] == 1500
    assert by_method["cash"]["share_bp"] == 7895
    assert by_method["card"]["share_bp"] == 2105

    sheet = tmp_path / "refund-methods.csv"
    status, _, err = prepared("export", "refunds", "--out", str(sheet), "--by-method")
    assert status == 0, err
    assert sheet.read_text(encoding="utf-8").splitlines()[0] == (
        "method,refunds,amount_cents,share_bp"
    )


def test_credits_and_refunds_can_be_read_by_reason(prepared: Run) -> None:
    """A month of goodwill is a number somebody has to explain, per reason."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-15", "--name", "Hala Mansour")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-15",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-RS", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-RS", "--on", "2026-03-02")
    for number, amount in (("CN-1", "10.00"), ("CN-2", "5.00")):
        prepared(
            "invoice",
            "credit",
            "INV-RS",
            "--credit-number",
            number,
            "--amount",
            amount,
            "--reason",
            "goodwill",
            "--issued",
            "2026-03-03",
        )
    prepared(
        "invoice", "pay", "INV-RS", "--amount", "40.00", "--on", "2026-03-04", "--method", "cash"
    )
    for amount in ("5.00", "3.00"):
        prepared(
            "invoice",
            "refund",
            "INV-RS",
            "--amount",
            amount,
            "--on",
            "2026-03-05",
            "--method",
            "cash",
            "--reason",
            "overpaid",
        )

    status, out, err = prepared("--json", "report", "credits", "--by-reason")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == [
        {"reason": "goodwill", "count": 2, "amount_cents": 1500, "tax_cents": 239}
    ]
    assert payload["totals"]["notes"] == 2
    assert payload["totals"]["amount_cents"] == 1500

    status, out, err = prepared("--json", "report", "refunds", "--by-reason")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == [
        {"reason": "overpaid", "count": 2, "amount_cents": 800, "tax_cents": 0}
    ]
    assert payload["totals"]["notes"] == 2


def test_lead_times_say_which_suppliers_are_slow(prepared: Run) -> None:
    """A lead time is a promise, and the receipt says whether it was kept."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-L", "--name", "Slow Co", "--lead-days", "3"
    )
    assert status == 0, err
    prepared("stock", "add-location", "--code", "WH-Z", "--name", "Store", "--kind", "warehouse")
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "GSK-1",
        "--name",
        "Gasket",
        "--category",
        "gasket",
        "--cost",
        "5.00",
        "--price",
        "9.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-L", "--number", "PO-L", "--line", "GSK-1:2:5.00"
    )
    assert status == 0, err
    status, _, err = prepared("purchase", "send", "PO-L", "--on", "2026-03-01")
    assert status == 0, err
    status, _, err = prepared("purchase", "receive", "PO-L", "--location", "WH-Z")
    assert status == 0, err
    prepared(
        "stock",
        "add-part",
        "--sku",
        "GSK-2",
        "--name",
        "Gasket big",
        "--category",
        "gasket",
        "--cost",
        "6.00",
        "--price",
        "10.00",
    )
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-L", "--number", "PO-M", "--line", "GSK-2:1:6.00"
    )
    assert status == 0, err
    status, _, err = prepared("purchase", "send", "PO-M", "--on", "2026-03-05")
    assert status == 0, err
    status, _, err = prepared("purchase", "receive", "PO-M", "--location", "WH-Z")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "lead-times", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["code"] == "SUP-L"
    assert row["promised_days"] == 3
    assert row["orders"] == 2
    assert row["average_days"] >= 1
    assert row["over_days"] == row["average_days"] - 3
    assert payload["totals"]["orders"] == 2


def test_the_outlook_says_what_is_due_in_and_out(prepared: Run) -> None:
    """Money already promised in both directions is the only honest forecast."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-16", "--name", "Yara Sobhy")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-16",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    prepared("workorder", "complete", "WO-1", "--note", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-OL", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-OL", "--on", _today())

    status, out, err = prepared("--json", "report", "outlook", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    inside = [row for row in payload["data"] if row["kind"] == "in"]
    assert [row["reference"] for row in inside] == ["INV-OL"]
    assert payload["totals"]["in_cents"] == inside[0]["amount_cents"]
    assert (
        payload["totals"]["net_cents"]
        == payload["totals"]["in_cents"] - payload["totals"]["out_cents"]
    )

    status, out, err = prepared("--json", "report", "outlook", "--days", "1")
    assert status == 0, err
    assert json.loads(out)["totals"]["in_cents"] == 0


def test_outlook_and_lead_times_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """Both are working lists somebody takes into a meeting."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-17", "--name", "Dina Fahmy")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-17",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "85.00",
    )
    prepared("workorder", "complete", "WO-1", "--note", "fan replaced")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-OX", "--tax-rate", "19")
    prepared("invoice", "issue", "INV-OX", "--on", _today())

    outlook_file = tmp_path / "outlook.csv"
    status, _, err = prepared("export", "outlook", "--out", str(outlook_file), "--days", "3650")
    assert status == 0, err
    assert "INV-OX" in outlook_file.read_text(encoding="utf-8")

    lead = tmp_path / "lead.csv"
    status, _, err = prepared("export", "lead-times", "--out", str(lead), "--days", "3650")
    assert status == 0, err
    assert lead.read_text(encoding="utf-8").splitlines()[0].startswith("code,name,promised_days")


def test_a_part_sold_below_cost_is_named(prepared: Run) -> None:
    """A price set against last year's cost is a loss on every unit sold."""
    for sku, cost, price, allowance in (
        ("LOSS-1", "20.00", "15.00", ["--allow-below-cost"]),
        ("THIN-1", "10.00", "10.50", []),
        ("OK-1", "10.00", "20.00", []),
    ):
        status, _, err = prepared(
            "stock",
            "add-part",
            "--sku",
            sku,
            "--name",
            sku,
            "--category",
            "part",
            "--cost",
            cost,
            "--price",
            price,
            *allowance,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "price-list")
    assert status == 0, err
    payload = json.loads(out)
    by_sku = {row["sku"]: row for row in payload["data"]}
    assert by_sku["LOSS-1"]["margin_cents"] == -500
    assert by_sku["LOSS-1"]["margin_bp"] == -3333
    assert payload["data"][0]["sku"] == "LOSS-1"
    assert payload["totals"] == {"parts": 3, "below_cost": 1, "thin": 1}

    status, out, err = prepared("--json", "report", "price-list", "--thin")
    assert status == 0, err
    assert {row["sku"] for row in json.loads(out)["data"]} == {"LOSS-1", "THIN-1"}


def test_the_missing_bills_gather_by_customer(prepared: Run) -> None:
    """One job missing its bill is a slip; six for one customer is a habit.

    Gathered by customer, a list sorted by date turns into the question the
    manager actually asks: whose account has stopped being invoiced.
    """
    prepared("customer", "add", "--code", "BORE", "--name", "Borealis")
    prepared(
        "site",
        "add",
        "--customer",
        "BORE",
        "--code",
        "YARD",
        "--name",
        "Yard",
        "--timezone",
        "Europe/Berlin",
    )
    for technician, name in (
        ("T-14", "Nadia Kamal"),
        ("T-15", "Ali Rashad"),
        ("T-16", "Mona Adel"),
    ):
        prepared("technician", "add", "--code", technician, "--name", name)
    for code, customer, site, minutes, technician in (
        ("WO-1", "ACME", "HQ", 120, "T-14"),
        ("WO-2", "BORE", "YARD", 180, "T-15"),
        ("WO-3", "BORE", "YARD", 60, "T-16"),
    ):
        status, _, err = prepared(
            "workorder",
            "open",
            "--customer",
            customer,
            "--site",
            site,
            "--code",
            code,
            "--kind",
            "corrective",
            "--priority",
            "high",
            "--summary",
            "Pump seal",
            "--reported",
            "2026-03-02T09:00:00Z",
        )
        assert status == 0, err
        st, _, e = prepared("workorder", "start", code)
        assert st == 0, e
        st, _, e = prepared(
            "workorder",
            "hours",
            code,
            "--technician",
            technician,
            "--from",
            "2026-03-02T09:00:00Z",
            "--to",
            f"2026-03-02T{9 + minutes // 60:02d}:{minutes % 60:02d}:00Z",
            "--rate",
            "85.00",
        )
        assert st == 0, e
        st, _, e = prepared("workorder", "complete", code, "--note", "seal replaced")
        assert st == 0, e

    status, out, err = prepared("--json", "report", "unbilled", "--days", "3650", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]
    assert [row["customer_code"] for row in rows] == ["BORE", "ACME"]
    assert rows[0]["jobs"] == 2
    assert rows[0]["at_stake_cents"] == 4 * 85 * 100
    assert rows[0]["oldest_closed_on"] == rows[1]["oldest_closed_on"]
    assert rows[1]["at_stake_cents"] == 2 * 85 * 100
    assert payload["totals"]["customers"] == 2
    assert payload["totals"]["jobs"] == 3
    assert payload["totals"]["at_stake_cents"] == 6 * 85 * 100


def test_the_buying_list_says_how_much_and_what_it_costs(prepared: Run) -> None:
    """A part under its point is a line with a quantity and a price, not a warning."""
    prepared("purchase", "add-supplier", "--code", "SUP-9", "--name", "Nine Ltd")
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    for sku, cost, point in (("LOW-1", "10.00", "5"), ("FULL-1", "10.00", "5")):
        status, _, err = prepared(
            "stock",
            "add-part",
            "--sku",
            sku,
            "--name",
            sku,
            "--category",
            "part",
            "--cost",
            cost,
            "--price",
            "20.00",
            "--reorder-point",
            point,
        )
        assert status == 0, err
    prepared("stock", "receive", "--part", "LOW-1", "--location", "WH", "--quantity", "2")
    prepared("stock", "receive", "--part", "FULL-1", "--location", "WH", "--quantity", "40")
    prepared("purchase", "set-supplier", "LOW-1", "--supplier", "SUP-9")
    prepared("purchase", "set-supplier", "FULL-1", "--supplier", "SUP-9")

    status, out, err = prepared("--json", "report", "reorder")
    assert status == 0, err
    payload = json.loads(out)
    assert [row["sku"] for row in payload["data"]] == ["LOW-1"]
    line = payload["data"][0]
    assert line["supplier_code"] == "SUP-9"
    assert line["on_hand"] == 2
    assert line["suggested"] == 3
    assert line["value_cents"] == 3000
    assert payload["totals"]["lines"] == 1
    assert payload["totals"]["below_point"] == 1
    assert payload["totals"]["value_cents"] == 3000

    status, out, err = prepared("--json", "report", "reorder", "--by-supplier")
    assert status == 0, err
    orders = json.loads(out)["data"]
    assert [order["supplier_code"] for order in orders] == ["SUP-9"]
    assert orders[0]["lines"] == 1
    assert orders[0]["value_cents"] == 3000


def test_a_part_that_needs_buying_with_nobody_to_buy_from_is_named(prepared: Run) -> None:
    """The list cannot order from nobody, so it says which parts are stuck."""
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "ORPH-1",
        "--name",
        "Orphan",
        "--category",
        "part",
        "--cost",
        "5.00",
        "--price",
        "9.00",
        "--reorder-point",
        "4",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "reorder")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["unsupplied"] == 1

    status, out, err = prepared("report", "reorder")
    assert status == 0, err
    assert "ORPH-1" in out


def test_the_buying_list_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """A buyer sends the list to a supplier, so it has to leave the terminal."""
    prepared("purchase", "add-supplier", "--code", "SUP-8", "--name", "Eight Ltd")
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "LOW-8",
        "--name",
        "Low",
        "--category",
        "part",
        "--cost",
        "4.00",
        "--price",
        "8.00",
        "--reorder-point",
        "3",
    )
    prepared("stock", "receive", "--part", "LOW-8", "--location", "WH", "--quantity", "1")
    prepared("purchase", "set-supplier", "LOW-8", "--supplier", "SUP-8")

    target = tmp_path / "reorder.csv"
    status, out, err = prepared("export", "reorder", "--out", str(target))
    assert status == 0, err
    lines = target.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("sku,name,supplier_code,lead_days")
    assert lines[1].startswith("LOW-8,")
    assert "worth" in out


def test_the_scorecard_joins_hours_to_closed_work(prepared: Run) -> None:
    """The hours and the closing record on one line, because they decide together."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-21", "--name", "Hoda Amin")
    prepared("technician", "add", "--code", "T-22", "--name", "Bassem Nour")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-21",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T12:00:00Z",
        "--rate",
        "80.00",
    )
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-22",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "80.00",
        "--unbillable",
    )
    prepared("workorder", "complete", "WO-1", "--note", "belt replaced")

    status, out, err = prepared("--json", "report", "scorecard", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    by_code = {row["code"]: row for row in payload["data"]}
    assert by_code["T-21"]["minutes"] == 180
    assert by_code["T-21"]["billable_minutes"] == 180
    assert by_code["T-21"]["billable_bp"] == 10000
    assert by_code["T-21"]["value_cents"] == 24000
    assert by_code["T-21"]["per_hour_cents"] == 8000
    assert by_code["T-22"]["billable_bp"] == 0
    assert by_code["T-22"]["per_hour_cents"] == 8000
    assert by_code["T-21"]["closed"] == 1
    assert by_code["T-21"]["stuck_bp"] == 10000
    assert payload["totals"]["technicians"] == 2
    assert payload["totals"]["minutes"] == 240
    assert payload["totals"]["billable_minutes"] == 180
    assert payload["totals"]["billable_bp"] == 7500
    assert payload["totals"]["closures"] == 2


def test_the_scorecard_and_the_price_list_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """Both pages are read in a spreadsheet, so both leave the terminal."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-31", "--name", "Yara Saad")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-31",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "70.00",
    )
    prepared("workorder", "complete", "WO-1", "--note", "done")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "PL-1",
        "--name",
        "Seal",
        "--category",
        "part",
        "--cost",
        "5.00",
        "--price",
        "9.00",
    )

    card = tmp_path / "scorecard.csv"
    status, _, err = prepared("export", "scorecard", "--out", str(card), "--days", "3650")
    assert status == 0, err
    rows = card.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("code,name,closed,reopened,visits")
    assert rows[1].startswith("T-31,")
    assert "14000" in rows[1]

    prices = tmp_path / "price-list.csv"
    status, _, err = prepared("export", "price-list", "--out", str(prices))
    assert status == 0, err
    lines = prices.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("sku,name,cost_cents,price_cents")
    assert lines[1].startswith("PL-1,")


def test_each_customer_says_yes_or_no_to_the_work_we_priced(prepared: Run) -> None:
    """A book-wide count hides the customer who declines nine quotes in ten."""
    prepared("customer", "add", "--code", "KEEP", "--name", "Keeper Ltd")
    prepared(
        "site", "add", "--customer", "KEEP", "--code", "DEP", "--name", "Depot", "--timezone", "UTC"
    )
    for number, customer, site, price in (
        ("Q-1", "ACME", "HQ", "100.00"),
        ("Q-2", "ACME", "HQ", "50.00"),
        ("Q-3", "KEEP", "DEP", "400.00"),
    ):
        status, _, err = prepared(
            "quote",
            "raise",
            "--customer",
            customer,
            "--site",
            site,
            "--number",
            number,
            "--line",
            f"labour:Callout:1:{price}",
        )
        assert status == 0, err
    prepared("quote", "send", "Q-1")
    prepared("quote", "accept", "Q-1", "--work-order", "WO-91")
    prepared("quote", "send", "Q-2")
    prepared("quote", "decline", "Q-2", "--reason", "too dear")
    prepared("quote", "send", "Q-3")

    status, out, err = prepared("--json", "report", "quote-win", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    by_code = {row["customer_code"]: row for row in payload["data"]}
    assert by_code["ACME"]["won"] == 1
    assert by_code["ACME"]["lost"] == 1
    assert by_code["ACME"]["won_cents"] == 10000
    assert by_code["ACME"]["lost_cents"] == 5000
    assert by_code["ACME"]["won_bp"] == 6667
    assert by_code["KEEP"]["open"] == 1
    assert by_code["KEEP"]["open_cents"] == 40000
    assert by_code["KEEP"]["won_bp"] == 0
    assert payload["totals"]["won_cents"] == 10000
    assert payload["totals"]["lost_cents"] == 5000
    assert payload["totals"]["open_cents"] == 40000
    assert payload["totals"]["won_bp"] == 6667


def test_the_quote_record_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """A sales manager reads the per-customer record in a spreadsheet."""
    status, _, err = prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-9",
        "--line",
        "labour:Callout:1:120.00",
    )
    assert status == 0, err
    prepared("quote", "send", "Q-9")
    prepared("quote", "accept", "Q-9", "--work-order", "WO-93")

    target = tmp_path / "quote-win.csv"
    status, _, err = prepared("export", "quote-win", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("customer_code,won,lost,open")
    assert rows[1].startswith("ACME,1,0,0,12000,")


def test_each_part_says_when_its_shelf_runs_out(prepared: Run) -> None:
    """Days of cover is a rate; the buyer needs the day the shelf is empty."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    for sku, cost in (("FAST-1", "2.00"), ("SLOW-1", "2.00"), ("DEAD-1", "2.00")):
        status, _, err = prepared(
            "stock",
            "add-part",
            "--sku",
            sku,
            "--name",
            sku,
            "--category",
            "part",
            "--cost",
            cost,
            "--price",
            "5.00",
        )
        assert status == 0, err
    prepared("stock", "receive", "--part", "DEAD-1", "--location", "WH", "--quantity", "50")
    _reported_job(prepared)
    prepared("stock", "receive", "--part", "FAST-1", "--location", "WH", "--quantity", "12")
    prepared("stock", "receive", "--part", "SLOW-1", "--location", "WH", "--quantity", "202")
    for sku, quantity in (("FAST-1", 10), ("SLOW-1", 2)):
        status, out, err = prepared(
            "--json",
            "stock",
            "reserve",
            "--work-order",
            "WO-1",
            "--part",
            sku,
            "--location",
            "WH",
            "--quantity",
            str(quantity),
        )
        assert status == 0, err
        reservation = json.loads(out)["data"]["id"]
        status, _, err = prepared("stock", "issue", reservation)
        assert status == 0, err

    status, out, err = prepared("--json", "report", "cover", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert [row["sku"] for row in payload["data"]] == ["FAST-1", "SLOW-1"]
    assert payload["data"][0]["issued"] == 10
    assert payload["data"][0]["on_hand"] == 2
    assert payload["data"][0]["runs_out_on"] < payload["data"][1]["runs_out_on"]
    assert payload["totals"]["parts"] == 2
    assert payload["totals"]["soon_days"] == 30
    assert payload["data"][0]["cover_days"] < payload["data"][1]["cover_days"]


def test_when_parts_run_out_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """A buyer sends the run-out list to whoever raises the orders."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FAST-9",
        "--name",
        "Fast",
        "--category",
        "part",
        "--cost",
        "3.00",
        "--price",
        "6.00",
    )
    prepared("stock", "receive", "--part", "FAST-9", "--location", "WH", "--quantity", "5")
    _reported_job(prepared)
    status, out, err = prepared(
        "--json",
        "stock",
        "reserve",
        "--work-order",
        "WO-1",
        "--part",
        "FAST-9",
        "--location",
        "WH",
        "--quantity",
        "4",
    )
    assert status == 0, err
    prepared("stock", "issue", json.loads(out)["data"]["id"])

    target = tmp_path / "cover.csv"
    status, out, err = prepared("export", "cover", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("sku,name,on_hand,issued,cover_days")
    assert rows[1].startswith("FAST-9,")
    assert "running out" in out


def test_each_kind_of_job_says_what_it_left(prepared: Run, tmp_path: Path) -> None:
    """A callout and an inspection are not the same business."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-51", "--name", "Dalia Fahmy")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-51",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "80.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fixed")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-MIX", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-MIX", "--on", "2026-03-02")

    status, out, err = prepared("--json", "report", "job-mix", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert len(payload["data"]) == 1
    line = payload["data"][0]
    assert line["kind"] == "corrective"
    assert line["priority"] == "high"
    assert line["jobs"] == 1
    assert line["labour_value_cents"] == 16000
    assert line["billed_cents"] == 16000
    assert line["margin_cents"] == 0
    assert payload["totals"]["jobs"] == 1
    assert payload["totals"]["margin_cents"] == 0

    target = tmp_path / "job-mix.csv"
    status, _, err = prepared("export", "job-mix", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("kind,priority,jobs,parts_cost_cents")
    assert rows[1].startswith("corrective,high,1,")


def test_a_covered_machine_nobody_visited_is_named(prepared: Run, tmp_path: Path) -> None:
    """A machine the contract pays for and nobody opened is the quiet risk."""
    status, out, err = prepared("--json", "asset", "list", "--customer", "ACME", "--site", "HQ")
    assert status == 0, err
    asset_id = json.loads(out)["data"][0]["id"]
    status, out, err = prepared(
        "--json",
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "C-1",
        "--name",
        "Cover",
        "--coverage",
        "labour_only",
        "--cadence",
        "monthly",
        "--price",
        "200.00",
        "--labour-rate",
        "70.00",
        "--starts",
        "2026-01-01",
        "--ends",
        "2027-01-01",
    )
    assert status == 0, err
    contract_id = json.loads(out)["data"]["id"]
    status, _, err = prepared(
        "contract", "cover", "C-1", "--customer", "ACME", "--site", "HQ", "--asset", asset_id
    )
    assert status == 0, err
    status, _, err = prepared("contract", "activate", "C-1", "--customer", "ACME")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "contract-cover", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["assets"] == 1
    assert payload["totals"]["visited"] == 0
    assert payload["totals"]["unvisited"] == 1
    assert payload["totals"]["reached_bp"] == 0
    assert payload["data"][0]["contract_code"] == "C-1"
    assert payload["data"][0]["assets"] == 1
    assert contract_id

    target = tmp_path / "contract-cover.csv"
    status, _, err = prepared("export", "contract-cover", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("contract_code,customer_code,asset_code")
    assert rows[1].startswith("C-1,ACME,CH-01")


def test_an_open_quote_says_how_long_it_has_waited(prepared: Run, tmp_path: Path) -> None:
    """A quote that sat for months is not a maybe, it is a decision nobody made."""
    for number, price in (("Q-31", "80.00"), ("Q-32", "40.00")):
        status, _, err = prepared(
            "quote",
            "raise",
            "--customer",
            "ACME",
            "--site",
            "HQ",
            "--number",
            number,
            "--line",
            f"labour:Callout:1:{price}",
        )
        assert status == 0, err
    prepared("quote", "send", "Q-31")

    status, out, err = prepared("--json", "report", "quote-age")
    assert status == 0, err
    payload = json.loads(out)
    numbers = [row["number"] for row in payload["data"]]
    assert numbers == ["Q-31", "Q-32"]
    assert payload["data"][0]["status"] == "sent"
    assert payload["totals"]["quotes"] == 2
    assert payload["totals"]["amount_cents"] == 12000
    assert payload["totals"]["stale"] == 0

    status, out, err = prepared("--json", "report", "quote-age", "--stale", "0")
    assert status == 0, err
    assert json.loads(out)["totals"]["stale"] == 0

    target = tmp_path / "quote-age.csv"
    status, _, err = prepared("export", "quote-age", "--out", str(target))
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("number,customer_code,status,raised_on")
    assert len(rows) == 3


def test_the_days_each_technician_worked_are_counted(prepared: Run, tmp_path: Path) -> None:
    """A person cannot be on site more days than the month holds, so the days are counted."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-61", "--name", "Rami Sobhy")
    prepared("workorder", "start", "WO-1")
    for day in ("2026-03-02", "2026-03-03"):
        status, _, err = prepared(
            "workorder",
            "hours",
            "WO-1",
            "--technician",
            "T-61",
            "--from",
            f"{day}T09:00:00Z",
            "--to",
            f"{day}T11:00:00Z",
            "--rate",
            "75.00",
        )
        assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "done")

    status, out, err = prepared("--json", "report", "technician-days", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["code"] == "T-61"
    assert row["days"] == 2
    assert row["visits"] == 2
    assert row["minutes"] == 240
    assert row["minutes_per_day"] == 120
    assert payload["totals"]["worked_days"] == 2
    assert payload["totals"]["busiest_days"] == 2

    target = tmp_path / "days.csv"
    status, _, err = prepared("export", "technician-days", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("code,name,days,visits")
    assert rows[1].startswith("T-61,")


def test_a_supplier_is_scored_on_money_and_days(prepared: Run, tmp_path: Path) -> None:
    """Cheap and late costs more in cover than dearer and on time, and one page says so."""
    prepared("purchase", "add-supplier", "--code", "SUP-7", "--name", "Seven Ltd")
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "SC-1",
        "--name",
        "Seal",
        "--category",
        "part",
        "--cost",
        "10.00",
        "--price",
        "20.00",
    )
    prepared(
        "purchase", "raise", "--number", "PO-1", "--supplier", "SUP-7", "--line", "SC-1:4:10.00"
    )
    prepared("purchase", "send", "PO-1")
    status, _, err = prepared("purchase", "receive", "PO-1", "--location", "WH")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "supplier-score", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["code"] == "SUP-7"
    assert row["orders"] == 1
    assert row["ordered_cents"] == 4000
    assert row["arrived"] == 1
    assert row["on_time"] == 1
    assert row["on_time_bp"] == 10000
    assert payload["totals"]["arrived"] == 1
    assert payload["totals"]["on_time_bp"] == 10000

    target = tmp_path / "supplier-score.csv"
    status, _, err = prepared("export", "supplier-score", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("code,name,orders,ordered_cents")
    assert rows[1].startswith("SUP-7,")


def test_a_jobs_money_is_shared_across_the_people_who_did_it(prepared: Run, tmp_path: Path) -> None:
    """Billed money belongs to the job, so it is shared by the hours booked on it."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-71", "--name", "Samer Adly")
    prepared("technician", "add", "--code", "T-72", "--name", "Laila Hosny")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-71",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T12:00:00Z",
        "--rate",
        "80.00",
    )
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-72",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "80.00",
    )
    complete_on(prepared, "2026-03-02", "WO-1", "fixed")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-JM", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-JM", "--on", "2026-03-02")

    status, out, err = prepared(
        "--json", "report", "job-margin", "--by-technician", "--days", "3650"
    )
    assert status == 0, err
    payload = json.loads(out)
    by_code = {row["code"]: row for row in payload["data"]}
    assert by_code["T-71"]["minutes"] == 180
    assert by_code["T-72"]["minutes"] == 60
    assert by_code["T-71"]["billed_cents"] == 24000
    assert by_code["T-72"]["billed_cents"] == 8000
    assert by_code["T-71"]["margin_cents"] == 0
    assert payload["totals"]["billed_cents"] == 32000
    assert payload["totals"]["margin_bp"] == 0

    target = tmp_path / "job-margin.csv"
    status, _, err = prepared("export", "job-margin", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("code,name,jobs,minutes")
    assert rows[1].startswith("T-71,")


def test_each_family_of_parts_says_how_often_it_turns(prepared: Run, tmp_path: Path) -> None:
    """Turns puts what the work consumed against what sat still, per family."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    for sku, category in (("FAM-1", "filters"), ("FAM-2", "filters"), ("FAM-3", "belts")):
        status, _, err = prepared(
            "stock",
            "add-part",
            "--sku",
            sku,
            "--name",
            sku,
            "--category",
            category,
            "--cost",
            "10.00",
            "--price",
            "20.00",
        )
        assert status == 0, err
        prepared("stock", "receive", "--part", sku, "--location", "WH", "--quantity", "10")
    _reported_job(prepared)
    for sku, quantity in (("FAM-1", 4), ("FAM-3", 2)):
        status, out, err = prepared(
            "--json",
            "stock",
            "reserve",
            "--work-order",
            "WO-1",
            "--part",
            sku,
            "--location",
            "WH",
            "--quantity",
            str(quantity),
        )
        assert status == 0, err
        prepared("stock", "issue", json.loads(out)["data"]["id"])

    status, out, err = prepared("--json", "report", "stock-turn", "--days", "365")
    assert status == 0, err
    payload = json.loads(out)
    by_category = {row["category"]: row for row in payload["data"]}
    assert by_category["filters"]["parts"] == 2
    assert by_category["filters"]["moved"] == 1
    assert by_category["filters"]["dead"] == 1
    assert by_category["filters"]["issued_cents"] == 4000
    assert by_category["belts"]["issued_cents"] == 2000
    assert by_category["filters"]["turns_bp"] > 0
    assert payload["totals"]["issued_cents"] == 6000

    target = tmp_path / "stock-turn.csv"
    status, _, err = prepared("export", "stock-turn", "--out", str(target), "--days", "365")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("category,parts,moved,dead")
    assert len(rows) == 3


def test_what_the_check_found_can_be_written_out(prepared: Run, tmp_path: Path) -> None:
    """A findings list is worked through away from a terminal, so it leaves as a file."""
    prepared(
        "stock",
        "add-part",
        "--sku",
        "ORPH-2",
        "--name",
        "Orphan",
        "--category",
        "part",
        "--cost",
        "5.00",
        "--price",
        "9.00",
        "--reorder-point",
        "4",
    )

    target = tmp_path / "check.csv"
    status, out, err = prepared("export", "check", "--out", str(target))
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0] == "rule,reference,detail"
    assert any(row.startswith("part below its reorder point") for row in rows[1:])
    assert "findings" in out


def test_time_given_away_is_priced(prepared: Run, tmp_path: Path) -> None:
    """Ten hours given away is a number of pounds, not a percentage."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-81", "--name", "Hany Lutfi")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-81",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "90.00",
    )
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-81",
        "--from",
        "2026-03-03T09:00:00Z",
        "--to",
        "2026-03-03T10:00:00Z",
        "--rate",
        "90.00",
        "--unbillable",
    )
    prepared("workorder", "complete", "WO-1", "--note", "done")

    status, out, err = prepared("--json", "report", "given-away", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["code"] == "T-81"
    assert row["minutes"] == 180
    assert row["given_minutes"] == 60
    assert row["given_cents"] == 9000
    assert row["share_bp"] == 3333
    assert payload["totals"]["given_cents"] == 9000

    target = tmp_path / "given-away.csv"
    status, _, err = prepared("export", "given-away", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("code,name,visits,minutes")
    assert rows[1].startswith("T-81,")


def test_the_parts_on_a_job_are_priced_against_its_bill(prepared: Run, tmp_path: Path) -> None:
    """A job whose parts are most of the bill earns less than its margin suggests."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "PPJ-1",
        "--name",
        "Compressor",
        "--category",
        "part",
        "--cost",
        "100.00",
        "--price",
        "150.00",
    )
    prepared("stock", "receive", "--part", "PPJ-1", "--location", "WH", "--quantity", "2")
    _reported_job(prepared)
    status, _, err = prepared("workorder", "start", "WO-1")
    assert status == 0, err
    status, out, err = prepared(
        "--json",
        "stock",
        "reserve",
        "--work-order",
        "WO-1",
        "--part",
        "PPJ-1",
        "--location",
        "WH",
        "--quantity",
        "1",
    )
    assert status == 0, err
    status, _, err = prepared("stock", "issue", json.loads(out)["data"]["id"])
    assert status == 0, err
    status, _, err = prepared("workorder", "complete", "WO-1", "--note", "compressor replaced")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "parts-per-job", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["code"] == "WO-1"
    assert row["parts_cost_cents"] == 10000
    assert row["parts_charged_cents"] == 0
    assert row["markup_bp"] == -10000
    assert payload["totals"]["jobs"] == 1
    assert payload["totals"]["parts_cost_cents"] == 10000

    target = tmp_path / "parts-per-job.csv"
    status, _, err = prepared("export", "parts-per-job", "--out", str(target), "--days", "3650")
    assert status == 0, err
    rows = target.read_text(encoding="utf-8").splitlines()
    assert rows[0].startswith("code,customer_code,closed_on,parts_cost_cents")
    assert rows[1].startswith("WO-1,")


def test_the_losses_gather_under_the_account(prepared: Run) -> None:
    """One loss is a mistake; the same account losing twice is a price that does not fit."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-95", "--name", "Nabil Shawky")
    prepared("workorder", "start", "WO-1")
    prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-95",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "40.00",
    )
    prepared("workorder", "complete", "WO-1", "--note", "done")
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "LOSS-9",
        "--name",
        "Motor",
        "--category",
        "part",
        "--cost",
        "300.00",
        "--price",
        "400.00",
    )
    prepared("stock", "receive", "--part", "LOSS-9", "--location", "WH", "--quantity", "1")

    status, out, err = prepared("--json", "report", "losses", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "losses", "--by-customer", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["customers"] == len({row["customer_code"] for row in plain["data"]})
    assert payload["totals"]["lost_cents"] == plain["totals"]["lost_cents"]
    for row in payload["data"]:
        assert set(row) == {
            "customer_code",
            "jobs",
            "billed_cents",
            "parts_cost_cents",
            "loss_cents",
        }


def test_the_late_money_gathers_by_account(prepared: Run) -> None:
    """A credit controller works from invoices; a manager asks who is not paying."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-97", "--name", "Sahar Zaki")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-97",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    complete_on(prepared, "2026-03-02", "WO-1", "done")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-LATE", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-LATE", "--on", "2026-03-02")

    status, out, err = prepared("--json", "report", "overdue", "--until", "2026-06-01")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared(
        "--json", "report", "overdue", "--by-customer", "--until", "2026-06-01"
    )
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["invoices"] == len(plain["data"])
    assert payload["totals"]["outstanding_cents"] == plain["totals"]["outstanding_cents"]
    assert payload["totals"]["customers"] == 1
    row = payload["data"][0]
    assert row["customer_code"] == "ACME"
    assert row["invoices"] == len(plain["data"])
    assert row["oldest_days"] >= 0


def test_what_went_missing_gathers_by_reason(prepared: Run) -> None:
    """A list says what went missing; the reasons say whether it is breakage or theft."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "WO-1P",
        "--name",
        "Seal",
        "--category",
        "part",
        "--cost",
        "10.00",
        "--price",
        "20.00",
    )
    prepared("stock", "receive", "--part", "WO-1P", "--location", "WH", "--quantity", "10")
    for quantity, reason in (("-2", "damaged"), ("-1", "damaged"), ("-1", "stolen")):
        status, _, err = prepared(
            "stock",
            "adjust",
            "--part",
            "WO-1P",
            "--location",
            "WH",
            "--quantity",
            quantity,
            "--note",
            reason,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "write-offs", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "write-offs", "--by-reason", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    by_reason = {row["reason"]: row for row in payload["data"]}
    assert by_reason["damaged"]["write_offs"] == 2
    assert by_reason["damaged"]["units"] == 3
    assert by_reason["damaged"]["cost_cents"] == 3000
    assert by_reason["stolen"]["cost_cents"] == 1000
    assert payload["totals"]["cost_cents"] == plain["totals"]["cost_cents"]
    assert payload["totals"]["write_offs"] == len(plain["data"])


def test_the_open_quotes_gather_by_account(prepared: Run) -> None:
    """A list by age is the desk's page; by account it is whose answer is holding the pipeline."""
    for number, price in (("Q-41", "90.00"), ("Q-42", "30.00")):
        status, _, err = prepared(
            "quote",
            "raise",
            "--customer",
            "ACME",
            "--site",
            "HQ",
            "--number",
            number,
            "--line",
            f"labour:Callout:1:{price}",
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "quote-age", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["customer_code"] == "ACME"
    assert row["quotes"] == 2
    assert row["amount_cents"] == 12000
    assert payload["totals"]["customers"] == 1
    assert payload["totals"]["quotes"] == 2


def test_the_certificates_gather_by_month(prepared: Run) -> None:
    """The month where four certificates end is the month the work cannot be given out."""
    for code, name, expires in (
        ("T-95", "Hala Rashad", "2026-04-01"),
        ("T-96", "Bassem Fikry", "2026-04-18"),
        ("T-97", "Rania Fouad", "2026-05-10"),
    ):
        prepared("technician", "add", "--code", code, "--name", name)
        status, _, err = prepared(
            "technician",
            "certify",
            code,
            "--name",
            "F-gas",
            "--issued",
            "2025-04-01",
            "--expires",
            expires,
            "--issuer",
            "City guild",
        )
        assert status == 0, err

    status, out, err = prepared(
        "--json", "report", "certificates", "--as-of", "2026-03-01", "--days", "90"
    )
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared(
        "--json", "report", "certificates", "--as-of", "2026-03-01", "--days", "90", "--by-month"
    )
    assert status == 0, err
    months = json.loads(out)

    assert sum(row["certificates"] for row in months["data"]) == len(plain["data"])
    assert [row["month"] for row in months["data"]] == ["2026-04", "2026-05"]
    assert months["data"][0]["certificates"] == 2
    assert months["data"][0]["people"] == 2


def test_the_certificates_gather_by_technician(prepared: Run) -> None:
    """One person carrying every certificate is a rota built on one pair of hands."""
    prepared("technician", "add", "--code", "T-98", "--name", "Amira Sobhi")
    status, out, err = prepared("--json", "technician", "list")
    assert status == 0, err
    technician_id = json.loads(out)["data"][0]["id"]
    status, _, err = prepared(
        "technician",
        "certify",
        "T-98",
        "--name",
        "F-gas",
        "--issued",
        "2025-04-01",
        "--expires",
        "2026-04-01",
        "--issuer",
        "City guild",
    )
    assert status == 0, err

    status, out, err = prepared(
        "--json",
        "report",
        "certificates",
        "--by-technician",
        "--as-of",
        "2026-03-01",
        "--days",
        "60",
    )
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["technicians"] >= 1
    assert payload["totals"]["certificates"] >= 1
    assert technician_id


def test_the_money_received_gathers_by_account(prepared: Run) -> None:
    """A list of receipts is what a bookkeeper posts; by account it says who pays."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-99", "--name", "Heba Rashed")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-99",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    complete_on(prepared, "2026-03-02", "WO-1", "done")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-PAY", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-PAY", "--on", "2026-03-02")
    status, _, err = prepared(
        "invoice",
        "pay",
        "INV-PAY",
        "--amount",
        "100.00",
        "--on",
        "2026-03-05",
        "--method",
        "cash",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "payments", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["customer_code"] == "ACME"
    assert row["entries"] == 1
    assert row["amount_cents"] == 10000
    assert payload["totals"]["customers"] == 1
    assert payload["totals"]["amount_cents"] == 10000


def test_the_money_back_gathers_by_account(prepared: Run) -> None:
    """A refund list is a list of events; by account it says who keeps getting money back."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-77", "--name", "Rana Kamel")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-77",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    complete_on(prepared, "2026-03-02", "WO-1", "done")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-RF", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-RF", "--on", "2026-03-02")
    prepared(
        "invoice", "pay", "INV-RF", "--amount", "170.00", "--on", "2026-03-05", "--method", "cash"
    )
    status, _, err = prepared(
        "invoice",
        "refund",
        "INV-RF",
        "--amount",
        "20.00",
        "--on",
        "2026-03-06",
        "--method",
        "cash",
        "--reason",
        "goodwill",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "refunds", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["customer_code"] == "ACME"
    assert row["refunds"] == 1
    assert row["amount_cents"] == 2000
    assert payload["totals"]["amount_cents"] == 2000


def test_the_credit_notes_gather_by_account(prepared: Run) -> None:
    """A credit list is a list of decisions; by account it says who keeps being credited."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-76", "--name", "Louay Amin")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-76",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    complete_on(prepared, "2026-03-02", "WO-1", "done")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-CR", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-CR", "--on", "2026-03-02")
    status, _, err = prepared(
        "invoice",
        "credit",
        "INV-CR",
        "--credit-number",
        "CN-76",
        "--amount",
        "30.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-06",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "credits", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    row = payload["data"][0]
    assert row["customer_code"] == "ACME"
    assert row["notes"] == 1
    assert row["amount_cents"] == 3000
    assert payload["totals"]["amount_cents"] == 3000


def test_the_stock_value_gathers_by_kind_of_place(prepared: Run) -> None:
    """A warehouse and a van hold the same parts for different reasons."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "KV-1",
        "--name",
        "Seal",
        "--category",
        "part",
        "--cost",
        "10.00",
        "--price",
        "20.00",
    )
    prepared("stock", "receive", "--part", "KV-1", "--location", "WH", "--quantity", "5")

    status, out, err = prepared("--json", "report", "stock-value", "--by-kind")
    assert status == 0, err
    payload = json.loads(out)
    by_kind = {row["kind"]: row for row in payload["data"]}
    assert by_kind["warehouse"]["cost_cents"] == 5000
    assert by_kind["warehouse"]["places"] == 1
    assert payload["totals"]["cost_cents"] == 5000
    assert payload["totals"]["kinds"] == 1


def test_the_accounts_gather_by_state(prepared: Run) -> None:
    """A list of accounts is a call sheet; by state it says how much of the book went quiet."""
    prepared("customer", "add", "--code", "NEWB", "--name", "Newcomer")

    status, out, err = prepared(
        "--json", "report", "retention", "--by-state", "--until", "2026-06-30"
    )
    assert status == 0, err
    payload = json.loads(out)
    by_state = {row["state"]: row for row in payload["data"]}
    assert by_state["never"]["accounts"] >= 1
    assert payload["totals"]["accounts"] == sum(row["accounts"] for row in payload["data"])
    assert payload["totals"]["states"] == len(payload["data"])


def _billed_customer(
    run: Run,
    *,
    customer: str,
    site: str,
    asset: str,
    order: str,
    number: str,
    rate: str,
    paid: str,
    at: str = "2026-03-02T09:00:00Z",
    tax_rate: str = "0",
    on: str = "2026-03-02",
) -> None:
    """One closed job, one issued invoice for it, and one payment against that."""
    run(
        "workorder",
        "open",
        "--customer",
        customer,
        "--site",
        site,
        "--asset",
        asset,
        "--code",
        order,
        "--kind",
        "corrective",
        "--priority",
        "normal",
        "--summary",
        "Fan motor",
        "--reported",
        "2026-03-02T09:00:00Z",
    )
    run("workorder", "schedule", order, "--technician", "T-BILL", "--at", at)
    run("workorder", "start", order)
    run(
        "workorder",
        "hours",
        order,
        "--technician",
        "T-BILL",
        "--from",
        at,
        "--to",
        at.replace(":00:00Z", ":59:00Z"),
        "--rate",
        rate,
    )
    complete_on(run, on, order, "fixed")
    run("invoice", "workorder", order, "--number", number, "--tax-rate", tax_rate)
    run("invoice", "issue", number, "--on", on)
    if paid != "0.00":
        run("invoice", "pay", number, "--amount", paid, "--on", "2026-03-03", "--method", "cash")


def _second_customer(run: Run) -> None:
    """A second account with a site and a machine, so two of them can be told apart."""
    run("customer", "add", "--code", "BETA", "--name", "Beta Works")
    run(
        "site",
        "add",
        "--customer",
        "BETA",
        "--code",
        "HQ2",
        "--name",
        "Beta HQ",
        "--timezone",
        "Africa/Cairo",
    )
    run(
        "asset",
        "add",
        "--customer",
        "BETA",
        "--site",
        "HQ2",
        "--code",
        "CH-02",
        "--name",
        "Rooftop chiller",
        "--category",
        "chiller",
    )


def test_the_revenue_gathers_under_the_account_it_came_from(prepared: Run) -> None:
    """Two accounts billed in the window are two rows, and the money adds up."""
    _second_customer(prepared)
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-R1",
        number="INV-R1",
        rate="100.00",
        paid="100.00",
    )
    _billed_customer(
        prepared,
        customer="BETA",
        site="HQ2",
        asset="CH-02",
        order="WO-R2",
        number="INV-R2",
        rate="50.00",
        paid="25.00",
        at="2026-03-02T14:00:00Z",
    )

    # The fixture bills in March 2026, so the window is wide enough that a run
    # years from now still has it: a narrow window would pass for the wrong reason.
    status, out, err = prepared("--json", "report", "revenue", "--months", "1200")
    assert status == 0, err
    plain = json.loads(out)["data"]
    status, out, err = prepared("--json", "report", "revenue", "--by-customer", "--months", "1200")
    assert status == 0, err
    payload = json.loads(out)
    gathered = payload["data"]

    assert {row["code"] for row in gathered} == {"ACME", "BETA"}
    assert sum(row["billed_cents"] for row in gathered) == sum(row["billed_cents"] for row in plain)
    assert sum(row["collected_cents"] for row in gathered) == sum(
        row["collected_cents"] for row in plain
    )
    assert payload["totals"]["customers"] == 2
    by_code = {row["code"]: row for row in gathered}
    assert by_code["BETA"]["collected_cents"] == 2500
    assert by_code["BETA"]["net_cents"] == by_code["BETA"]["billed_cents"]


def test_the_customer_revenue_says_when_nothing_is_billed(prepared: Run) -> None:
    """An empty book gets a sentence, not a header with nothing under it."""
    status, out, err = prepared("report", "revenue", "--by-customer")
    assert status == 0, err
    assert "nothing billed yet" in out


def test_the_customer_revenue_table_leads_with_the_account(prepared: Run) -> None:
    """The account is the subject of the row, and the sentence counts them."""
    _second_customer(prepared)
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-R3",
        number="INV-R3",
        rate="90.00",
        paid="90.00",
    )

    status, out, err = prepared("report", "revenue", "--by-customer", "--months", "1200")
    assert status == 0, err
    assert out.splitlines()[0].startswith("CUSTOMER")
    assert "accounts over" in out


def test_the_methods_split_into_the_months_they_moved_in(prepared: Run) -> None:
    """A method that pays well in one month and badly in the next is two facts."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-M1",
        number="INV-M1",
        rate="120.00",
        paid="118.00",
    )

    status, out, err = prepared("--json", "report", "methods", "--months", "1200")
    assert status == 0, err
    plain = json.loads(out)["data"]
    status, out, err = prepared("--json", "report", "methods", "--by-month", "--months", "1200")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert {(row["month"], row["method"]) for row in rows} == {("2026-03", "cash")}
    assert sum(row["in_cents"] for row in rows) == sum(row["in_cents"] for row in plain)
    assert sum(row["out_cents"] for row in rows) == sum(row["out_cents"] for row in plain)
    assert payload["totals"]["months"] == 1
    assert rows[0]["in_cents"] == 11800


def test_the_method_months_say_when_nothing_moved(prepared: Run) -> None:
    """A quiet book is told so, rather than handed an empty table."""
    status, out, err = prepared("report", "methods", "--by-month")
    assert status == 0, err
    assert "no money has moved yet" in out


def test_the_tax_files_each_rate_apart(prepared: Run) -> None:
    """A book with two rates owes two filings, and the two must add to the one."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-T1",
        number="INV-T1",
        rate="100.00",
        paid="0.00",
        tax_rate="19",
    )
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-T2",
        number="INV-T2",
        rate="100.00",
        paid="0.00",
        tax_rate="5",
        at="2026-03-02T14:00:00Z",
    )

    status, out, err = prepared("--json", "report", "tax")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "tax", "--by-rate")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert {row["rate_bp"] for row in rows} == {1900, 500}
    assert sum(row["charged_cents"] for row in rows) == plain["charged_cents"]
    assert sum(row["due_cents"] for row in rows) == plain["due_cents"]
    assert payload["totals"]["rates"] == 2
    assert all(row["due_cents"] == row["charged_cents"] for row in rows)


def test_the_rate_table_names_the_rate_as_a_percentage(prepared: Run) -> None:
    """A rate is written the way a filing writes it, not as basis points."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-T3",
        number="INV-T3",
        rate="80.00",
        paid="0.00",
        tax_rate="19",
    )

    status, out, err = prepared("report", "tax", "--by-rate")
    assert status == 0, err
    assert out.splitlines()[0].startswith("RATE")
    assert "19.00%" in out
    assert "Tax due:" in out


def test_the_rate_filing_says_when_nothing_was_billed(prepared: Run) -> None:
    """A year with no invoices is answered, not left blank."""
    status, out, err = prepared("report", "tax", "--by-rate", "--year", "2025")
    assert status == 0, err
    assert "nothing has been billed yet" in out


def test_the_outlook_gathers_under_the_party(prepared: Run, tmp_path: Path) -> None:
    """A week of dates is a handful of conversations once the party is the subject."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-O1",
        number="INV-O1",
        rate="200.00",
        paid="0.00",
        on=_today(),
    )

    status, out, err = prepared("--json", "report", "outlook", "--days", "60")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "outlook", "--days", "60", "--by-party")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert [row["party"] for row in rows] == ["ACME"]
    assert rows[0]["lines"] == 1
    assert rows[0]["in_cents"] == plain["in_cents"]
    assert sum(row["out_cents"] for row in rows) == plain["out_cents"]
    assert payload["totals"]["parties"] == 1

    sheet = tmp_path / "parties.csv"
    status, out, err = prepared(
        "export", "outlook", "--out", str(sheet), "--days", "60", "--by-party"
    )
    assert status == 0, err
    header = sheet.read_text(encoding="utf-8").splitlines()[0]
    assert header == "party,lines,in_cents,out_cents,net_cents,first_on,last_on"
    assert "ACME" in sheet.read_text(encoding="utf-8")


def test_the_party_outlook_says_when_nothing_is_due(prepared: Run) -> None:
    """An empty window is answered in words, whichever way it is read."""
    status, out, err = prepared("report", "outlook", "--by-party")
    assert status == 0, err
    assert "nothing is due either way in that window" in out


def test_the_job_mix_gathers_under_the_account(prepared: Run, tmp_path: Path) -> None:
    """What sort of work pays and who pays for it are two questions, not one."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-J1",
        number="INV-J1",
        rate="150.00",
        paid="150.00",
    )

    status, out, err = prepared("--json", "report", "job-mix", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "job-mix", "--by-customer", "--days", "1200")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert [row["customer_code"] for row in rows] == ["ACME"]
    assert payload["totals"]["jobs"] == plain["jobs"]
    assert payload["totals"]["billed_cents"] == plain["billed_cents"]
    assert payload["totals"]["margin_cents"] == plain["margin_cents"]

    sheet = tmp_path / "accounts.csv"
    status, _, err = prepared(
        "export", "job-mix", "--out", str(sheet), "--days", "1200", "--by-customer"
    )
    assert status == 0, err
    assert sheet.read_text(encoding="utf-8").splitlines()[0] == (
        "customer_code,jobs,parts_cost_cents,labour_value_cents,billed_cents,"
        "margin_cents,average_margin_cents"
    )


def test_the_account_mix_says_when_nothing_closed(prepared: Run) -> None:
    """A window with no closed work is answered, not left empty."""
    status, out, err = prepared("report", "job-mix", "--by-customer")
    assert status == 0, err
    assert "no job was closed in this window" in out


def test_the_crew_gathers_by_the_share_that_could_be_billed(prepared: Run) -> None:
    """A team can be busy all week on work nobody pays for; the bands say so."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-CB1",
        number="INV-CB1",
        rate="100.00",
        paid="100.00",
    )

    status, out, err = prepared("--json", "report", "crew", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "crew", "--by-band", "--days", "1200")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert payload["totals"]["people"] == 1
    assert sum(row["minutes"] for row in rows) == plain["minutes"]
    assert sum(row["value_cents"] for row in rows) == plain["value_cents"]
    assert rows[0]["band"] == "nine tenths and over"


def test_the_crew_bands_say_when_nobody_worked(prepared: Run) -> None:
    """A quiet window is answered, not left as a header with nothing under it."""
    status, out, err = prepared("report", "crew", "--by-band")
    assert status == 0, err
    assert "no labour booked in the window" in out


def test_the_waiting_jobs_count_under_the_promise_they_carry(prepared: Run) -> None:
    """One late callout and twelve are the same number until they are counted apart."""
    _reported_job(prepared)
    status, _, err = prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--asset",
        "CH-01",
        "--code",
        "WO-D2",
        "--kind",
        "corrective",
        "--priority",
        "low",
        "--summary",
        "Loose panel",
        "--reported",
        "2026-03-02T09:00:00Z",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "dispatch")
    assert status == 0, err
    plain = json.loads(out)["data"]["waiting"]
    status, out, err = prepared("--json", "report", "dispatch", "--by-priority")
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert sum(row["jobs"] for row in rows) == len(plain)
    assert [row["priority"] for row in rows] == ["high", "low"]
    assert payload["totals"]["jobs"] == 2
    assert payload["totals"]["levels"] == 2


def test_the_priority_table_says_when_nothing_waits(prepared: Run) -> None:
    """A board with nothing on it is told so, in one line."""
    status, out, err = prepared("report", "dispatch", "--by-priority")
    assert status == 0, err
    assert "nothing waiting" in out


def test_the_warranty_gathers_under_the_account(prepared: Run) -> None:
    """Six machines losing cover in one month is a letter, not six diary entries."""
    prepared(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-02",
        "--name",
        "Second chiller",
        "--category",
        "chiller",
        "--warranty-until",
        "2026-03-20",
    )
    prepared(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-03",
        "--name",
        "Third chiller",
        "--category",
        "chiller",
        "--warranty-until",
        "2026-02-20",
    )

    status, out, err = prepared("--json", "report", "warranty", "--as-of", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "warranty", "--as-of", "2026-03-02", "--by-customer"
    )
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert [row["code"] for row in rows] == ["ACME"]
    assert rows[0]["machines"] == plain["ending"]
    assert rows[0]["lapsed"] == plain["lapsed"] == 1
    assert payload["totals"]["machines"] == 2


def test_the_account_warranty_says_when_nothing_ends(prepared: Run) -> None:
    """A window with no cover ending is answered, not left blank."""
    status, out, err = prepared("report", "warranty", "--by-customer")
    assert status == 0, err
    assert "nothing coming out of cover in the window" in out


def _covered_contract(run: Run) -> None:
    """A live contract covering the fixture's one chiller."""
    _, out, _ = run("--json", "asset", "list", "--customer", "ACME", "--site", "HQ")
    asset_id = json.loads(out)["data"][0]["id"]
    run(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "C-1",
        "--name",
        "Cover",
        "--coverage",
        "labour_only",
        "--cadence",
        "monthly",
        "--price",
        "200.00",
        "--labour-rate",
        "70.00",
        "--starts",
        "2026-01-01",
        "--ends",
        "2027-01-01",
    )
    run("contract", "cover", "C-1", "--customer", "ACME", "--site", "HQ", "--asset", asset_id)
    run("contract", "activate", "C-1", "--customer", "ACME")


def test_the_contract_cover_gathers_under_the_account(prepared: Run) -> None:
    """Four contracts and one visited machine is a call, and no contract row says it."""
    _covered_contract(prepared)

    status, out, err = prepared("--json", "report", "contract-cover", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "contract-cover", "--days", "3650", "--by-customer"
    )
    assert status == 0, err
    payload = json.loads(out)
    rows = payload["data"]

    assert [row["customer_code"] for row in rows] == ["ACME"]
    assert rows[0]["contracts"] == 1
    assert sum(row["assets"] for row in rows) == plain["assets"]
    assert sum(row["visited"] for row in rows) == plain["visited"]
    assert payload["totals"]["accounts"] == 1


def test_the_account_cover_says_when_nothing_is_covered(prepared: Run) -> None:
    """A book with no live contract is answered in words."""
    status, out, err = prepared("report", "contract-cover", "--by-customer")
    assert status == 0, err
    assert "no live contract covers a machine" in out


def test_the_renewals_gather_by_the_notice_left(prepared: Run) -> None:
    """A contract ending in March with ninety days' notice was lost in December."""
    _covered_contract(prepared)

    status, out, err = prepared(
        "--json", "report", "renewals", "--days", "365", "--as-of", "2026-12-10"
    )
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json",
        "report",
        "renewals",
        "--days",
        "365",
        "--as-of",
        "2026-12-10",
        "--by-notice",
    )
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert [row["band"] for row in bands] == ["notice gone"]
    assert sum(row["contracts"] for row in bands) == plain["renewals"]
    assert payload["totals"]["value_cents"] == plain["value_cents"]
    assert payload["totals"]["at_risk"] == plain["at_risk"] == 1


def test_the_notice_bands_say_when_nothing_ends(prepared: Run) -> None:
    """A window with no ending is answered in words."""
    status, out, err = prepared("report", "renewals", "--by-notice")
    assert status == 0, err
    assert "nothing ending in the window" in out


def test_the_refunds_gather_by_the_month_they_went_out(prepared: Run) -> None:
    """One refund a month is a typo; four is a quoting problem."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-RF1",
        number="INV-RF1",
        rate="100.00",
        paid="98.33",
    )
    status, _, err = prepared(
        "invoice",
        "refund",
        "INV-RF1",
        "--amount",
        "40.00",
        "--on",
        "2026-03-04",
        "--method",
        "cash",
        "--reason",
        "goodwill",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "refunds")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "refunds", "--by-month")
    assert status == 0, err
    payload = json.loads(out)
    months = payload["data"]

    assert [row["month"] for row in months] == ["2026-03"]
    assert months[0]["refunds"] == 1
    assert months[0]["amount_cents"] == plain["refunded_cents"]
    assert payload["totals"]["months"] == 1


def test_the_refund_months_say_when_nothing_went_back(prepared: Run) -> None:
    """A window with no refund is answered in words."""
    status, out, err = prepared("report", "refunds", "--by-month")
    assert status == 0, err
    assert "nothing has been refunded" in out


def test_the_credits_gather_by_the_month_they_were_issued(prepared: Run) -> None:
    """One note a month is a typo; four is a quoting or a pricing problem."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-CR1",
        number="INV-CR1",
        rate="100.00",
        paid="0.00",
    )
    status, _, err = prepared(
        "invoice",
        "credit",
        "INV-CR1",
        "--credit-number",
        "CN-CR1",
        "--amount",
        "20.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-05",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "credits")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "credits", "--by-month")
    assert status == 0, err
    payload = json.loads(out)
    months = payload["data"]

    assert [row["month"] for row in months] == ["2026-03"]
    assert months[0]["notes"] == 1
    assert months[0]["amount_cents"] == plain["credited_cents"]
    assert payload["totals"]["months"] == 1


def test_the_credit_months_say_when_nothing_was_credited(prepared: Run) -> None:
    """A window with no credit note is answered in words."""
    status, out, err = prepared("report", "credits", "--by-month")
    assert status == 0, err
    assert "no credit notes were raised" in out


def test_the_payments_gather_by_the_way_they_arrived(prepared: Run) -> None:
    """What share of the till is cash decides whether a banking run is a risk."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-PM1",
        number="INV-PM1",
        rate="100.00",
        paid="98.33",
    )

    status, out, err = prepared("--json", "report", "payments")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "payments", "--by-method")
    assert status == 0, err
    payload = json.loads(out)
    ways = payload["data"]

    assert [row["method"] for row in ways] == ["cash"]
    assert ways[0]["entries"] == 1
    assert ways[0]["amount_cents"] == plain["received_cents"]
    assert payload["totals"]["methods"] == 1


def test_the_payment_methods_say_when_nothing_came_in(prepared: Run) -> None:
    """A window with no receipt is answered in words."""
    status, out, err = prepared("report", "payments", "--by-method")
    assert status == 0, err
    assert "nothing has been received" in out


def test_the_open_quotes_gather_by_how_long_they_waited(prepared: Run) -> None:
    """A quote that has sat for three months is a decision nobody made."""
    status, _, err = prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-1",
        "--line",
        "labour:Strip down:2:85.00",
        "--valid-until",
        "2026-01-05",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "quote-age")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "quote-age", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["quotes"] for row in bands) == plain["quotes"]
    assert payload["totals"]["amount_cents"] == plain["amount_cents"]
    assert len(bands) == 1
    assert bands[0]["quotes"] == 1


def test_the_quote_bands_say_when_nothing_waits(prepared: Run) -> None:
    """A book with no open quote is answered in words."""
    status, out, err = prepared("report", "quote-age", "--by-band")
    assert status == 0, err
    assert "no quote is waiting for an answer" in out


def test_the_certificates_gather_by_the_cover_left(prepared: Run) -> None:
    """A lapsed certificate is a job that cannot legally be given out."""
    prepared("technician", "add", "--code", "T-CERT", "--name", "Cert Holder")
    status, _, err = prepared(
        "technician",
        "certify",
        "T-CERT",
        "--name",
        "F-gas",
        "--issued",
        "2025-01-01",
        "--expires",
        "2026-03-10",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "certificates", "--as-of", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "certificates", "--as-of", "2026-03-02", "--by-band"
    )
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["certificates"] for row in bands) == plain["expiring"]
    assert sum(row["people"] for row in bands) == 1
    assert payload["totals"]["bands"] == len(bands)


def test_the_certificate_bands_say_when_nothing_ends(prepared: Run) -> None:
    """A window with nothing expiring is answered in words."""
    status, out, err = prepared("report", "certificates", "--by-band")
    assert status == 0, err
    assert "nothing running out in the window" in out


def test_the_callbacks_gather_by_how_much_came_back(prepared: Run) -> None:
    """One machine at half is a machine; a dozen at a tenth is a way of working."""
    _reported_job(prepared)
    status, _, err = prepared(
        "workorder", "follow-up", "WO-1", "--code", "WO-CB2", "--summary", "Came back"
    )
    assert status == 0, err

    assert status == 0, err

    status, out, err = prepared("--json", "report", "callbacks", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "callbacks", "--days", "3650", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["callbacks"] for row in bands) == plain["callbacks"]
    assert sum(row["jobs"] for row in bands) == plain["jobs"]


def test_the_callback_bands_say_when_nothing_came_back(prepared: Run) -> None:
    """A window with no return visit is answered in words."""
    status, out, err = prepared("report", "callbacks", "--by-band")
    assert status == 0, err
    assert "no return visits in the window" in out


def test_the_plan_gathers_under_the_account_that_signed(prepared: Run) -> None:
    """A contract at a time says a promise was kept; per account says who is looked after."""
    _covered_contract(prepared)

    status, out, err = prepared("--json", "report", "plan", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "plan", "--days", "3650", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    accounts = payload["data"]

    assert sum(row["due"] for row in accounts) == plain["due"]
    assert sum(row["overdue"] for row in accounts) == plain["overdue"]
    assert payload["totals"]["adherence_bp"] == plain["adherence_bp"]
    assert payload["totals"]["accounts"] == len(accounts)


def test_the_account_plan_says_when_nothing_was_due(prepared: Run) -> None:
    """A window with no planned visit is answered in words."""
    status, out, err = prepared("report", "plan", "--by-customer")
    assert status == 0, err
    assert "no planned visits in the window" in out


def test_the_warranty_gathers_under_the_site(prepared: Run) -> None:
    """Four chillers in one building is one conversation with one caretaker."""
    for code, until in (("CH-02", "2026-03-20"), ("CH-03", "2026-02-20")):
        status, _, err = prepared(
            "asset",
            "add",
            "--customer",
            "ACME",
            "--site",
            "HQ",
            "--code",
            code,
            "--name",
            f"Chiller {code}",
            "--category",
            "chiller",
            "--warranty-until",
            until,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "warranty", "--as-of", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "warranty", "--as-of", "2026-03-02", "--by-site"
    )
    assert status == 0, err
    payload = json.loads(out)
    places = payload["data"]

    assert [row["site_code"] for row in places] == ["HQ"]
    assert places[0]["machines"] == plain["ending"]
    assert places[0]["lapsed"] == plain["lapsed"] == 1
    assert payload["totals"]["sites"] == 1


def test_the_site_warranty_says_when_nothing_ends(prepared: Run) -> None:
    """A window with no cover ending is answered in words."""
    status, out, err = prepared("report", "warranty", "--by-site")
    assert status == 0, err
    assert "nothing coming out of cover in the window" in out


def test_the_revisions_gather_by_how_far_the_price_moved(prepared: Run) -> None:
    """Three rounds ending cheaper is a discount given late; ending dearer is underpricing."""
    prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-9",
        "--line",
        "labour:Strip down:2:85.00",
        "--valid-until",
        "2026-04-01",
    )
    status, _, err = prepared("quote", "revise", "Q-9", "--number", "Q-9R")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "revisions")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "revisions", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["quotes"] for row in bands) == plain["revisions"]
    assert sum(row["original_cents"] for row in bands) == plain["original_cents"]
    assert sum(row["revised_cents"] for row in bands) == plain["revised_cents"]
    assert bands[0]["band"] == "same price"


def test_the_revision_bands_say_when_nothing_moved(prepared: Run) -> None:
    """A book with no revision is answered in words."""
    status, out, err = prepared("report", "revisions", "--by-band")
    assert status == 0, err
    assert "no quote has been revised yet" in out


def test_the_losses_gather_by_how_much_of_the_bill_went(prepared: Run) -> None:
    """A handful of disasters and a habit of selling under cost are different books."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-LS1",
        number="INV-LS1",
        rate="100.00",
        paid="98.33",
    )

    status, out, err = prepared("--json", "report", "losses", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "losses", "--days", "1200", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["jobs"] for row in bands) == plain["jobs"]
    assert sum(row["lost_cents"] for row in bands) == plain["lost_cents"]
    assert payload["totals"]["bands"] == len(bands)


def test_the_loss_bands_say_when_nothing_lost(prepared: Run) -> None:
    """A window with no losing job is answered in words."""
    status, out, err = prepared("report", "losses", "--by-band")
    assert status == 0, err
    assert "no job lost money in the window" in out


def test_the_job_margin_gathers_into_bands(prepared: Run) -> None:
    """A shop where everybody sits in the thin band is a pricing problem."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-JM1",
        number="INV-JM1",
        rate="100.00",
        paid="98.33",
    )

    status, out, err = prepared(
        "--json", "report", "job-margin", "--days", "1200", "--by-technician"
    )
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "job-margin", "--days", "1200", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["people"] for row in bands) == plain["technicians"]
    assert sum(row["billed_cents"] for row in bands) == plain["billed_cents"]
    assert sum(row["margin_cents"] for row in bands) == plain["margin_cents"]


def test_the_margin_bands_say_when_nobody_worked(prepared: Run) -> None:
    """A window with no closed work is answered in words."""
    status, out, err = prepared("report", "job-margin", "--by-band")
    assert status == 0, err
    assert "nobody worked on closed work in this window" in out


def test_the_buying_list_gathers_by_how_long_the_shelf_lasts(prepared: Run) -> None:
    """A week of emergencies and a month of replenishment are different cheques."""
    status, out, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-R1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "15.00",
        "--reorder-point",
        "5",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "add-location", "--code", "WH-R", "--name", "Store", "--kind", "warehouse"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "SKU-R1", "--location", "WH-R", "--quantity", "2"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "reorder", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "reorder", "--days", "1200", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["parts"] for row in bands) == plain["lines"]
    assert sum(row["value_cents"] for row in bands) == plain["value_cents"]
    assert payload["totals"]["bands"] == len(bands)


def test_the_cover_bands_say_when_nothing_needs_ordering(prepared: Run) -> None:
    """A shelf that needs nothing is answered in words."""
    status, out, err = prepared("report", "reorder", "--by-band")
    assert status == 0, err
    assert "nothing needs ordering" in out


def test_the_uncovered_machines_gather_under_the_site(prepared: Run) -> None:
    """Four machines and no cover is one quote, not four lines down a page."""
    status, _, err = prepared(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-02",
        "--name",
        "Second chiller",
        "--category",
        "chiller",
        "--criticality",
        "critical",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "uncovered")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "uncovered", "--by-site")
    assert status == 0, err
    payload = json.loads(out)
    sites = payload["data"]

    assert [row["site_code"] for row in sites] == ["HQ"]
    assert sites[0]["machines"] == plain["uncovered"]
    assert sites[0]["critical"] == plain["critical"] == 1
    assert payload["totals"]["sites"] == 1


def test_the_site_cover_report_says_when_everything_is_covered(prepared: Run) -> None:
    """A book where every machine has a contract is told so in words."""
    _covered_contract(prepared)
    status, out, err = prepared("report", "uncovered", "--by-site")
    assert status == 0, err
    assert "every asset is covered" in out


def test_the_traffic_gathers_under_the_part_that_moved(prepared: Run) -> None:
    """The ten parts carrying most of the traffic are the ones worth a second supplier."""
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-T1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "add-location", "--code", "WH-T", "--name", "Store", "--kind", "warehouse"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "SKU-T1", "--location", "WH-T", "--quantity", "6"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "stock-moves", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "stock-moves", "--days", "1200", "--by-part")
    assert status == 0, err
    payload = json.loads(out)
    parts = payload["data"]

    assert [row["sku"] for row in parts] == ["SKU-T1"]
    assert parts[0]["quantity"] == plain["quantity"]
    assert payload["totals"]["parts"] == 1


def test_the_part_traffic_says_when_nothing_moved(prepared: Run) -> None:
    """A shelf nobody touched is answered in words."""
    status, out, err = prepared("report", "stock-moves", "--by-part")
    assert status == 0, err
    assert "nothing moved" in out


def test_the_backlog_gathers_by_the_state_it_sits_in(prepared: Run) -> None:
    """Forty jobs waiting on a customer and forty waiting on a part are different mornings."""
    _reported_job(prepared)
    status, _, err = prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--asset",
        "CH-01",
        "--code",
        "WO-B2",
        "--kind",
        "corrective",
        "--priority",
        "low",
        "--summary",
        "Loose panel",
        "--reported",
        "2026-03-02T09:00:00Z",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "backlog")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "backlog", "--by-status")
    assert status == 0, err
    payload = json.loads(out)
    states = payload["data"]

    assert [row["status"] for row in states] == ["draft"]
    assert sum(row["jobs"] for row in states) == plain["jobs"]
    assert payload["totals"]["states"] == 1


def test_the_state_backlog_says_when_nothing_is_open(prepared: Run) -> None:
    """An empty book is answered in words."""
    status, out, err = prepared("report", "backlog", "--by-status")
    assert status == 0, err
    assert "nothing is open" in out


def test_the_backlog_gathers_by_the_month_the_work_came_in(prepared: Run) -> None:
    """A month that took in forty and closed twenty will be carried into the next."""
    _reported_job(prepared)

    status, out, err = prepared("--json", "report", "backlog", "--by-month", "--on", "2026-03-31")
    assert status == 0, err
    payload = json.loads(out)
    months = payload["data"]

    assert [row["month"] for row in months] == ["2026-03"]
    assert months[0]["jobs"] == 1
    assert months[0]["open_jobs"] == 1
    assert payload["totals"]["open"] == 1


def test_the_month_backlog_says_when_no_work_came_in(prepared: Run) -> None:
    """A book with nothing opened yet is answered in words."""
    status, out, err = prepared("report", "backlog", "--by-month")
    assert status == 0, err
    assert "no work has been opened yet" in out


def test_the_backlog_reads_a_day_as_the_end_of_that_day(prepared: Run) -> None:
    """A day given as --on has to be an instant the book can compare, not a bare date."""
    _reported_job(prepared)

    status, out, err = prepared(
        "--json", "report", "backlog", "--by-priority", "--on", "2026-03-31"
    )
    assert status == 0, err
    payload = json.loads(out)
    assert payload["totals"]["jobs"] == 1


def test_the_certificates_gather_by_the_permission(prepared: Run) -> None:
    """Six F-gas tickets running out together is one course, not six diary entries."""
    for code, expires in (("T-C1", "2026-03-10"), ("T-C2", "2026-03-12")):
        status, _, err = prepared("technician", "add", "--code", code, "--name", f"Holder {code}")
        assert status == 0, err
        status, _, err = prepared(
            "technician",
            "certify",
            code,
            "--name",
            "F-gas",
            "--issued",
            "2025-01-01",
            "--expires",
            expires,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "certificates", "--as-of", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "certificates", "--as-of", "2026-03-02", "--by-name"
    )
    assert status == 0, err
    payload = json.loads(out)
    kinds = payload["data"]

    assert [row["name"] for row in kinds] == ["F-gas"]
    assert kinds[0]["certificates"] == plain["expiring"] == 2
    assert kinds[0]["people"] == 2
    assert payload["totals"]["kinds"] == 1


def test_the_permission_view_says_when_nothing_ends(prepared: Run) -> None:
    """A window with nothing expiring is answered in words."""
    status, out, err = prepared("report", "certificates", "--by-name")
    assert status == 0, err
    assert "nothing running out in the window" in out


def test_the_callbacks_gather_under_the_site(prepared: Run) -> None:
    """A building that keeps coming back is one caretaker and one plant room."""
    _reported_job(prepared)
    status, _, err = prepared(
        "workorder", "follow-up", "WO-1", "--code", "WO-CS1", "--summary", "Came back"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "callbacks", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "callbacks", "--days", "3650", "--by-site")
    assert status == 0, err
    payload = json.loads(out)
    sites = payload["data"]

    assert [row["site_code"] for row in sites] == ["HQ"]
    assert sum(row["callbacks"] for row in sites) == plain["callbacks"]
    assert sum(row["jobs"] for row in sites) == plain["jobs"]
    assert payload["totals"]["sites"] == 1


def test_the_site_callbacks_say_when_nothing_came_back(prepared: Run) -> None:
    """A window with no return visit is answered in words."""
    status, out, err = prepared("report", "callbacks", "--by-site")
    assert status == 0, err
    assert "no return visits in the window" in out


def test_the_contract_cover_gathers_by_how_far_it_reached(prepared: Run) -> None:
    """A book that bills for estates nobody walks is a renewal conversation."""
    _covered_contract(prepared)

    status, out, err = prepared("--json", "report", "contract-cover", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "contract-cover", "--days", "3650", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert [row["band"] for row in bands] == ["nothing reached"]
    assert sum(row["contracts"] for row in bands) == plain["contracts"]
    assert sum(row["assets"] for row in bands) == plain["assets"]
    assert payload["totals"]["bands"] == 1


def test_the_reach_bands_say_when_nothing_is_covered(prepared: Run) -> None:
    """A book with no live contract is answered in words."""
    status, out, err = prepared("report", "contract-cover", "--by-band")
    assert status == 0, err
    assert "no live contract covers a machine" in out


def test_the_job_mix_gathers_under_the_promise(prepared: Run) -> None:
    """A book that makes its margin on being woken up is a different business."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-JP1",
        number="INV-JP1",
        rate="100.00",
        paid="98.33",
    )

    status, out, err = prepared("--json", "report", "job-mix", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "job-mix", "--days", "1200", "--by-priority")
    assert status == 0, err
    payload = json.loads(out)
    lines = payload["data"]

    assert [row["priority"] for row in lines] == ["normal"]
    assert sum(row["jobs"] for row in lines) == plain["jobs"]
    assert sum(row["billed_cents"] for row in lines) == plain["billed_cents"]
    assert sum(row["margin_cents"] for row in lines) == plain["margin_cents"]


def test_the_promise_mix_says_when_nothing_closed(prepared: Run) -> None:
    """A window with no closed work is answered in words."""
    status, out, err = prepared("report", "job-mix", "--by-priority")
    assert status == 0, err
    assert "no job was closed in this window" in out


def test_the_price_movements_gather_under_the_supplier(prepared: Run) -> None:
    """Four parts from one place going up a fifth is something to negotiate with."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-P", "--name", "Parts Ltd", "--lead-days", "5"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-P1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "add-location", "--code", "WH-P", "--name", "Store", "--kind", "warehouse"
    )
    assert status == 0, err
    for cost in ("10.00", "14.00"):
        status, _, err = prepared(
            "stock",
            "receive",
            "--part",
            "SKU-P1",
            "--location",
            "WH-P",
            "--quantity",
            "1",
            "--cost",
            cost,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "prices", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "prices", "--days", "1200", "--by-supplier")
    assert status == 0, err
    payload = json.loads(out)
    suppliers = payload["data"]

    assert sum(row["parts"] for row in suppliers) == plain["parts"]
    assert sum(row["dearer"] for row in suppliers) == plain["dearer"]
    assert payload["totals"]["suppliers"] == len(suppliers)


def test_the_supplier_prices_say_when_nothing_arrived_twice(prepared: Run) -> None:
    """A window where nothing arrived twice is answered in words."""
    status, out, err = prepared("report", "prices", "--by-supplier")
    assert status == 0, err
    assert "no part arrived twice in the window" in out


def test_the_warranty_gathers_under_the_kind_of_machine(prepared: Run) -> None:
    """Six chillers out of cover in a quarter is a capital conversation."""
    status, _, err = prepared(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-02",
        "--name",
        "Second chiller",
        "--category",
        "chiller",
        "--warranty-until",
        "2026-03-20",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "warranty", "--as-of", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "warranty", "--as-of", "2026-03-02", "--by-category"
    )
    assert status == 0, err
    payload = json.loads(out)
    kinds = payload["data"]

    assert [row["category"] for row in kinds] == ["chiller"]
    assert kinds[0]["machines"] == plain["ending"]
    assert payload["totals"]["categories"] == 1


def test_the_category_warranty_says_when_nothing_ends(prepared: Run) -> None:
    """A window with no cover ending is answered in words."""
    status, out, err = prepared("report", "warranty", "--by-category")
    assert status == 0, err
    assert "nothing coming out of cover in the window" in out


def test_the_renewals_gather_under_the_account(prepared: Run) -> None:
    """A renewal is won in one conversation with one account, not one contract."""
    _covered_contract(prepared)

    status, out, err = prepared(
        "--json", "report", "renewals", "--days", "365", "--as-of", "2026-12-10"
    )
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "renewals", "--days", "365", "--as-of", "2026-12-10", "--by-customer"
    )
    assert status == 0, err
    payload = json.loads(out)
    accounts = payload["data"]

    assert [row["customer_code"] for row in accounts] == ["ACME"]
    assert accounts[0]["contracts"] == plain["renewals"]
    assert sum(row["value_cents"] for row in accounts) == plain["value_cents"]
    assert payload["totals"]["at_risk"] == plain["at_risk"]


def test_the_account_renewals_say_when_nothing_ends(prepared: Run) -> None:
    """A window with no ending is answered in words."""
    status, out, err = prepared("report", "renewals", "--by-customer")
    assert status == 0, err
    assert "nothing ending in the window" in out


def test_the_retention_gathers_by_the_depth_of_the_silence(prepared: Run) -> None:
    """A month of silence is a nudge and a year of it is a win-back."""
    _reported_job(prepared)
    prepared("customer", "add", "--code", "NEWB", "--name", "Newcomer")

    status, out, err = prepared("--json", "report", "retention", "--until", "2026-04-01")
    assert status == 0, err
    plain = json.loads(out)["data"]
    status, out, err = prepared(
        "--json", "report", "retention", "--by-band", "--until", "2026-04-01"
    )
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["accounts"] for row in bands) == len(plain)
    assert sum(row["billed_cents"] for row in bands) == sum(row["billed_cents"] for row in plain)
    assert payload["totals"]["bands"] == len(bands)


def test_the_quiet_bands_name_the_accounts_never_billed(prepared: Run) -> None:
    """An account that has never bought has no silence to measure, and says so."""
    status, out, err = prepared("report", "retention", "--by-band")
    assert status == 0, err
    assert out.splitlines()[0].startswith("BAND")
    assert "never billed" in out
    assert "bands" in out


def test_the_accounts_gather_by_how_much_is_owed(prepared: Run) -> None:
    """Twenty accounts owing a little is a process; two owing a lot is a decision."""
    prepared("customer", "add", "--code", "BETA", "--name", "Beta Works")

    status, out, err = prepared("--json", "report", "accounts")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "accounts", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["accounts"] for row in bands) == 2
    assert sum(row["owed_cents"] for row in bands) == plain["owed_cents"]
    assert payload["totals"]["bands"] == len(bands)


def test_the_owed_bands_name_the_accounts_that_owe_nothing(prepared: Run) -> None:
    """An account with a clean slate sits in its own band rather than nowhere."""
    status, out, err = prepared("report", "accounts", "--by-band")
    assert status == 0, err
    assert out.splitlines()[0].startswith("BAND")
    assert "nothing owed" in out


def test_the_orders_gather_by_how_late_they_are(prepared: Run) -> None:
    """A dozen orders in one band is a lead time the book has stopped believing."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-L", "--name", "Late Co", "--lead-days", "2"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-L1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "purchase",
        "raise",
        "--number",
        "PO-L1",
        "--supplier",
        "SUP-L",
        "--line",
        "SKU-L1:2:10.00",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "orders", "--on", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "orders", "--on", "2026-03-02", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["orders"] for row in bands) == plain["orders"]
    assert sum(row["value_cents"] for row in bands) == sum(
        row["value_cents"] for row in json.loads(out)["data"]
    )
    assert payload["totals"]["bands"] == len(bands)


def test_the_write_offs_gather_under_the_place(prepared: Run) -> None:
    """A van that loses stock every month is a person; a warehouse is a door."""
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-W1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "add-location", "--code", "WH-W", "--name", "Store", "--kind", "warehouse"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "SKU-W1", "--location", "WH-W", "--quantity", "5"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "count",
        "--part",
        "SKU-W1",
        "--location",
        "WH-W",
        "--counted",
        "3",
        "--note",
        "damaged",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "write-offs", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "write-offs", "--days", "1200", "--by-location")
    assert status == 0, err
    payload = json.loads(out)
    places = payload["data"]

    assert [row["location_code"] for row in places] == ["WH-W"]
    assert places[0]["write_offs"] == plain["write_offs"]
    assert places[0]["cost_cents"] == plain["cost_cents"]


def test_the_variance_gathers_under_the_part(prepared: Run) -> None:
    """A part wrong in three places is one fault, not three."""
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-V1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "15.00",
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "add-location", "--code", "WH-V", "--name", "Store", "--kind", "warehouse"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock", "receive", "--part", "SKU-V1", "--location", "WH-V", "--quantity", "5"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "count",
        "--part",
        "SKU-V1",
        "--location",
        "WH-V",
        "--counted",
        "3",
        "--note",
        "short",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "variance", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "variance", "--days", "1200", "--by-part")
    assert status == 0, err
    payload = json.loads(out)
    parts = payload["data"]

    assert [row["sku"] for row in parts] == ["SKU-V1"]
    assert parts[0]["cost_cents"] == plain["cost_cents"]
    assert parts[0]["places"] == 1


def test_the_dispatch_gathers_the_room_under_the_skill(prepared: Run) -> None:
    """Forty free hours and nobody holding the ticket is no room at all."""
    prepared("technician", "add", "--code", "T-SK", "--name", "Skilled Hand")
    status, _, err = prepared("technician", "skill", "T-SK", "--skill", "f-gas", "--level", "3")
    assert status == 0, err

    status, out, err = prepared("--json", "report", "dispatch")
    assert status == 0, err
    plain = json.loads(out)["data"]
    status, out, err = prepared("--json", "report", "dispatch", "--by-skill")
    assert status == 0, err
    payload = json.loads(out)
    skills = payload["data"]

    assert [row["skill"] for row in skills] == ["f-gas"]
    assert skills[0]["people"] == 1
    assert payload["totals"]["people"] == len(plain["loads"])


def test_the_skill_view_says_when_nobody_is_on_the_rota(prepared: Run) -> None:
    """A day with no technician is answered in words."""
    status, out, err = prepared("report", "dispatch", "--by-skill")
    assert status == 0, err
    assert "nobody is on the rota that day" in out


def test_the_price_list_gathers_under_the_supplier(prepared: Run) -> None:
    """A shelf that sells everything from one place at a twentieth is a buying decision."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-S", "--name", "Shelf Co", "--lead-days", "3"
    )
    assert status == 0, err
    status, _, err = prepared(
        "stock",
        "add-part",
        "--sku",
        "SKU-S1",
        "--name",
        "Bearing",
        "--category",
        "motor",
        "--cost",
        "10.00",
        "--price",
        "10.50",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "price-list")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "price-list", "--by-supplier")
    assert status == 0, err
    payload = json.loads(out)
    suppliers = payload["data"]

    assert sum(row["parts"] for row in suppliers) == plain["parts"]
    assert sum(row["below_cost"] for row in suppliers) == plain["below_cost"]
    assert payload["totals"]["suppliers"] == len(suppliers)


def test_the_given_away_time_gathers_under_the_account(prepared: Run) -> None:
    """Work quietly given away is either a relationship or a contract sold cheap."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-GV", "--name", "Given Hand")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-GV",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "80.00",
        "--unbillable",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "given-away", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "given-away", "--days", "1200", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    accounts = payload["data"]

    assert [row["customer_code"] for row in accounts] == ["ACME"]
    assert sum(row["given_minutes"] for row in accounts) == plain["given_minutes"]
    assert sum(row["given_cents"] for row in accounts) == plain["given_cents"]


def test_the_warranty_gathers_under_the_month_cover_ends(prepared: Run) -> None:
    """The quarter that takes six machines out of cover is the quarter to ask for money."""
    status, _, err = prepared(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "CH-02",
        "--name",
        "Second chiller",
        "--category",
        "chiller",
        "--warranty-until",
        "2026-03-20",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "warranty", "--as-of", "2026-03-02")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared(
        "--json", "report", "warranty", "--as-of", "2026-03-02", "--by-month"
    )
    assert status == 0, err
    payload = json.loads(out)
    months = payload["data"]

    assert [row["month"] for row in months] == ["2026-03"]
    assert months[0]["machines"] == plain["ending"]
    assert payload["totals"]["months"] == 1


def test_the_trouble_gathers_by_how_often_it_came_back(prepared: Run) -> None:
    """Twenty machines seen twice is a plan; three seen six times is three replacements."""
    for code, reported in (("WO-TB1", "2026-03-02T09:00:00Z"), ("WO-TB2", "2026-03-04T09:00:00Z")):
        status, _, err = prepared(
            "workorder",
            "open",
            "--customer",
            "ACME",
            "--site",
            "HQ",
            "--asset",
            "CH-01",
            "--code",
            code,
            "--kind",
            "corrective",
            "--priority",
            "normal",
            "--summary",
            "Same fault",
            "--reported",
            reported,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "trouble", "--days", "1200")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "trouble", "--days", "1200", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["assets"] for row in bands) == plain["assets"]
    assert sum(row["labour_cents"] for row in bands) == plain["labour_cents"]
    assert payload["totals"]["bands"] == len(bands)


def test_the_credit_notes_gather_by_how_much_they_took_off(prepared: Run) -> None:
    """A note a month for a few pounds is a habit; one for a thousand is a wrong quote."""
    prepared("technician", "add", "--code", "T-BILL", "--name", "Bill Booker")
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-CB9",
        number="INV-CB9",
        rate="100.00",
        paid="0.00",
    )
    status, _, err = prepared(
        "invoice",
        "credit",
        "INV-CB9",
        "--credit-number",
        "CN-CB9",
        "--amount",
        "20.00",
        "--reason",
        "goodwill",
        "--issued",
        "2026-03-05",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "credits")
    assert status == 0, err
    plain = json.loads(out)["totals"]
    status, out, err = prepared("--json", "report", "credits", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    bands = payload["data"]

    assert sum(row["amount_cents"] for row in bands) == plain["credited_cents"]
    assert sum(row["tax_cents"] for row in bands) == plain["tax_cents"]
    assert payload["totals"]["bands"] == len(bands)


def test_the_write_offs_gather_under_the_part_that_kept_going(prepared: Run) -> None:
    """One part gone from two rooms is a part to lock up, not two accidents."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "WP-1",
        "--name",
        "Gasket",
        "--category",
        "part",
        "--cost",
        "12.00",
        "--price",
        "24.00",
    )
    prepared(
        "stock", "add-location", "--code", "WH2", "--name", "Second store", "--kind", "warehouse"
    )
    for place in ("WH", "WH2"):
        prepared("stock", "receive", "--part", "WP-1", "--location", place, "--quantity", "8")
        status, _, err = prepared(
            "stock",
            "adjust",
            "--part",
            "WP-1",
            "--location",
            place,
            "--quantity",
            "-2",
            "--note",
            "damaged",
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "write-offs", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "write-offs", "--by-part", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    parts = {row["sku"]: row for row in payload["data"]}

    assert parts["WP-1"]["places"] == 2
    assert parts["WP-1"]["write_offs"] == 2
    assert parts["WP-1"]["units"] == 4
    assert parts["WP-1"]["cost_cents"] == plain["totals"]["cost_cents"]
    assert payload["totals"]["parts"] == 1


def test_the_stocktakes_gather_under_the_reason_written_on_them(prepared: Run) -> None:
    """All damage is a handling problem; all not-found is a door."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "VR-1",
        "--name",
        "Bearing",
        "--category",
        "part",
        "--cost",
        "20.00",
        "--price",
        "40.00",
    )
    prepared("stock", "receive", "--part", "VR-1", "--location", "WH", "--quantity", "12")
    for quantity, note in (("-2", "damaged"), ("-1", "damaged"), ("-3", "not found")):
        status, _, err = prepared(
            "stock",
            "adjust",
            "--part",
            "VR-1",
            "--location",
            "WH",
            "--quantity",
            quantity,
            "--note",
            note,
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "variance", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "variance", "--by-reason", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    reasons = {row["reason"]: row for row in payload["data"]}

    assert reasons["damaged"]["units"] == -3
    assert reasons["damaged"]["cost_cents"] == -6000
    assert reasons["not found"]["cost_cents"] == -6000
    assert payload["totals"]["counts"] == 3
    assert payload["totals"]["cost_cents"] == plain["totals"]["cost_cents"]


def test_the_late_money_gathers_under_the_month_it_was_due(prepared: Run) -> None:
    """The age page says how bad the money is; the month page says where collecting stopped."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-98", "--name", "Mona Fahmy")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-98",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    complete_on(prepared, "2026-03-02", "WO-1", "done")
    prepared("invoice", "workorder", "WO-1", "--number", "INV-MON", "--tax-rate", "0")
    prepared("invoice", "issue", "INV-MON", "--on", "2026-03-02")

    status, out, err = prepared("--json", "report", "overdue", "--until", "2026-06-01")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared(
        "--json", "report", "overdue", "--by-month", "--until", "2026-06-01"
    )
    assert status == 0, err
    payload = json.loads(out)
    months = payload["data"]

    assert len(months) == 1
    assert months[0]["month"] == "2026-04"
    assert months[0]["invoices"] == len(plain["data"])
    assert months[0]["outstanding_cents"] == plain["totals"]["outstanding_cents"]
    assert payload["totals"]["outstanding_cents"] == plain["totals"]["outstanding_cents"]


def test_the_crew_hours_gather_under_the_month_they_were_booked(prepared: Run) -> None:
    """A per-person page says who is busy; the month page says which month paid."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-MON", "--name", "Hoda Amin")
    prepared("workorder", "start", "WO-1")
    for start, end in (
        ("2026-03-02T09:00:00Z", "2026-03-02T11:00:00Z"),
        ("2026-04-06T09:00:00Z", "2026-04-06T12:00:00Z"),
    ):
        status, _, err = prepared(
            "workorder",
            "hours",
            "WO-1",
            "--technician",
            "T-MON",
            "--from",
            start,
            "--to",
            end,
            "--rate",
            "80.00",
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "crew", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "crew", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)
    months = {row["month"]: row for row in payload["data"]}

    assert set(months) == {"2026-03", "2026-04"}
    assert months["2026-03"]["minutes"] == 120
    assert months["2026-04"]["minutes"] == 180
    assert months["2026-04"]["billable_bp"] == 10000
    assert sum(row["minutes"] for row in payload["data"]) == plain["totals"]["minutes"]
    assert sum(row["value_cents"] for row in payload["data"]) == plain["totals"]["value_cents"]


def test_the_missing_bills_gather_under_the_month_they_closed(prepared: Run) -> None:
    """A month where the invoice run was skipped reads as one line, not six jobs."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-UM", "--name", "Nabil Rashad")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-UM",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "belt changed")

    status, out, err = prepared("--json", "report", "unbilled", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "unbilled", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["month"] == "2026-12"
    assert row["jobs"] == 1
    assert row["at_stake_cents"] == plain["totals"]["at_stake_cents"]
    assert payload["totals"]["jobs"] == plain["totals"]["jobs"]


def test_the_deliveries_gather_under_the_month_they_arrived(prepared: Run) -> None:
    """A supplier average hides the month where nothing arrived inside the promise."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-M", "--name", "Monthly Co", "--lead-days", "3"
    )
    assert status == 0, err
    prepared("stock", "add-location", "--code", "WH-M", "--name", "Store", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "MTH-1",
        "--name",
        "Bolt",
        "--category",
        "fixing",
        "--cost",
        "4.00",
        "--price",
        "8.00",
    )
    for number, day in (("PO-MA", "2026-03-01"), ("PO-MB", "2026-04-02")):
        status, _, err = prepared(
            "purchase", "raise", "--supplier", "SUP-M", "--number", number, "--line", "MTH-1:2:4.00"
        )
        assert status == 0, err
        status, _, err = prepared("purchase", "send", number, "--on", day)
        assert status == 0, err
        status, _, err = prepared("purchase", "receive", number, "--location", "WH-M")
        assert status == 0, err

    status, out, err = prepared("--json", "report", "lead-times", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "lead-times", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["orders"] for row in payload["data"]) == plain["totals"]["orders"]
    assert payload["totals"]["orders"] == plain["totals"]["orders"]
    for row in payload["data"]:
        assert 0 <= row["on_time_bp"] <= 10000


def test_the_contract_margins_gather_under_the_account(prepared: Run) -> None:
    """Three contracts that each look fine and together lose money are one account."""
    status, out, err = prepared("--json", "report", "margins", "--by-customer")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["customers"] == 0

    _covered_contract(prepared)
    status, out, err = prepared("--json", "report", "margins", "--days", "3650", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)
    accounts = payload["data"]

    assert sum(row["contracts"] for row in accounts) == payload["totals"]["contracts"]
    assert payload["totals"]["margin_cents"] == sum(row["margin_cents"] for row in accounts)
    assert payload["totals"]["customers"] == len(accounts)
    for row in accounts:
        assert row["margin_bp"] == (
            0
            if row["billed_cents"] == 0
            else round(10000 * row["margin_cents"] / row["billed_cents"])
        )


def test_the_losses_gather_under_the_month_they_were_written_off(prepared: Run) -> None:
    """One month of losses is a count that went wrong, not a slow leak."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "WM-1",
        "--name",
        "Washer",
        "--category",
        "part",
        "--cost",
        "6.00",
        "--price",
        "12.00",
    )
    prepared("stock", "receive", "--part", "WM-1", "--location", "WH", "--quantity", "10")
    for quantity in ("-2", "-3"):
        status, _, err = prepared(
            "stock",
            "adjust",
            "--part",
            "WM-1",
            "--location",
            "WH",
            "--quantity",
            quantity,
            "--note",
            "damaged",
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "write-offs", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "write-offs", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["write_offs"] == 2
    assert row["units"] == 5
    assert row["cost_cents"] == plain["totals"]["cost_cents"]
    assert payload["totals"]["months"] == 1


def test_the_shelf_traffic_gathers_under_the_month_it_moved(prepared: Run) -> None:
    """Half the usual traffic is work issued off the books; twice of it is a stocktake."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "SM-1",
        "--name",
        "Seal kit",
        "--category",
        "part",
        "--cost",
        "9.00",
        "--price",
        "18.00",
    )
    prepared("stock", "receive", "--part", "SM-1", "--location", "WH", "--quantity", "10")
    prepared("stock", "receive", "--part", "SM-1", "--location", "WH", "--quantity", "4")

    status, out, err = prepared("--json", "report", "stock-moves", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "stock-moves", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["moves"] for row in payload["data"]) == plain["totals"]["moves"]
    assert sum(row["quantity"] for row in payload["data"]) == plain["totals"]["quantity"]
    assert payload["totals"]["months"] == len(payload["data"])


def test_the_stocktakes_gather_under_the_month_they_happened(prepared: Run) -> None:
    """One month of shrinkage is a bad count; every month of it is a leak."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "VM-1",
        "--name",
        "Valve",
        "--category",
        "part",
        "--cost",
        "15.00",
        "--price",
        "30.00",
    )
    prepared("stock", "receive", "--part", "VM-1", "--location", "WH", "--quantity", "9")
    for quantity in ("-1", "-2"):
        status, _, err = prepared(
            "stock",
            "adjust",
            "--part",
            "VM-1",
            "--location",
            "WH",
            "--quantity",
            quantity,
            "--note",
            "count",
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "variance", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "variance", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert len(payload["data"]) == 1
    row = payload["data"][0]
    assert row["counts"] == 2
    assert row["units"] == -3
    assert row["cost_cents"] == plain["totals"]["cost_cents"]
    assert payload["totals"]["months"] == 1


def test_the_time_given_away_gathers_under_the_month_it_was_worked(prepared: Run) -> None:
    """A month that stands out is a job nobody billed, not a rate card problem."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-GM", "--name", "Sherif Adel")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-GM",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "90.00",
        "--unbillable",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "given-away", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "given-away", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert plain["totals"]["given_minutes"] == 120
    assert sum(row["given_minutes"] for row in payload["data"]) == plain["totals"]["given_minutes"]
    assert sum(row["given_cents"] for row in payload["data"]) == plain["totals"]["given_cents"]
    assert payload["totals"]["months"] == 1


def test_the_supplier_scores_gather_under_the_month_ordered(prepared: Run) -> None:
    """A month where half the deliveries ran late is a promise that did not hold."""
    status, _, err = prepared(
        "purchase", "add-supplier", "--code", "SUP-S", "--name", "Score Co", "--lead-days", "3"
    )
    assert status == 0, err
    prepared("stock", "add-location", "--code", "WH-S", "--name", "Store", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "SCR-1",
        "--name",
        "Switch",
        "--category",
        "part",
        "--cost",
        "7.00",
        "--price",
        "14.00",
    )
    status, _, err = prepared(
        "purchase", "raise", "--supplier", "SUP-S", "--number", "PO-S", "--line", "SCR-1:2:7.00"
    )
    assert status == 0, err
    prepared("purchase", "send", "PO-S", "--on", "2026-03-04")
    prepared("purchase", "receive", "PO-S", "--location", "WH-S")

    status, out, err = prepared("--json", "report", "supplier-score", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared(
        "--json", "report", "supplier-score", "--by-month", "--days", "3650"
    )
    assert status == 0, err
    payload = json.loads(out)

    assert plain["totals"]["suppliers"] == 1
    assert sum(row["orders"] for row in payload["data"]) == 1
    assert sum(row["ordered_cents"] for row in payload["data"]) == plain["totals"]["ordered_cents"]
    assert payload["totals"]["months"] == 1
    assert payload["data"][0]["arrived"] == 1


def test_the_closures_gather_under_the_month_they_happened(prepared: Run) -> None:
    """A month where a fifth of the closures came back is a month the fixes did not hold."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-FX", "--name", "Rania Kamal")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-FX",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:00:00Z",
        "--rate",
        "75.00",
    )
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "fixed")

    status, out, err = prepared("--json", "report", "fixes", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "fixes", "--by-month", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["closed"] for row in payload["data"]) == plain["totals"]["closed"]
    assert payload["totals"]["months"] == len(payload["data"])
    for row in payload["data"]:
        assert row["stuck_bp"] == (
            0
            if row["closed"] == 0
            else round(10000 * (row["closed"] - row["reopened"]) / row["closed"])
        )


def test_the_worked_days_gather_under_the_month_they_fell_in(prepared: Run) -> None:
    """A month with half the usual days is holidays, or a day nobody wrote down."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-DM", "--name", "Ayman Zaki")
    prepared("workorder", "start", "WO-1")
    for start, end in (
        ("2026-03-02T09:00:00Z", "2026-03-02T11:00:00Z"),
        ("2026-03-03T09:00:00Z", "2026-03-03T10:00:00Z"),
        ("2026-04-06T09:00:00Z", "2026-04-06T12:00:00Z"),
    ):
        status, _, err = prepared(
            "workorder",
            "hours",
            "WO-1",
            "--technician",
            "T-DM",
            "--from",
            start,
            "--to",
            end,
            "--rate",
            "70.00",
        )
        assert status == 0, err

    status, out, err = prepared("--json", "report", "technician-days", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared(
        "--json", "report", "technician-days", "--by-month", "--days", "3650"
    )
    assert status == 0, err
    payload = json.loads(out)
    months = {row["month"]: row for row in payload["data"]}

    assert months["2026-03"]["days"] == 2
    assert months["2026-04"]["days"] == 1
    assert months["2026-03"]["minutes"] == 180
    assert sum(row["minutes"] for row in payload["data"]) == plain["totals"]["minutes"]
    assert payload["totals"]["months"] == 2


def test_the_outlook_gathers_under_the_month_it_falls_in(prepared: Run) -> None:
    """A month where the buying is larger than the billing is the book funding the buying."""
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-OM",
        number="INV-OM",
        rate="150.00",
        paid="0.00",
    )

    status, out, err = prepared("--json", "report", "outlook", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "outlook", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["in_cents"] for row in payload["data"]) == plain["totals"]["in_cents"]
    assert sum(row["out_cents"] for row in payload["data"]) == plain["totals"]["out_cents"]
    assert payload["totals"]["net_cents"] == plain["totals"]["net_cents"]
    assert payload["totals"]["months"] == len(payload["data"])


def test_the_promises_gather_under_the_account_they_were_made_to(prepared: Run) -> None:
    """An account missed twice as often as the rest is a promise nobody can staff."""
    status, out, err = prepared("--json", "report", "promises", "--by-customer", "--days", "3650")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["data"] == []
    assert empty["totals"]["customers"] == 0

    _covered_contract(prepared)
    _reported_job(prepared)
    status, out, err = prepared("--json", "report", "promises", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "promises", "--days", "3650", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["promised"] for row in payload["data"]) == plain["totals"]["promised"]
    assert payload["totals"]["promised"] == plain["totals"]["promised"]
    assert payload["totals"]["customers"] == len(payload["data"])
    for row in payload["data"]:
        assert row["kept_bp"] == round(10000 * row["kept"] / row["promised"])


def test_the_answering_speed_gathers_under_the_account_that_rang(prepared: Run) -> None:
    """A penalty clause reads the account, not the priority."""
    _reported_job(prepared)

    status, out, err = prepared("--json", "report", "response", "--days", "365")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "response", "--days", "365", "--by-customer")
    assert status == 0, err
    payload = json.loads(out)

    assert [row["customer_code"] for row in payload["data"]] == ["ACME"]
    assert payload["totals"]["customers"] == 1
    row = payload["data"][0]
    assert row["jobs"] == 1
    assert row["promised_minutes"] == 0
    assert row["late"] == 0
    assert plain["ok"] is True


def test_the_return_visits_gather_under_the_month_the_job_came_in(prepared: Run) -> None:
    """A month where a fifth of the jobs came back is bad parts or new people."""
    _reported_job(prepared)
    prepared("workorder", "start", "WO-1")
    prepared("workorder", "complete", "WO-1", "--note", "fixed")

    status, out, err = prepared("--json", "report", "callbacks", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "callbacks", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["callbacks"] == plain["totals"]["callbacks"]
    assert payload["totals"]["months"] == 1
    row = payload["data"][0]
    assert row["jobs"] == 1
    assert row["callbacks"] == 0
    assert row["rate_bp"] == 0


def test_the_accounts_gather_under_the_month_they_last_bought(prepared: Run) -> None:
    """Accounts whose last invoice all fall in one month left together."""
    _billed_customer(
        prepared,
        customer="ACME",
        site="HQ",
        asset="CH-01",
        order="WO-RT",
        number="INV-RT",
        rate="80.00",
        paid="0.00",
    )

    status, out, err = prepared("--json", "report", "retention", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "retention", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    billed = [row for row in plain["data"] if row["last_invoice_on"] is not None]
    assert payload["totals"]["accounts"] == len(billed)
    assert payload["totals"]["months"] == len(payload["data"])


def test_the_closed_work_gathers_under_the_month_it_closed(prepared: Run) -> None:
    """A month that billed the same and left less is a price list losing ground."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-JM", "--name", "Hala Nabil")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-JM",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "done")

    status, out, err = prepared("--json", "report", "job-mix", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "job-mix", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["jobs"] for row in payload["data"]) == plain["totals"]["jobs"]
    assert sum(row["billed_cents"] for row in payload["data"]) == plain["totals"]["billed_cents"]
    assert payload["totals"]["months"] == len(payload["data"])
    for row in payload["data"]:
        assert row["margin_cents"] == (
            row["billed_cents"] - row["parts_cost_cents"] - row["labour_value_cents"]
        )


def test_the_receipts_gather_under_the_month_they_arrived(prepared: Run) -> None:
    """A general rise across the buying is not one bad line."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "PM-1",
        "--name",
        "Pump seal",
        "--category",
        "part",
        "--cost",
        "10.00",
        "--price",
        "20.00",
    )
    prepared("stock", "receive", "--part", "PM-1", "--location", "WH", "--quantity", "4")

    status, out, err = prepared("--json", "report", "prices", "--days", "3650")
    assert status == 0, err
    status, out, err = prepared("--json", "report", "prices", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["months"] == 1
    row = payload["data"][0]
    assert row["receipts"] == 1
    assert row["units"] == 4
    assert row["spend_cents"] == 4000
    assert row["average_cents"] == 1000


def test_the_open_quotes_gather_under_the_month_they_were_priced(prepared: Run) -> None:
    """A month carrying a third of the pipeline is a month nobody followed up."""
    status, _, err = prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-MO",
        "--line",
        "labour:Strip down:2:85.00",
        "--valid-until",
        "2099-01-01",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "quote-age")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "quote-age", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert sum(row["quotes"] for row in payload["data"]) == plain["totals"]["quotes"]
    assert sum(row["amount_cents"] for row in payload["data"]) == plain["totals"]["amount_cents"]
    assert payload["totals"]["months"] == len(payload["data"])


def test_the_consumption_gathers_under_the_month_it_happened(prepared: Run) -> None:
    """A month that consumed twice the usual is a month of breakdowns."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "ST-1",
        "--name",
        "Contactor",
        "--category",
        "electrical",
        "--cost",
        "25.00",
        "--price",
        "50.00",
    )
    prepared("stock", "receive", "--part", "ST-1", "--location", "WH", "--quantity", "6")
    _reported_job(prepared)
    prepared("workorder", "start", "WO-1")
    status, out, err = prepared(
        "--json",
        "stock",
        "reserve",
        "--work-order",
        "WO-1",
        "--part",
        "ST-1",
        "--location",
        "WH",
        "--quantity",
        "2",
    )
    assert status == 0, err
    status, _, err = prepared("stock", "issue", json.loads(out)["data"]["id"])
    assert status == 0, err

    status, out, err = prepared("--json", "report", "stock-turn", "--days", "3650")
    assert status == 0, err
    status, out, err = prepared("--json", "report", "stock-turn", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["months"] == 1
    row = payload["data"][0]
    assert row["quantity"] == 2
    assert row["issued_cents"] == 5000


def test_the_money_moved_gathers_under_the_account(prepared: Run) -> None:
    """The method page is the reconciliation; the account page is the collection list."""
    status, out, err = prepared("--json", "report", "methods")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared("--json", "report", "methods", "--by-customer")
    assert status == 0, err
    empty = json.loads(out)
    assert empty["totals"]["in_cents"] == plain["totals"]["in_cents"]
    assert empty["totals"]["out_cents"] == plain["totals"]["out_cents"]
    assert empty["totals"]["accounts"] == len(
        {(row["customer_code"], row["method"]) for row in empty["data"]}
    )


def test_the_scorecard_gathers_under_the_month(prepared: Run) -> None:
    """A month whose hours held up while the billable share fell changed shape."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-SM", "--name", "Adel Sobhy")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-SM",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "done")

    status, out, err = prepared("--json", "report", "scorecard", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    months = {row["month"]: row for row in payload["data"]}
    labour = months["2026-03"]
    assert labour["minutes"] == 120
    assert labour["billable_bp"] == 10000
    assert labour["per_hour_cents"] == 8500
    closed = [row for row in payload["data"] if row["closed"] == 1]
    assert len(closed) == 1
    assert closed[0]["stuck_bp"] == 10000
    assert payload["totals"]["closed"] == 1


def test_the_corrective_work_gathers_under_the_month(prepared: Run) -> None:
    """A month with twice the corrective visits is a heatwave or a bad batch."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-TM", "--name", "Osama Adel")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-TM",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "80.00",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "trouble", "--days", "3650", "--by-month")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["months"] == 1
    row = payload["data"][0]
    assert row["month"] == "2026-03"
    assert row["visits"] == 1
    assert row["machines"] == 1
    assert row["labour_minutes"] == 120
    assert row["labour_cents"] == 960000


def test_the_visits_gather_under_the_month_the_work_closed(prepared: Run) -> None:
    """A year of visits in one month is a contract swept at renewal."""
    _covered_contract(prepared)
    _reported_job(prepared)
    prepared("workorder", "start", "WO-1")
    prepared("workorder", "complete", "WO-1", "--note", "serviced")

    status, out, err = prepared(
        "--json", "report", "contract-cover", "--days", "3650", "--by-month"
    )
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["months"] == 1
    row = payload["data"][0]
    assert row["visits"] == 1
    assert row["machines"] == 1


def test_the_parts_heavy_jobs_gather_under_the_account(prepared: Run) -> None:
    """An account whose work is a parts business is a price list to change."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "PPC-1",
        "--name",
        "Compressor",
        "--category",
        "part",
        "--cost",
        "100.00",
        "--price",
        "150.00",
    )
    prepared("stock", "receive", "--part", "PPC-1", "--location", "WH", "--quantity", "2")
    _reported_job(prepared)
    prepared("workorder", "start", "WO-1")
    status, out, err = prepared(
        "--json",
        "stock",
        "reserve",
        "--work-order",
        "WO-1",
        "--part",
        "PPC-1",
        "--location",
        "WH",
        "--quantity",
        "1",
    )
    assert status == 0, err
    status, _, err = prepared("stock", "issue", json.loads(out)["data"]["id"])
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "compressor replaced")

    status, out, err = prepared("--json", "report", "parts-per-job", "--days", "3650")
    assert status == 0, err
    plain = json.loads(out)
    status, out, err = prepared(
        "--json", "report", "parts-per-job", "--days", "3650", "--by-customer"
    )
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["jobs"] == plain["totals"]["jobs"]
    assert payload["totals"]["parts_cost_cents"] == plain["totals"]["parts_cost_cents"]
    assert [row["customer_code"] for row in payload["data"]] == ["ACME"]
    row = payload["data"][0]
    assert row["jobs"] == 1
    assert row["parts_cost_cents"] == 10000


def test_the_receipts_gather_by_size(prepared: Run) -> None:
    """Every small receipt carries a fee, and the count of them is the cost."""
    status, out, err = prepared("--json", "report", "payments", "--by-band")
    assert status == 0, err
    payload = json.loads(out)
    assert payload["data"] == []
    assert payload["totals"]["bands"] == 0
    assert payload["totals"]["payments"] == 0


def test_the_booked_hours_gather_under_the_skill(prepared: Run) -> None:
    """Free hours nobody can sell are not room at all."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-SK", "--name", "Bassem Adel")
    status, _, err = prepared("technician", "skill", "T-SK", "--skill", "chillers", "--level", "3")
    assert status == 0, err
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-SK",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "95.00",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "crew", "--days", "3650", "--by-skill")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["skills"] == 1
    row = payload["data"][0]
    assert row["skill"] == "chillers"
    assert row["people"] == 1
    assert row["minutes"] == 120
    assert row["value_cents"] == 19000


def test_the_parts_held_for_a_job_are_named_with_their_age(prepared: Run) -> None:
    """A reservation freezes the shelf the moment it is made, not when it is issued."""
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared(
        "stock",
        "add-part",
        "--sku",
        "HS-1",
        "--name",
        "Fan motor",
        "--category",
        "part",
        "--cost",
        "60.00",
        "--price",
        "120.00",
    )
    prepared("stock", "receive", "--part", "HS-1", "--location", "WH", "--quantity", "4")
    _reported_job(prepared)
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "stock",
        "reserve",
        "--work-order",
        "WO-1",
        "--part",
        "HS-1",
        "--location",
        "WH",
        "--quantity",
        "2",
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "held-stock")
    assert status == 0, err
    payload = json.loads(out)

    assert payload["totals"]["lines"] == 1
    assert payload["totals"]["quantity"] == 2
    assert payload["totals"]["cost_cents"] == 12000
    row = payload["data"][0]
    assert row["sku"] == "HS-1"
    assert row["work_order_code"] == "WO-1"
    assert row["days_held"] == 0


def test_a_job_cannot_be_reported_a_year_ahead(prepared: Run) -> None:
    """A year typed wrong makes a job that is never late and answers a promise nobody made."""
    status, _out, err = prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--asset",
        "CH-01",
        "--code",
        "WO-FUT",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "chiller tripped",
        "--reported",
        "2030-01-01T09:00:00Z",
    )
    assert status != 0
    assert "a month ahead" in err


def test_the_first_time_rate_says_which_closures_came_back(prepared: Run) -> None:
    """A job attended twice is a visit the business paid for twice."""
    _reported_job(prepared)
    prepared("technician", "add", "--code", "T-FT", "--name", "Maha Sabry")
    prepared("workorder", "start", "WO-1")
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1",
        "--technician",
        "T-FT",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    prepared("workorder", "complete", "WO-1", "--note", "fixed")
    status, _, err = prepared(
        "workorder", "follow-up", "WO-1", "--code", "WO-BACK", "--summary", "same fault again"
    )
    assert status == 0, err

    status, out, err = prepared("--json", "report", "first-time-fix", "--days", "3650")
    assert status == 0, err
    payload = json.loads(out)

    row = payload["data"][0]
    assert row["code"] == "T-FT"
    assert row["jobs"] == 1
    assert row["came_back"] == 1
    assert row["first_time_bp"] == 0
    assert payload["totals"]["came_back"] == 1


def test_a_quote_whose_price_lapsed_cannot_be_accepted(prepared: Run) -> None:
    """A yes to a price that stopped standing is a yes to something nobody offered."""
    status, _, err = prepared(
        "quote",
        "raise",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--number",
        "Q-LAPSE",
        "--line",
        "labour:Strip down:1:85.00",
        "--valid-until",
        "2020-01-01",
    )
    assert status == 0, err
    prepared("quote", "send", "Q-LAPSE")

    status, _out, err = prepared("quote", "accept", "Q-LAPSE", "--work-order", "WO-LAPSE")
    assert status != 0
    assert "stopped standing" in err
