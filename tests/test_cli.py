"""End-to-end tests through the real entry point: text, JSON and exit codes."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

Run = Callable[..., tuple[int, str, str]]


def test_init_creates_the_database(run: Run, db_path: Path) -> None:
    status, out, _ = run("init")
    assert status == 0
    assert str(db_path) in out
    assert db_path.exists()


def test_init_is_safe_to_repeat(run: Run) -> None:
    run("init")
    status, out, _ = run("--json", "init")
    assert status == 0
    payload = json.loads(out)
    assert payload["ok"] is True
    assert payload["data"]["created"] is False


def test_adding_a_customer_reports_it(run: Run) -> None:
    run("init")
    status, out, _ = run("customer", "add", "--code", "acme", "--name", "Acme Ltd")
    assert status == 0
    assert "created customer ACME" in out


def test_a_duplicate_code_fails_with_a_typed_error(run: Run) -> None:
    run("init")
    run("customer", "add", "--code", "ACME", "--name", "Acme Ltd")
    status, _, err = run("customer", "add", "--code", "acme", "--name", "Again")
    assert status == 2
    assert "FM-1300" in err


def test_a_write_without_an_operator_is_refused(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    run("init")
    monkeypatch.delenv("FIELDMARK_ACTOR")
    status, _, err = run("customer", "add", "--code", "ACME", "--name", "Acme Ltd")
    assert status == 2
    assert "FM-3000" in err


def test_json_listing_round_trips(run: Run) -> None:
    run("init")
    run("customer", "add", "--code", "BETA", "--name", "Beta")
    run("customer", "add", "--code", "ALPHA", "--name", "Alpha")
    status, out, _ = run("--json", "customer", "list")
    assert status == 0
    payload = json.loads(out)
    assert [item["code"] for item in payload["data"]] == ["ALPHA", "BETA"]


def test_an_unknown_customer_is_a_typed_error(run: Run) -> None:
    run("init")
    status, _, err = run("customer", "show", "NOPE")
    assert status == 2
    assert "FM-1200" in err


def test_the_full_site_and_asset_flow(run: Run) -> None:
    run("init")
    run("customer", "add", "--code", "ACME", "--name", "Acme Ltd")
    status, out, _ = run(
        "site",
        "add",
        "--customer",
        "ACME",
        "--code",
        "hq",
        "--name",
        "Head office",
        "--timezone",
        "Europe/Berlin",
    )
    assert status == 0, out
    status, out, _ = run(
        "asset",
        "add",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "ch-01",
        "--name",
        "Rooftop chiller",
        "--category",
        "chiller",
    )
    assert status == 0, out
    status, out, _ = run(
        "asset", "meter", "--customer", "ACME", "--site", "HQ", "CH-01", "--reading", "420"
    )
    assert status == 0
    assert "420" in out
    status, out, _ = run(
        "asset", "status", "--customer", "ACME", "--site", "HQ", "CH-01", "--to", "out_of_service"
    )
    assert status == 0
    assert "out_of_service" in out


def test_healthcheck_reports_a_missing_database(run: Run) -> None:
    status, out, err = run("healthcheck")
    assert status == 1
    assert "status: degraded" in out
    assert "no database at" in err


def test_healthcheck_passes_on_a_fresh_database(run: Run) -> None:
    run("init")
    status, out, _ = run("--json", "healthcheck")
    assert status == 0
    payload = json.loads(out)
    assert payload["data"]["status"] == "ok"
    assert payload["data"]["checks"]["integrity"] == "ok"


def test_metrics_expose_the_commands_that_ran(run: Run) -> None:
    run("init")
    status, out, _ = run("metrics")
    assert status == 0
    assert "fieldmark_commands_total" in out


def test_help_lists_the_command_groups(cli_runner_output: str) -> None:
    for name in ("customer", "site", "asset", "init", "healthcheck"):
        assert name in cli_runner_output


def test_a_backup_can_be_verified_and_restored_from_the_cli(prepared: Run, tmp_path) -> None:
    copy = tmp_path / "nightly.db"
    status, out, err = prepared("backup", "--to", str(copy))
    assert status == 0, err
    status, out, err = prepared("verify-backup", "--from", str(copy))
    assert status == 0, err
    assert "ok" in out
    target = tmp_path / "restored.db"
    status, out, err = prepared("restore", "--from", str(copy), "--to", str(target))
    assert status == 0, err
    assert target.exists()


def test_find_shows_matches_across_records(prepared: Run) -> None:
    status, out, err = prepared("find", "acme")
    assert status == 0, err
    assert "ACME" in out
    status, out, err = prepared("find", "zzz-nothing")
    assert status == 0, err
    assert "nothing matching" in out


def test_check_reports_a_consistent_book(prepared: Run) -> None:
    status, out, err = prepared("check")
    assert status in (0, 1), err
    assert "findings" in out
