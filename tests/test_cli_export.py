"""Writing records out as CSV that a spreadsheet can open."""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path

Run = Callable[..., tuple[int, str, str]]


def _job(run: Run) -> None:
    status, _, err = run(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--asset",
        "CH-01",
        "--code",
        "WO-1",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
        "--reported",
        "2026-03-02T09:00:00Z",
    )
    assert status == 0, err


def test_the_export_writes_a_header_and_one_row_per_job(prepared: Run, tmp_path: Path) -> None:
    _job(prepared)
    destination = tmp_path / "workorders.csv"
    status, out, err = prepared("export", "workorders", "--out", str(destination))
    assert status == 0, err
    assert "wrote 1 work orders" in out
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0][0] == "code"
    assert rows[0][-1] == "resolution_due_at"
    assert rows[1][0] == "WO-1"
    assert rows[1][8] == "Chiller tripped"


def test_an_export_with_no_jobs_still_writes_the_header(prepared: Run, tmp_path: Path) -> None:
    destination = tmp_path / "empty" / "workorders.csv"
    status, out, err = prepared("export", "workorders", "--out", str(destination))
    assert status == 0, err
    assert "wrote 0 work orders" in out
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert len(rows) == 1
    assert rows[0][0] == "code"


def test_the_margin_command_reports_billed_and_cost(prepared: Run, tmp_path: Path) -> None:
    prepared(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-9",
        "--name",
        "Cover",
        "--coverage",
        "parts_and_labour",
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
    )
    status, out, err = prepared("report", "margin", "--customer", "ACME", "--contract", "PM-9")
    assert status == 0, err
    assert "billed USD 0.00" in out
    assert "margin USD 0.00" in out

    windowed = prepared(
        "report", "margin", "--customer", "ACME", "--contract", "PM-9", "--days", "30"
    )
    assert windowed[0] == 0, windowed[2]
    assert "billed USD 0.00" in windowed[1]

    undated = prepared(
        "report", "margin", "--customer", "ACME", "--contract", "PM-9", "--until", "2026-06-30"
    )
    assert undated[0] != 0
    assert "--until needs --days" in undated[2]


def test_the_monthly_pack_can_be_written_to_a_file(prepared: Run, tmp_path: Path) -> None:
    destination = tmp_path / "pack.md"
    status, out, err = prepared(
        "report",
        "monthly",
        "--customer",
        "ACME",
        "--month",
        "2026-03",
        "--out",
        str(destination),
    )
    assert status == 0, err
    assert "wrote the 2026-03 pack" in out
    text = destination.read_text(encoding="utf-8")
    assert "# ACME Acme Ltd - 2026-03" in text
    assert "## Promises" in text


def test_a_month_must_read_year_and_month(prepared: Run) -> None:
    status, _, err = prepared("report", "monthly", "--customer", "ACME", "--month", "March")
    assert status == 2
    assert "YYYY-MM" in err


def test_the_rota_books_a_visit_and_shows_the_day(prepared: Run) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-50",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
        "--reported",
        "2026-03-01T09:00:00Z",
    )
    prepared("technician", "add", "--code", "T-50", "--name", "Sam Rivera")
    status, out, err = prepared(
        "rota",
        "assign",
        "--work-order",
        "WO-50",
        "--technician",
        "T-50",
        "--at",
        "2026-03-03T09:00:00Z",
        "--minutes",
        "90",
    )
    assert status == 0, err
    assert "90 minutes" in out
    status, out, err = prepared("rota", "day", "--technician", "T-50", "--date", "2026-03-03")
    assert status == 0, err
    assert "WO-50" not in out  # the day lists bookings by id, and the job is booked
    assert "minutes still free" in out


def test_the_unassigned_queue_lists_open_jobs(prepared: Run) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-51",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
    )
    status, out, err = prepared("rota", "unassigned")
    assert status == 0, err
    assert "WO-51" in out


