"""Text output: the tables and sentences an operator actually reads."""

from __future__ import annotations

import re
from collections.abc import Callable

Run = Callable[..., tuple[int, str, str]]


def test_an_empty_list_says_so_plainly(run: Run) -> None:
    run("init")
    status, out, _ = run("customer", "list")
    assert status == 0
    assert out.strip() == "no customers yet"


def test_customer_listing_is_a_table(prepared: Run) -> None:
    status, out, _ = prepared("customer", "list")
    assert status == 0
    assert "CODE" in out
    assert "NAME" in out
    assert "TERMS" in out
    assert "ACME" in out
    assert "Acme Ltd" in out


def test_showing_a_customer_prints_its_fields(prepared: Run) -> None:
    status, out, _ = prepared("customer", "show", "ACME")
    assert status == 0
    assert re.search(r"^code\s+ACME$", out, re.MULTILINE)
    assert re.search(r"^payment_terms_days\s+30$", out, re.MULTILINE)


def test_renaming_and_terms_changes_report_the_new_value(prepared: Run) -> None:
    status, out, _ = prepared("customer", "rename", "ACME", "--name", "Acme Trading")
    assert status == 0
    assert "renamed ACME to Acme Trading" in out
    status, out, _ = prepared("customer", "set-terms", "ACME", "--days", "45")
    assert status == 0
    assert "45 days" in out


def test_site_listing_shows_the_window_and_zone(prepared: Run) -> None:
    status, out, _ = prepared("site", "list", "--customer", "ACME")
    assert status == 0
    assert "Europe/Berlin" in out
    assert "08:00-18:00" in out


def test_a_site_can_be_shown_and_re_windowed(prepared: Run) -> None:
    status, out, _ = prepared("site", "show", "--customer", "ACME", "HQ")
    assert status == 0
    assert re.search(r"^code\s+HQ$", out, re.MULTILINE)
    status, out, _ = prepared(
        "site", "set-window", "--customer", "ACME", "HQ", "--opens", "06:00", "--closes", "14:00"
    )
    assert status == 0
    assert "06:00" in out
    assert "14:00" in out


def test_asset_listing_and_showing(prepared: Run) -> None:
    status, out, _ = prepared("asset", "list", "--customer", "ACME", "--site", "HQ")
    assert status == 0
    assert "CH-01" in out
    assert "chiller" in out
    status, out, _ = prepared("asset", "show", "--customer", "ACME", "--site", "HQ", "CH-01")
    assert status == 0
    assert re.search(r"^category\s+chiller$", out, re.MULTILINE)


def test_an_empty_site_says_so(run: Run) -> None:
    run("init")
    run("customer", "add", "--code", "ACME", "--name", "Acme Ltd")
    run("site", "add", "--customer", "ACME", "--code", "HQ", "--name", "HQ", "--timezone", "UTC")
    status, out, _ = run("asset", "list", "--customer", "ACME", "--site", "HQ")
    assert status == 0
    assert "no equipment registered at HQ" in out


def test_the_database_can_be_chosen_per_command(run: Run, tmp_path) -> None:
    other = tmp_path / "other.db"
    status, _, _ = run("--db", str(other), "init")
    assert status == 0
    assert other.exists()


def test_the_operator_can_be_named_per_command(run: Run, monkeypatch) -> None:
    run("init")
    monkeypatch.delenv("FIELDMARK_ACTOR")
    status, _, _ = run(
        "--actor", "lead@example.com", "customer", "add", "--code", "X1", "--name", "X One"
    )
    assert status == 0


def test_healthcheck_text_output_reads_like_a_check(run: Run) -> None:
    run("init")
    status, out, _ = run("healthcheck")
    assert status == 0
    assert "status: ok" in out
    assert "integrity: ok" in out


def test_a_report_page_never_replaces_a_file_that_is_already_there(prepared, tmp_path) -> None:
    """`report statement --out` wrote over whatever carried that name."""
    from pathlib import Path

    prepared(
        "customer", "add", "--code", "ACME", "--name", "Acme Ltd", "--email", "ap@acme.example"
    )
    destination = Path(tmp_path) / "statement.md"
    destination.write_text("what was here before\n", encoding="utf-8")
    status, _out, err = prepared(
        "report", "statement", "--customer", "ACME", "--out", str(destination)
    )
    assert status != 0
    assert "already exists" in err
    assert destination.read_text(encoding="utf-8") == "what was here before\n"
