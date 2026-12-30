"""Technicians and what they are allowed to do, through the command line."""

from __future__ import annotations

from collections.abc import Callable

Run = Callable[..., tuple[int, str, str]]


def test_a_skill_can_be_recorded_and_removed_from_the_cli(prepared: Run) -> None:
    prepared("technician", "add", "--code", "T-40", "--name", "Hany Rashad")
    status, out, err = prepared(
        "technician", "skill", "T-40", "--skill", "refrigeration", "--level", "3"
    )
    assert status == 0, err
    assert "level 3" in out
    status, out, err = prepared("technician", "unskill", "T-40", "--skill", "refrigeration")
    assert status == 0, err
    assert "no longer records" in out
    status, _, err = prepared("technician", "unskill", "T-40", "--skill", "refrigeration")
    assert status == 2
