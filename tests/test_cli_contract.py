"""Contracts through the command line, including the refusals."""

from __future__ import annotations

from collections.abc import Callable

import pytest

Run = Callable[..., tuple[int, str, str]]


def _draft(prepared: Run) -> str:
    status, out, err = prepared(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-2026",
        "--name",
        "Preventive cover",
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
        "--tax-rate",
        "19",
        "--parts-markup",
        "15",
    )
    assert status == 0, err
    return out


def test_drafting_a_contract_reports_it(prepared: Run) -> None:
    out = _draft(prepared)
    assert "drafted contract PM-2026" in out
    assert "draft" in out


def test_a_price_with_a_fraction_of_a_cent_is_refused(prepared: Run) -> None:
    status, _, err = prepared(
        "contract",
        "add",
        "--customer",
        "ACME",
        "--code",
        "PM-2",
        "--name",
        "Cover",
        "--coverage",
        "labour_only",
        "--cadence",
        "monthly",
        "--price",
        "450.005",
        "--labour-rate",
        "85.00",
        "--starts",
        "2026-03-01",
        "--ends",
        "2027-02-28",
    )
    assert status == 2
    assert "FM-1110" in err


def test_a_contract_without_equipment_cannot_be_activated(prepared: Run) -> None:
    _draft(prepared)
    status, _, err = prepared("contract", "activate", "--customer", "ACME", "PM-2026")
    assert status == 2
    assert "FM-1300" in err


def test_covering_equipment_then_activating(prepared: Run) -> None:
    _draft(prepared)
    status, out, err = prepared(
        "contract", "cover", "--customer", "ACME", "PM-2026", "--site", "HQ", "--asset", "CH-01"
    )
    assert status == 0, err
    assert "CH-01 is now covered by PM-2026" in out
    status, out, _ = prepared("contract", "activate", "--customer", "ACME", "PM-2026")
    assert status == 0
    assert "now active" in out


def test_the_show_command_lists_the_promises(prepared: Run) -> None:
    _draft(prepared)
    status, out, _ = prepared("contract", "show", "--customer", "ACME", "PM-2026")
    assert status == 0
    assert "PRIORITY" in out
    assert "critical" in out


def test_a_promise_can_be_changed(prepared: Run) -> None:
    _draft(prepared)
    status, out, _ = prepared(
        "contract",
        "sla-set",
        "--customer",
        "ACME",
        "PM-2026",
        "--priority",
        "high",
        "--respond-minutes",
        "45",
        "--resolve-minutes",
        "300",
    )
    assert status == 0
    assert "respond in 45 min" in out


def test_suspending_and_resuming(prepared: Run) -> None:
    _draft(prepared)
    prepared(
        "contract", "cover", "--customer", "ACME", "PM-2026", "--site", "HQ", "--asset", "CH-01"
    )
    prepared("contract", "activate", "--customer", "ACME", "PM-2026")
    status, out, _ = prepared(
        "contract", "suspend", "--customer", "ACME", "PM-2026", "--reason", "dispute"
    )
    assert status == 0
    assert "now suspended" in out
    status, out, _ = prepared("contract", "resume", "--customer", "ACME", "PM-2026")
    assert status == 0
    assert "now active" in out


def test_listing_filters_by_status(prepared: Run) -> None:
    _draft(prepared)
    status, out, _ = prepared("contract", "list", "--customer", "ACME", "--status", "active")
    assert status == 0
    assert "no contracts yet" in out or "PM-2026" not in out


def test_billing_periods_are_listed(prepared: Run) -> None:
    _draft(prepared)
    status, out, _ = prepared(
        "contract",
        "periods",
        "--customer",
        "ACME",
        "PM-2026",
        "--from",
        "2026-03-01",
        "--to",
        "2026-06-30",
    )
    assert status == 0
    assert "2026-03-01" in out
    assert "2026-04-01" in out


@pytest.mark.parametrize("command", ["activate", "cancel", "expire"])
def test_unknown_contracts_are_reported(prepared: Run, command: str) -> None:
    args = ["contract", command, "--customer", "ACME", "NOPE"]
    if command == "cancel":
        args += ["--reason", "nope"]
    status, _, err = prepared(*args)
    assert status == 2
    assert "FM-1200" in err


def test_a_contract_can_be_renewed_for_the_next_term(prepared: Run) -> None:
    _draft(prepared)
    prepared(
        "contract", "cover", "--customer", "ACME", "PM-2026", "--site", "HQ", "--asset", "CH-01"
    )
    prepared("contract", "activate", "--customer", "ACME", "PM-2026")
    status, out, err = prepared(
        "contract", "renew", "--customer", "ACME", "PM-2026", "--code", "PM-2027"
    )
    assert status == 0, err
    assert "drafted PM-2027 from 2027-03-01 to 2028-02-28" in out
    status, out, _ = prepared("contract", "show", "--customer", "ACME", "PM-2027")
    assert status == 0
    assert "draft" in out
