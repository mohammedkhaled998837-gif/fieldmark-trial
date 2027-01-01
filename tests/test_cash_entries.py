"""Desk checks for correcting cash without moving earlier statements."""

import pytest

from tests.test_desk_billing import bill, contract, desk, january, job, on

__all__ = ["desk"]


def payment(number="IJJ", amount="100", day="2026-11-10", ref="BT2"):
    suffix = f" --reference {ref}" if ref else ""
    return f"invoice pay {number} --amount {amount} --on {day} --method bank_transfer" + suffix


def cash(desk, month):
    return desk(f"report cash --months 1 --until {month}")["data"][0]


def november(desk, tmp_path):
    def dated(line, **kwargs):
        return desk(
            line.replace("2026-01-31", "2026-11-30").replace("2026-01", "2026-11"), **kwargs
        )

    return january(dated, tmp_path)


def test_duplicates(desk, monkeypatch):
    on(monkeypatch, "2026-11-10")
    job(desk)
    bill(desk)
    job(desk, "NEW", hour=12)
    bill(desk, "NEW")
    desk(payment())
    for command in (payment(), payment("INEW", amount="90")):
        problem = desk(command, fail=True)
        for key in ("IJJ", "2026-11-10", "--separate"):
            assert key in problem
    desk(payment("INEW", amount="90") + " --separate")
    desk(payment(amount="60", ref=""))
    assert "--separate" in desk(payment(amount="60", ref=""), fail=True)
    desk(payment(amount="60", ref="") + " --separate")
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 10130
    refund = "invoice refund IJJ --amount 10 --method cash --on 2026-11-10 --reason error"
    desk(refund)
    assert "IJJ" in desk(refund, fail=True)
    desk(refund + " --separate")
    desk(refund + " --reference R1")
    assert "--separate" in desk(refund.replace("IJJ", "INEW") + " --reference R1", fail=True)
    assert desk("invoice show IJJ")["data"]["outstanding_cents"] == 13130
    desk("customer add --code BB --name Second")
    desk("site add --customer BB --code HQ --name Depot --timezone UTC")
    job(desk, "BB", hour=16, customer="BB")
    bill(desk, "BB")
    desk(payment("IBB"))


@pytest.mark.parametrize("ref", ["BT2", "BT3"])
def test_payment_retyped(desk, monkeypatch, ref):
    on(monkeypatch, "2026-11-10")
    job(desk)
    bill(desk)
    desk(payment())
    old = desk("report statement --customer AA --until 2026-11-30", plain=True)
    entry = desk("invoice show IJJ")["data"]["payments"][0]["id"]
    assert entry in desk("invoice show IJJ", plain=True)
    refused = desk("invoice void IJJ --reason wrong", fail=True)
    assert "invoice reverse IJJ" in refused
    assert "invoice refund IJJ" in refused
    on(monkeypatch, "2027-01-05")
    undo = f"invoice reverse IJJ {entry} --reason typo"
    for day in ("2026-11-09", "2027-01-06", "20261201"):
        desk(undo + " --on " + day, fail=True)
    data = desk(undo + " --on 2026-12-01")["data"]
    assert data["outstanding_cents"] == 32130
    desk(undo, fail=True)
    desk(payment(ref=ref), fail=True)
    desk(payment(day="2027-01-05", ref=ref))
    assert desk("report statement --customer AA --until 2026-11-30", plain=True) == old
    for day, expected in (("2026-11-30", 10000), ("2026-12-31", -10000), ("2027-01-31", 10000)):
        row = cash(desk, day)
        assert (row["in_cents"], row["out_cents"]) == (expected, 0)
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 22130
    assert "payment reversal" in desk("report statement --customer AA", plain=True)
    assert desk("report refunds")["data"] == []


def test_refund_reversal(desk, monkeypatch):
    on(monkeypatch, "2026-11-10")
    job(desk)
    bill(desk)
    desk(payment())
    command = (
        "invoice refund IJJ --on 2026-11-10 --method cash --amount 10 --reason error --reference RF"
    )
    desk(command)
    shown = desk("invoice show IJJ")["data"]
    pay = shown["payments"][0]["id"]
    refund = shown["refunds"][0]["id"]
    on(monkeypatch, "2026-12-02")
    desk(f"invoice reverse IJJ {pay} --reason typo", fail=True)
    desk(f"invoice reverse IJJ {refund} --reason wrong")
    desk(f"invoice reverse IJJ {pay} --reason typo --on 2026-12-01", fail=True)
    assert cash(desk, "2026-12-31")["out_cents"] == -1000
    assert cash(desk, "2026-11-30")["out_cents"] == 1000
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 22130
    desk(command.replace("2026-11-10", "2026-12-02"))
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 23130