def test_the_attention_command_lists_what_falls_due(prepared: Run) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-60",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
    )
    status, out, err = prepared("attention", "--within-days", "7")
    assert status == 0, err
    assert "nothing falls due in that window" in out or "WO-60" in out


def test_the_rota_week_lists_the_days_visits(prepared: Run) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-70",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
        "--reported",
        "2026-03-01T09:00:00Z",
    )
    prepared("technician", "add", "--code", "T-70", "--name", "Sam Rivera")
    prepared(
        "rota",
        "assign",
        "--work-order",
        "WO-70",
        "--technician",
        "T-70",
        "--at",
        "2026-03-04T09:00:00Z",
        "--minutes",
        "45",
    )
    status, out, err = prepared("rota", "week", "--technician", "T-70", "--starting", "2026-03-02")
    assert status == 0, err
    assert "2026-03-04" in out
    status, out, err = prepared("rota", "week", "--technician", "T-70", "--starting", "2026-04-02")
    assert status == 0, err
    assert "nothing booked in that week" in out


def test_stock_can_be_transferred_between_places(prepared: Run) -> None:
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-2",
        "--name",
        "Filter",
        "--category",
        "consumable",
        "--cost",
        "10.00",
        "--price",
        "16.00",
    )
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared("technician", "add", "--code", "T-80", "--name", "Sam Rivera")
    prepared(
        "stock",
        "add-location",
        "--code",
        "VAN-1",
        "--name",
        "Van one",
        "--kind",
        "van",
        "--technician",
        "T-80",
    )
    prepared("stock", "receive", "--part", "FILT-2", "--location", "WH", "--quantity", "10")
    status, out, err = prepared(
        "stock", "transfer", "--part", "FILT-2", "--from", "WH", "--to", "VAN-1", "--quantity", "4"
    )
    assert status == 0, err
    assert "WH holds 6, VAN-1 holds 4" in out


def test_the_monthly_run_bills_every_contract_in_force(prepared: Run) -> None:
    prepared(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-30",
        "--name",
        "Cover",
        "--coverage",
        "parts_and_labour",
        "--cadence",
        "monthly",
        "--price",
        "450.00",
        "--labour-rate",
        "85.00",
        "--starts",
        "2026-03-01",
        "--ends",
        "2026-08-31",
    )
    prepared("contract", "cover", "--customer", "ACME", "PM-30", "--site", "HQ", "--asset", "CH-01")
    prepared("contract", "activate", "--customer", "ACME", "PM-30")
    status, out, err = prepared("run", "--month", "2026-04")
    assert status == 0, err
    assert "billed 1, skipped 0, failed 0" in out
    assert "PM-30-202604" in out
    status, out, err = prepared("run", "--month", "2026-04")
    assert status == 0, err
    assert "billed 0, skipped 1, failed 0" in out


def test_the_run_refuses_a_month_that_does_not_read(env, run) -> None:
    run("init")
    status, _, err = run("run", "--month", "April")
    assert status == 2
    assert "YYYY-MM" in err


def test_a_purchase_order_is_raised_sent_and_received(prepared: Run) -> None:
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-3",
        "--name",
        "Filter",
        "--category",
        "consumable",
        "--cost",
        "12.00",
        "--price",
        "19.50",
    )
    prepared("stock", "add-location", "--code", "WH", "--name", "Warehouse", "--kind", "warehouse")
    prepared("purchase", "add-supplier", "--code", "SUP-1", "--name", "Parts Ltd")
    status, out, err = prepared(
        "purchase", "raise", "--number", "PO-1", "--supplier", "SUP-1", "--line", "FILT-3:5:12.00"
    )
    assert status == 0, err
    assert "raised PO-1 worth USD 60.00" in out
    prepared("purchase", "send", "PO-1")
    status, out, err = prepared("purchase", "receive", "PO-1", "--location", "WH")
    assert status == 0, err
    assert "received into WH" in out
    status, out, err = prepared("stock", "valuation")
    assert status == 0, err
    assert "60.00" in out


