"""The operator can use the reservation id printed by either output mode."""

import json

import pytest

from fieldmark.ids import PART, check_id


@pytest.mark.parametrize("json_mode", [False, True], ids=["plain", "json"])
def test_reserve_prints_the_id_needed_to_issue(run, seeded_book, json_mode) -> None:
    seeded_book()
    stock = ["--part", "FILT-1", "--location", "WH-1"]
    status, _, err = run("stock", "receive", *stock, "--quantity", "5")
    assert status == 0, err
    flags = ["--json"] if json_mode else []
    status, out, err = run(
        *flags, "stock", "reserve", "--work-order", "WO-1", *stock, "--quantity", "2"
    )
    assert status == 0, err
    if json_mode:
        reservation = json.loads(out)["data"]["id"]
    else:
        assert "held 2 of FILT-1 for WO-1" in out
        (reservation,) = [word for word in out.split() if word.startswith(f"{PART}_")]
    check_id(reservation, PART)
    status, out, err = run("--json", "stock", "issue", reservation)
    assert status == 0, err
    assert json.loads(out)["data"] == {"reservation": reservation, "on_hand": 3}