def test_paid_credit(desk, monkeypatch):
    on(monkeypatch, "2026-11-10")
    job(desk)
    bill(desk)
    desk(payment(amount="321.30"))
    on(monkeypatch, "2026-12-01")
    credit = "invoice credit IJJ --credit-number C1 --amount 10 --reason discount"
    assert desk(credit)["data"]["tax_cents"] == 160
    assert desk("invoice show IJJ")["data"]["held_cents"] == 1000
    assert desk("check")["totals"]["findings"] == 0
    desk(credit.replace("C1", "C2").replace("amount 10", "amount 311.31"), fail=True)
    refund = "invoice refund IJJ --amount 10 --method cash --on 2026-12-01 --reason excess"
    desk(refund)
    desk(refund + " --separate", fail=True)
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 0
    assert (
        desk(credit.replace("C1", "C2").replace("amount 10", "amount 311.30"))["data"]["tax_cents"]
        == 4970
    )
    assert desk("report tax")["totals"]["due_cents"] == 0
    assert desk("invoice show IJJ")["data"]["held_cents"] == 31130


def test_completion_day(desk, monkeypatch):
    on(monkeypatch, "2027-02-01")
    desk(
        "workorder open --customer AA --site HQ --code JJ --kind corrective "
        "--priority normal --summary Visit"
    )
    desk("workorder start JJ")
    desk(
        "workorder hours JJ --technician TT --from 2027-02-01T08:00:00Z "
        "--to 2027-02-01T11:00:00Z --rate 110"
    )
    on(monkeypatch, "2027-02-02")
    desk("workorder complete JJ --note done")
    desk("invoice workorder JJ --number F5 --tax-rate 10")
    assert "2027-02-02" in desk("invoice issue F5 --on 2027-01-31", fail=True)
    desk("invoice issue F5 --on 2027-02-01", fail=True)
    desk("invoice issue F5 --on 2027-02-02")
    assert desk("report revenue --until 2027-01-31")["data"] == []
    assert desk("invoice show F5")["data"]["total_cents"] == 36300


def test_closed_book(desk, monkeypatch, tmp_path):
    contract(desk)
    on(monkeypatch, "2026-11-10")
    hours, part = job(desk)
    bill(desk)
    desk(payment())
    desk("invoice refund IJJ --amount 10 --method cash --reason error --on 2026-11-10")
    on(monkeypatch, "2026-11-30")
    before = november(desk, tmp_path)
    assert len(before) == 105
    on(monkeypatch, "2026-12-01")
    desk("contract reprice PM --customer AA --price 1150 --from 2026-12-01")
    on(monkeypatch, "2027-01-21")
    desk(payment(), fail=True)
    shown = desk("invoice show IJJ")["data"]
    for key in ("refunds", "payments"):
        entry = shown[key][0]["id"]
        desk(f"invoice reverse IJJ {entry} --reason typo")
    desk(payment(day="2027-01-21", amount="321.30"))
    desk("invoice credit IJJ --amount 10 --credit-number C1 --reason discount")
    job(desk, "LATE", hour=12)
    desk("invoice workorder LATE --number F5")
    desk("invoice issue F5 --on 2026-11-30", fail=True)
    desk("stock reprice FAN --price 60 --from 2027-04-01")
    desk("stock reprice FAN --price 45 --from 2027-02-01")
    desk("technician cost-rate TT --cost 35 --from 2027-02-01")
    for command, value in [("stock parts", "45.00"), ("technician show TT", "35.00")]:
        text = desk(command, plain=True)
        assert "2027-02-01" in text
        assert value in text
    for command in (
        f"workorder correct-hours JJ {hours} --to 2026-01-12T11:00:00Z --reason overtime",
        f"workorder correct-part JJ {part} --quantity 1 --reason spare",
        "workorder entries JJ",
        "invoice show IJJ",
    ):
        text = desk(command, plain=True)
        for word in (
            "Before",
            "After",
            "2027-01-21",
            "dispatcher@example.com",
            "Amount",
            "Tax",
            "Total",
            "Owed",
            "Held",
        ):
            assert word in text
        assert "{'" not in text
    for word in ("TT", "FAN", "WH", "85.00", "321.30", "101.15", "59.50", "31.65"):
        assert word in text
    assert november(desk, tmp_path) == before