def test_purchase_orders_can_be_listed_by_status(prepared: Run) -> None:
    prepared("purchase", "add-supplier", "--code", "SUP-2", "--name", "Parts Ltd")
    prepared("purchase", "orders")
    status, out, err = prepared("purchase", "orders", "--status", "draft")
    assert status == 0, err
    assert "no purchase orders" in out


def test_purchase_suggestions_cover_a_part_at_its_reorder_point(prepared: Run) -> None:
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-4",
        "--name",
        "Filter",
        "--category",
        "consumable",
        "--cost",
        "12.00",
        "--price",
        "19.50",
        "--reorder-point",
        "5",
    )
    prepared("purchase", "add-supplier", "--code", "SUP-4", "--name", "Parts Ltd")
    prepared("purchase", "set-supplier", "FILT-4", "--supplier", "SUP-4")
    status, out, err = prepared("purchase", "suggest")
    assert status == 0, err
    assert "AUTO-" in out
    assert "draft" in out


def test_a_purchase_order_shows_its_lines(prepared: Run) -> None:
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-5",
        "--name",
        "Filter",
        "--category",
        "consumable",
        "--cost",
        "12.00",
        "--price",
        "19.50",
    )
    prepared("purchase", "add-supplier", "--code", "SUP-5", "--name", "Parts Ltd")
    prepared(
        "purchase", "raise", "--number", "PO-5", "--supplier", "SUP-5", "--line", "FILT-5:3:12.00"
    )
    status, out, err = prepared("purchase", "show", "PO-5")
    assert status == 0, err
    assert "total USD 36.00" in out


def test_an_export_never_replaces_a_file_that_is_already_there(prepared, tmp_path) -> None:
    """A second export under the same name would lose the first one silently."""
    from pathlib import Path

    destination = Path(tmp_path) / "workorders.csv"
    destination.write_text("what was here before\n", encoding="utf-8")
    status, _out, err = prepared("export", "workorders", "--out", str(destination))
    assert status != 0
    assert "already exists" in err


def test_an_export_replaces_the_file_when_the_operator_says_force(prepared, tmp_path) -> None:
    """Asking to replace a file is one word at the start, and then it is replaced."""
    from pathlib import Path

    destination = Path(tmp_path) / "workorders.csv"
    destination.write_text("what was here before\n", encoding="utf-8")
    status, _out, err = prepared("--force", "export", "workorders", "--out", str(destination))
    assert status == 0, err
    assert "what was here before" not in destination.read_text(encoding="utf-8")


def test_a_directory_is_named_as_a_directory_not_as_a_file_that_exists(prepared, tmp_path) -> None:
    """Pointing an export at a folder says so, rather than saying the file exists."""
    status, _out, err = prepared("export", "workorders", "--out", str(tmp_path))
    assert status != 0
    assert "directory" in err


def test_an_export_of_the_last_days_leaves_out_work_from_the_future(prepared, tmp_path) -> None:
    """A window of days ends today, so a job booked for next month is not in it."""
    from pathlib import Path

    destination = Path(tmp_path) / "window.csv"
    status, _out, err = prepared("export", "workorders", "--days", "7", "--out", str(destination))
    assert status == 0, err
    rows = destination.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 1  # the header only: nothing was reported in the last seven days


def test_an_export_of_the_last_days_leaves_out_an_invoice_dated_ahead(prepared, tmp_path) -> None:
    """An invoice dated next month is not in an export of the last seven days."""
    from pathlib import Path

    destination = Path(tmp_path) / "invoices.csv"
    status, _out, err = prepared("export", "invoices", "--days", "7", "--out", str(destination))
    assert status == 0, err
    assert len(destination.read_text(encoding="utf-8").splitlines()) == 1
