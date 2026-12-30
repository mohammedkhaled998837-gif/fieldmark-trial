"""Work orders and the people on them, through the command line."""

from __future__ import annotations

import json
from collections.abc import Callable

Run = Callable[..., tuple[int, str, str]]

REPORTED = "2026-03-02T09:00:00Z"


def _open(run: Run, **overrides: str) -> None:
    arguments = {
        "--code": "WO-1001",
        "--kind": "corrective",
        "--priority": "high",
        "--summary": "Chiller not cooling",
        "--reported": REPORTED,
    }
    arguments.update(overrides)
    command = ["workorder", "open", "--customer", "ACME", "--site", "HQ"]
    for name, value in arguments.items():
        command += [name, value]
    status, _, err = run(*command)
    assert status == 0, err


def test_a_job_can_be_opened_and_shown(prepared: Run) -> None:
    _open(prepared)
    status, out, _ = prepared("workorder", "show", "WO-1001")
    assert status == 0
    assert "WO-1001" in out
    assert "draft" in out


def test_a_job_under_a_contract_carries_its_promise(prepared: Run) -> None:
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
    prepared("contract", "cover", "--customer", "ACME", "PM-1", "--site", "HQ", "--asset", "CH-01")
    prepared("contract", "activate", "--customer", "ACME", "PM-1")
    status, out, err = prepared(
        "--json",
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-2",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "No cooling",
        "--asset",
        "CH-01",
        "--contract",
        "PM-1",
        "--reported",
        REPORTED,
    )
    assert status == 0, err
    assert json.loads(out)["data"]["response_due_at"] == "2026-03-02T10:00:00Z"


def test_a_technician_can_be_added_and_given_hours(prepared: Run) -> None:
    prepared("technician", "add", "--code", "T-01", "--name", "Sam Rivera")
    _open(prepared)
    status, out, err = prepared(
        "workorder",
        "hours",
        "WO-1001",
        "--technician",
        "T-01",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:30:00Z",
        "--rate",
        "85.00",
    )
    assert status == 0, err
    assert "90 minutes" in out
    status, out, _ = prepared("workorder", "value", "WO-1001")
    assert status == 0
    assert "127.50" in out


def test_hours_cannot_be_booked_twice_over(prepared: Run) -> None:
    prepared("technician", "add", "--code", "T-01", "--name", "Sam Rivera")
    _open(prepared)
    prepared(
        "workorder",
        "hours",
        "WO-1001",
        "--technician",
        "T-01",
        "--from",
        "2026-03-02T09:00:00Z",
        "--to",
        "2026-03-02T10:30:00Z",
        "--rate",
        "85.00",
    )
    status, _, err = prepared(
        "workorder",
        "hours",
        "WO-1001",
        "--technician",
        "T-01",
        "--from",
        "2026-03-02T10:00:00Z",
        "--to",
        "2026-03-02T11:00:00Z",
        "--rate",
        "85.00",
    )
    assert status == 2
    assert "FM-1300" in err


def test_the_job_life_from_the_command_line(prepared: Run) -> None:
    prepared("technician", "add", "--code", "T-01", "--name", "Sam Rivera")
    _open(prepared)
    status, out, _ = prepared(
        "workorder", "schedule", "WO-1001", "--technician", "T-01", "--at", REPORTED
    )
    assert status == 0
    assert "scheduled" in out
    assert prepared("workorder", "start", "WO-1001")[0] == 0
    assert prepared("workorder", "hold", "WO-1001", "--reason", "part on order")[0] == 0
    assert prepared("workorder", "resume", "WO-1001")[0] == 0
    status, out, _ = prepared("workorder", "complete", "WO-1001", "--note", "fan replaced")
    assert status == 0
    assert "completed" in out


def test_a_job_cannot_complete_without_a_note(prepared: Run) -> None:
    _open(prepared)
    status, _, err = prepared("workorder", "complete", "WO-1001", "--note", " ")
    assert status == 2
    assert "FM-1100" in err


def test_listing_open_jobs(prepared: Run) -> None:
    _open(prepared)
    status, out, _ = prepared("workorder", "list", "--customer", "ACME")
    assert status == 0
    assert "WO-1001" in out


def test_an_unknown_job_is_reported(prepared: Run) -> None:
    status, _, err = prepared("workorder", "show", "NOPE")
    assert status == 2
    assert "FM-1200" in err


def test_a_certificate_is_recorded_and_listed(prepared: Run) -> None:
    prepared("technician", "add", "--code", "T-01", "--name", "Sam Rivera")
    status, out, _ = prepared(
        "technician",
        "certify",
        "T-01",
        "--name",
        "F-gas",
        "--issued",
        "2025-01-01",
        "--expires",
        "2028-01-01",
    )
    assert status == 0
    assert "2028-01-01" in out
    status, out, _ = prepared("technician", "show", "T-01")
    assert status == 0
    assert "F-gas" in out


def test_a_completed_job_can_be_reopened_from_the_cli(prepared: Run) -> None:
    _open(prepared)
    prepared("workorder", "start", "WO-1001")
    prepared("workorder", "complete", "WO-1001", "--note", "Changed the board")
    status, out, err = prepared("workorder", "reopen", "WO-1001", "--reason", "Fault came back")
    assert status == 0, err
    assert "in_progress" in out


def test_a_return_visit_can_be_opened_from_the_cli(prepared: Run) -> None:
    _open(prepared)
    status, out, err = prepared("workorder", "follow-up", "WO-1001", "--summary", "Check the fix")
    assert status == 0, err
    assert "WO-1001-2" in out
    assert "follows" in out
    status, again, _ = prepared("workorder", "follow-up", "WO-1001")
    assert status == 0
    assert "WO-1001-3" in again