def test_future_fee(desk, monkeypatch):
    contract(desk)
    on(monkeypatch, "2026-01-21")
    desk("contract reprice PM --customer AA --price 1150 --from 2026-02-01")
    show = "contract show PM --customer AA"
    text = desk(show, plain=True)
    for word in ("1000.00", "1150.00", "2026-02-01"):
        assert word in text.replace(",", "")
    assert desk(show)["data"]["next_price_cents"] == 115000
    on(monkeypatch, "2026-02-01")
    assert desk(show)["data"]["price_cents"] == 115000
    assert "next_price_cents" not in desk(show)["data"]


def test_price_queue(desk, monkeypatch):
    on(monkeypatch, "2027-01-21")
    desk("stock add-part --sku SEAL --name Seal --category motor --cost 20 --price 36")
    desk("stock reprice SEAL --price 55 --from 2027-03-01")
    desk("stock reprice SEAL --price 45 --from 2027-02-01")
    line = next(line for line in desk("stock parts", plain=True).splitlines() if "SEAL" in line)
    for price in ("36.00", "45.00", "2027-02-01"):
        assert price in line
    assert "55.00" not in line
    on(monkeypatch, "2027-02-01")
    row = next(item for item in desk("stock parts")["data"] if item["sku"] == "SEAL")
    assert (row["sell_price_cents"], row["next_price_cents"], row["next_from"]) == (
        4500,
        5500,
        "2027-03-01",
    )


def test_void_after_receipt_reversal(desk, monkeypatch):
    on(monkeypatch, "2026-11-10")
    job(desk)
    bill(desk)
    desk(payment(amount="321.30"))
    receipt = desk("invoice show IJJ")["data"]["payments"][0]["id"]
    on(monkeypatch, "2026-12-05")
    desk(f"invoice reverse IJJ {receipt} --reason mistake")
    desk("invoice void IJJ --reason cancelled")
    assert cash(desk, "2026-11-30")["in_cents"] == 32130
    assert cash(desk, "2026-12-31")["in_cents"] == -32130
    assert desk("report refunds")["data"] == []
    desk("invoice workorder JJ --number NEW --tax-rate 19")
    desk("invoice issue NEW")
    desk(payment("NEW", "321.30", "2026-12-06"), fail=True)
    desk(payment("NEW", "321.30", "2026-12-05"))
    assert desk("check")["totals"]["findings"] == 0


def test_credit_across_remaining_debt(desk, monkeypatch):
    on(monkeypatch, "2026-11-10")
    job(desk)
    bill(desk)
    desk(payment(amount="316.30"))
    desk("invoice credit IJJ --credit-number CC --reason discount --amount 10")
    row = desk("invoice show IJJ")["data"]
    assert (row["held_cents"], row["outstanding_cents"]) == (500, 0)
    assert desk("check")["totals"]["findings"] == 0
    desk("invoice reverse-credit CC --reason error")
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 500


def test_upgrade_cash_entries(db_path, clock, monkeypatch, run):
    import json
    import sqlite3

    from fieldmark.db import migrations

    when = "2026-11-10T12:00:00Z"
    with monkeypatch.context() as m, sqlite3.connect(db_path, isolation_level=None) as db:
        m.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:24])
        assert migrations.upgrade(db, clock) == 24
        db.execute(
            """INSERT INTO customers(id,code,name,created_at,updated_at)
            VALUES('a','AA','Account',?,?)""",
            (when, when),
        )
        db.execute(
            """INSERT INTO invoices(id,number,customer_id,status,issued_on,due_on,
            subtotal_cents,tax_cents,total_cents,created_at,updated_at)
            VALUES('i','F1','a','part_paid','2026-11-10','2026-12-10',27000,5130,32130,?,?)""",
            (when, when),
        )
        db.execute(
            """INSERT INTO payments(id,invoice_id,amount_cents,received_on,method,
            reference,created_at) VALUES('old','i',10000,'2026-11-10','bank_transfer','BT2',?)""",
            (when,),
        )
    db.close()
    assert "fieldmark init" in run("invoice", "show", "F1")[2]
    assert run("init")[0] == 0
    assert "BT2" in run("invoice", "show", "F1")[1]
    assert run(*payment("F1").split())[0] != 0
    assert run("invoice", "reverse", "F1", "old", "--reason", "mistake")[0] == 0
    status, out, err = run("--json", "invoice", "show", "F1")
    assert status == 0, err
    item = json.loads(out)["data"]
    assert item["outstanding_cents"] == 32130
    assert [row["amount_cents"] for row in item["payments"]] == [10000, -10000]
