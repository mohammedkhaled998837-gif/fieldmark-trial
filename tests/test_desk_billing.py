"""What the office can do with a sent job, through the public commands."""

from __future__ import annotations

import csv
import json
import re
import shlex
from datetime import datetime
from pathlib import Path

import pytest

from fieldmark.clock import SystemClock


def on(monkeypatch, day):
    moment = datetime.fromisoformat(day + "T12:00:00+00:00")
    monkeypatch.setattr(SystemClock, "now", lambda _self: moment)


@pytest.fixture
def desk(run, monkeypatch):
    on(monkeypatch, "2026-01-12")

    def command(line, *, fail=False, plain=False):
        args = shlex.split(line)
        code, out, err = run(*([] if plain else ["--json"]), *args)
        if fail:
            assert code in {1, 2}, (line, out, err)
            return out + err
        assert code == 0, (line, out, err)
        return out if plain else json.loads(out)

    for line in (
        "init",
        "customer add --code AA --name Account",
        "site add --customer AA --code HQ --name Depot --timezone UTC",
        "technician add --code TT --name Crew",
        "technician skill TT --skill motors --level 3",
        "stock add-location --code WH --name Warehouse --kind warehouse",
        "stock add-part --sku FAN --name Fan --category motor --cost 20 --price 50",
        "stock receive --part FAN --location WH --quantity 20",
    ):
        command(line)
    return command


def job(desk, code="JJ", *, hour=8, rate=85, quantity=2, customer="AA", extra=""):
    desk(
        f"workorder open --customer {customer} --site HQ --code {code} --kind corrective "
        f"--priority normal --summary Fan {extra}"
    )
    desk(f"workorder start {code}")
    hours = desk(
        f"workorder hours {code} --technician TT --from 2026-01-12T{hour:02}:00:00Z --to "
        f"2026-01-12T{hour + 2:02}:00:00Z --rate {rate}"
    )["data"]["id"]
    part = ""
    if quantity:
        part = desk(
            f"stock reserve --work-order {code} --part FAN --location WH --quantity {quantity}"
        )["data"]["id"]
        desk(f"stock issue {part}")
    desk(f"workorder complete {code} --note done")
    return hours, part


def bill(desk, code="JJ", tax=19):
    draft = desk(f"invoice workorder {code} --number I{code} --tax-rate {tax}")["data"]
    desk(f"invoice issue I{code}")
    return draft


def test_void_frees_work(desk, monkeypatch):
    job(desk)
    assert bill(desk)["total_cents"] == 32130
    on(monkeypatch, "2026-03-01")
    desk("invoice void IJJ --reason duplicate")
    desk("invoice workorder JJ --number SECOND --tax-rate 19")
    desk("invoice issue SECOND")
    assert desk("invoice show SECOND")["data"]["total_cents"] == 32130


def test_selling_value(desk):
    job(desk)
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 27000
    assert bill(desk)["tax_cents"] == 5130
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 0


@pytest.mark.parametrize("payment", ["0", "100", "321.30"])
def test_differences(desk, monkeypatch, payment):
    hours, part = job(desk)
    bill(desk)
    if payment != "0":
        desk(f"invoice pay IJJ --amount {payment} --on 2026-01-12 --method cash")
    on(monkeypatch, "2026-03-01")
    change = desk(
        f"workorder correct-hours JJ {hours} --to 2026-01-12T11:00:00Z --reason overtime"
    )["data"]
    assert (change["amount_cents"], change["tax_cents"]) == (8500, 1615)
    assert change["outstanding_cents"] == {"0": 42245, "100": 32245, "321.30": 10115}[payment]
    assert (
        desk(f"workorder correct-part JJ {part} --quantity 1 --reason spare")["data"]["total_cents"]
        == -5950
    )
    assert (
        desk(f"workorder correct-part JJ {part} --quantity 3 --reason count")["data"]["total_cents"]
        == 11900
    )
    change = desk(f"workorder correct-hours JJ {hours} --unbillable --reason cover")["data"]
    assert change["total_cents"] == -30345
    if payment == "321.30":
        assert change["held_cents"] == 14280
    shown = desk("invoice show IJJ")["data"]
    assert shown["total_cents"] == 32130
    assert shown["adjusted_total_cents"] == 17850
    assert shown["corrections"][0]["previous"]["minutes"] == 120
    assert shown["corrections"][0]["actor"] == "dispatcher@example.com"
    assert desk("report price-list")["data"][0]["on_hand"] == 17
    assert "2026-03-01" in desk("report statement --customer AA", plain=True)
    assert shown["corrections"][1]["stock_move"]


def test_correct_before_billing(desk):
    hours, part = job(desk)
    desk(f"workorder correct-hours JJ {hours} --rate 100 --reason agreed")
    desk(f"workorder correct-part JJ {part} --quantity 0 --reason unused")
    assert bill(desk)["total_cents"] == 23800


def test_no_future(desk, monkeypatch):
    job(desk)
    on(monkeypatch, "2026-01-31")
    desk("invoice workorder JJ --number IJJ --tax-rate 19")
    desk("invoice issue IJJ --on 2026-05-01", fail=True)
    desk("invoice issue IJJ")
    desk(
        "invoice credit IJJ --credit-number CC --issued 2026-07-01 --amount 1 --reason error",
        fail=True,
    )
    desk("invoice pay IJJ --method cash --amount 10 --on 2026-02-01", fail=True)
    desk("invoice pay IJJ --method cash --amount 10 --on 2026-01-31")
    desk("invoice refund IJJ --method cash --amount 10 --on 2026-02-01 --reason error", fail=True)
    desk("stock receive --part FAN --location WH --quantity 1 --on 2026-02-01", fail=True)
    desk("workorder reopen JJ --reason change", fail=True)


def test_day_spelling(desk):
    job(desk)
    bill(desk)
    for line in (
        "invoice pay IJJ --method cash --amount 1 --on 20260131",
        "report statement --customer AA --until 2026-W02-3",
        "report aged --until 20260131",
    ):
        assert "YYYY-MM-DD" in desk(line, fail=True)
    assert "since" in desk("report unbilled --since 2026-02-01 --until 2026-01-31", fail=True)


def test_one_clock(desk, monkeypatch):
    job(desk)
    bill(desk)
    rule = "invoice over thirty days old with nothing collected"
    assert rule not in desk("check", plain=True)
    on(monkeypatch, "2026-03-01")
    assert rule in desk("check", plain=True, fail=True)


def test_quick_start(run, monkeypatch, tmp_path):
    script = (
        (Path(__file__).parents[1] / "README.md")
        .read_text(encoding="utf8")
        .split("## Quick start")[1]
        .split("```bash")[1]
        .split("```")[0]
    )
    monkeypatch.chdir(tmp_path)
    for line in script.replace(chr(92) + chr(10), " ").splitlines():
        if not line.strip():
            continue
        command, *args = shlex.split(line)
        if command == "export":
            key, value = args[0].split("=", 1)
            monkeypatch.setenv(key, value)
        else:
            assert command == "fieldmark"
            status, out, err = run(*args)
            assert status == 0, (line, out, err)


def contract(desk, code="PM", coverage="labour_only", customer="AA", price=1000):
    desk(f"asset add --customer {customer} --site HQ --code {code} --name Motor --category fan")
    desk(
        f"contract add --customer {customer} --code {code} --name Cover --coverage "
        f"{coverage} --cadence monthly --price {price} --labour-rate 85 --parts-markup 10 "
        "--tax-rate 19 --starts 2026-01-01 --ends 2026-12-31"
    )
    desk(f"contract cover {code} --customer {customer} --site HQ --asset {code}")
    desk(f"contract activate {code} --customer {customer}")


def january(desk, tmp_path):
    results = {}
    window = " --since 2026-01-01 --until 2026-01-31"
    reports = [
        "accounts",
        "quote-speed",
        "variance",
        "suppliers",
        "warranty-cost",
        "visit-gap",
        "quote-margin",
        "quote-win",
        "margin --customer AA --contract PM",
        "supplier-score",
        "lead-times",
        "days-to-pay",
        "technician-cost",
        "capacity",
        "technician-parts",
        "crew",
        "given-away",
        "cover",
        "reorder",
        "prices",
        "profitability",
        "credits",
        "margins",
        "payments",
        "refunds",
        "retention",
        "parts-margin",
        "part-failures",
        "turnover",
        "stock-turn",
        "billing-lag",
        "stock-moves",
        "callback-cost",
        "asset-cost",
        "cover-value",
        "contract-cover",
        "scorecard",
        "utilisation",
        "contract-margin",
        "contract-parts",
        "fee-per-visit",
        "technician-days",
        "unbilled",
        "losses",
        "parts-per-job",
        "job-margin",
        "stock-value",
        "write-offs",
    ]
    for report in reports:
        args = " --until 2026-01-31" if report == "stock-value" else window
        if report == "job-margin":
            args += " --by-band"
        if report == "utilisation":
            args += " --technician TT"
        results[report] = desk(f"report {report}" + args, plain=True)
    for report in (
        "aged",
        "statement --customer AA",
        "tax",
        "tax --by-rate",
        "overdue",
        "methods --months 1",
        "cash --months 1",
        "revenue --months 1",
        "revenue --months 1 --by-customer",
        "earned --months 1",
        "price-list",
        "quotes",
        "quote-age",
        "revisions",
    ):
        results[report] = desk(f"report {report} --until 2026-01-31", plain=True)
    for report in (
        "outlook --as-of 2026-01-31",
        "job JJ --as-of 2026-01-31",
        "parts --customer AA --contract PM --as-of 2026-01-31",
        "orders --on 2026-01-31",
        "held-stock --as-of 2026-01-31",
        "renewals --as-of 2026-01-31",
        "renewal-value --as-of 2026-01-31",
        "gaps --on 2026-01-31",
        "contract-unbilled --as-of 2026-01-31",
        "monthly --month 2026-01 --customer AA",
    ):
        results[report] = desk(f"report {report}", plain=True)
    for export in [
        "workorders",
        "invoices",
        "payments",
        "credits",
        "refunds",
        "unbilled",
        "losses",
        "accounts",
        "job-margin",
        "given-away",
        "stock-moves",
        "turnover",
        "stock-turn",
        "cover",
        "contract-cover",
        "retention",
        "technician-days",
        "parts-per-job",
        "write-offs",
        "supplier-score",
        "lead-times",
        "reorder",
        "quote-win",
        "scorecard",
    ]:
        path = tmp_path / (export + ".csv")
        desk(f'--force export {export} --out "{path.as_posix()}"' + window, plain=True)
        results["export " + export] = path.read_bytes()
    for export in (
        "quote-age",
        "price-list",
        "stock",
        "contracts",
        "gaps",
        "open-orders",
        "purchase-orders",
        "suppliers",
    ):
        path = tmp_path / (export + ".csv")
        desk(f'--force export {export} --out "{path.as_posix()}" --until 2026-01-31', plain=True)
        results["export " + export] = path.read_bytes()
    path = tmp_path / "outlook.csv"
    desk(f'--force export outlook --out "{path.as_posix()}" --as-of 2026-01-31', plain=True)
    results["export outlook"] = path.read_bytes()
    return results


def test_resend_january(desk, monkeypatch, tmp_path):
    contract(desk)
    hours, part = job(desk)
    bill(desk)
    job(desk, "VOID", hour=12, quantity=0)
    bill(desk, "VOID")
    desk("invoice contract PM --customer AA --from 2026-01-01 --to 2026-01-31 --number FEE")
    desk("invoice issue FEE")
    desk("invoice credit FEE --credit-number CR --amount 119 --reason service")
    desk("invoice pay IJJ --amount 321.30 --method cash --on 2026-01-12")
    on(monkeypatch, "2026-01-31")
    desk("purchase add-supplier --code SUP --name Supply")
    for number in ("ORD", "CAN"):
        desk(f"purchase raise --number {number} --supplier SUP --line FAN:2:20")
        desk(f"purchase send {number}")
    desk("quote raise --customer AA --site HQ --number QT --line labour:repair:1:85")
    desk("quote send QT")
    before = january(desk, tmp_path)
    on(monkeypatch, "2026-03-01")
    desk("quote accept QT --work-order QJOB")
    desk("purchase cancel CAN --reason excess")
    desk("purchase receive ORD --location WH")
    desk(f"workorder correct-hours JJ {hours} --to 2026-01-12T11:00:00Z --reason time")
    desk("stock reprice FAN --price 130")
    desk("contract reprice PM --customer AA --price 1300 --from 2026-03-01")
    on(monkeypatch, "2026-03-02")
    desk(f"workorder correct-part JJ {part} --quantity 1 --reason spare")
    desk("invoice void IVOID --reason wrong")
    desk("workorder reopen VOID --reason revisit")
    desk("invoice reverse-credit CR --reason mistake")
    desk("invoice credit FEE --credit-number NEW --amount 41 --reason delay")
    desk("invoice refund IJJ --method cash --amount 15 --on 2026-03-02 --reason return")
    desk("contract suspend PM --customer AA --reason stopped")
    desk("technician status TT --to inactive")
    after = january(desk, tmp_path)
    assert [key for key in before if before[key] != after[key]] == []
    path = tmp_path / "march.csv"
    desk(
        f'export invoices --out "{path.as_posix()}" --since 2026-03-01 --until 2026-03-31',
        plain=True,
    )
    rows = csv.DictReader(path.read_text("utf8").splitlines())
    assert [(r["issued_on"], r["status"], r["total_cents"]) for r in rows] == [
        ("2026-03-01", "correction", "10115"),
        ("2026-03-02", "correction", "-5950"),
        ("2026-03-02", "void", "-20230"),
    ]
    march = desk("report revenue --months 1 --until 2026-03-31")["data"][0]
    assert (march["billed_cents"], march["credited_cents"], march["refunded_cents"]) == (
        -16065,
        -7800,
        1500,
    )


def test_refund_once_and_split_payments(desk, monkeypatch):
    hours, _ = job(desk, rate=50, quantity=0)
    bill(desk, tax=0)
    for amount, left in ((40, 6000), (60, 0)):
        desk(f"invoice pay IJJ --amount {amount} --on 2026-01-12 --method cash")
        assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == left
    on(monkeypatch, "2026-02-01")
    change = desk(f"workorder correct-hours JJ {hours} --rate 42.50 --reason rate")["data"]
    assert change["held_cents"] == 1500
    refund = "invoice refund IJJ --amount 15 --on 2026-02-01 --method cash --reason excess"
    desk(refund)
    desk(refund, fail=True)
    assert desk("invoice show IJJ")["data"]["held_cents"] == 0
    assert desk("report payments")["totals"]["refunded_cents"] == 1500


def test_window_edges_and_short_days(desk, monkeypatch):
    from datetime import date

    from fieldmark.clock import day_bounds, parse_instant

    monkeypatch.setenv("FIELDMARK_TIMEZONE", "Africa/Cairo")
    on(monkeypatch, "2026-11-01")
    for day in ("2026-02-01", "2026-04-24", "2026-10-29"):
        desk(f"stock receive --part FAN --location WH --quantity 1 --on {day}")
        output = desk(f"report stock-moves --since {day} --until {day}")
        assert output["data"][0]["quantity"] == 1
        month = desk(f"report stock-moves --by-month --since {day} --until {day}")
        assert [row["month"] for row in month["data"]] == [day[:7]]
    for day, hours in (("2026-04-24", 23), ("2026-10-29", 25)):
        start, end = day_bounds(date.fromisoformat(day), "Africa/Cairo")
        assert (parse_instant(end) - parse_instant(start)).total_seconds() == hours * 3600
    assert desk("report stock-moves --days 1 --until 2026-01-31")["data"] == []


def test_separate_months_and_original_age(desk, monkeypatch):
    on(monkeypatch, "2026-03-01")
    hours, _ = job(desk, rate=500, quantity=0)
    bill(desk, tax=0)
    job(desk, "DROP", hour=12, rate=250, quantity=0)
    bill(desk, "DROP", tax=0)
    on(monkeypatch, "2026-04-11")
    desk(f"workorder correct-hours JJ {hours} --rate 400 --reason rate")
    desk("invoice void IDROP --reason duplicate")
    page = desk("report revenue")["data"]
    assert [row["billed_cents"] for row in page] == [150000, -70000]
    assert "USD -200.00" in desk("report statement --customer AA", plain=True)
    assert "USD -500.00" in desk("report statement --customer AA", plain=True)
    on(monkeypatch, "2026-04-12")
    desk(f"workorder correct-hours JJ {hours} --rate 450 --reason rate")
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 90000
    assert desk("report overdue")["data"][0]["outstanding_cents"] == 80000
    assert "90000 cents owed" in desk("check", plain=True, fail=True)
    assert "IJJ" in desk("attention", plain=True)
    assert "IJJ" in desk("report overdue", plain=True)


def test_credit_and_reversal_months(desk, monkeypatch):
    job(desk, rate=80, quantity=0)
    bill(desk, tax=0)
    on(monkeypatch, "2026-02-01")
    desk("invoice credit IJJ --amount 41 --credit-number CN --reason missed")
    prior = desk("report statement --customer AA --until 2026-02-28", plain=True)
    on(monkeypatch, "2026-03-03")
    desk("invoice reverse-credit CN --reason resolved")
    assert desk("report statement --customer AA --until 2026-02-28", plain=True) == prior
    rows = desk("report revenue")["data"]
    assert [r["credited_cents"] for r in rows] == [0, 4100, -4100]
    assert "USD 119.00" in prior
    months = desk("report credits --by-month")["data"]
    assert sorted(r["amount_cents"] for r in months) == [-4100, 4100]


def test_customer_filter_and_cover(desk, monkeypatch):
    job(desk)
    bill(desk)
    for hour, code, cover, quantity, expected in (
        (12, "BB", "labour_only", 2, 11000),
        (16, "DD", "comprehensive", 2, 0),
    ):
        desk(f"customer add --code {code} --name Other --tax-exempt")
        desk(f"site add --customer {code} --code HQ --name Depot --timezone UTC")
        contract(desk, code, cover, code)
        hours, part = job(
            desk,
            code,
            hour=hour,
            customer=code,
            quantity=quantity,
            extra=f"--asset {code} --contract {code}",
        )
        assert desk("report unbilled")["totals"]["at_stake_cents"] == expected
        assert desk(f"workorder value {code}")["data"]["labour_value_cents"] == 0
        assert bill(desk, code)["total_cents"] == expected
        assert (
            desk(f"workorder correct-hours {code} {hours} --rate 99 --reason change")["data"][
                "total_cents"
            ]
            == 0
        )
        assert (
            desk(f"workorder correct-part {code} {part} --quantity 3 --reason count")["data"][
                "total_cents"
            ]
            == expected // 2
        )
    on(monkeypatch, "2026-03-31")
    for command in (
        "report aged --by-customer",
        "report overdue",
        "report monthly --month 2026-01",
        "report statement",
        "invoice list",
    ):
        page = desk(command + " --customer AA", plain=True)
        assert "IBB" not in page
        assert "Other" not in page
        assert re.search(r"\bBB\b", page) is None


def test_copy_keeps_money(desk, tmp_path):
    job(desk)
    bill(desk)
    original = desk("report revenue")
    source = (tmp_path / "saved.db").as_posix()
    dest = (tmp_path / "other.db").as_posix()
    desk(f'backup --to "{source}"', plain=True)
    desk(f'restore --from "{source}" --to "{dest}"', plain=True)
    assert desk(f'--db "{dest}" report revenue') == original


def test_year_end_and_late_receipt(desk, monkeypatch):
    on(monkeypatch, "2026-12-20")
    job(desk, rate=80, quantity=0)
    bill(desk, tax=0)
    sent = desk("report statement --customer AA --until 2026-12-31", plain=True)
    on(monkeypatch, "2027-01-11")
    desk("invoice void IJJ --reason repeat")
    desk("invoice workorder JJ --number NEW")
    desk("invoice issue NEW")
    assert desk("report statement --customer AA --until 2026-12-31", plain=True) == sent
    assert "USD -160.00" in desk("report statement --customer AA", plain=True)
    annual = desk("report tax --year 2026")
    assert sum(q["net_cents"] for q in annual["data"]) == 16000
    january_close = desk("report tax --year 2027 --until 2027-01-31")
    on(monkeypatch, "2027-02-01")
    desk("invoice credit NEW --amount 41 --credit-number CC --reason adjustment")
    assert desk("report tax --year 2026") == annual
    assert desk("report tax --year 2027 --until 2027-01-31") == january_close
    assert desk("report tax --year 2027")["data"][0]["credited_cents"] == 4100
    desk("invoice pay NEW --amount 50 --method cash --on 2027-01-12")
    assert desk("invoice outstanding NEW")["data"]["outstanding_cents"] == 6900


def test_own_price_and_two_changes(desk, monkeypatch):
    desk("stock reprice FAN --price 100")
    hours, part = job(desk, quantity=10)
    desk(f"workorder correct-hours JJ {hours} --unbillable --reason free")
    assert bill(desk, tax=0)["total_cents"] == 100000
    desk("invoice pay IJJ --amount 1000 --on 2026-01-12 --method cash")
    desk("stock reprice FAN --from 2026-02-01 --price 130")
    assert "100.00" in desk("stock parts", plain=True)
    on(monkeypatch, "2026-02-01")
    assert "130.00" in desk("stock parts", plain=True)
    shift = desk(
        f"workorder correct-hours JJ {hours} --from 2026-01-12T09:00:00Z "
        "--to 2026-01-12T11:00:00Z --reason shift"
    )
    assert shift["data"]["total_cents"] == 0
    assert desk("invoice show IJJ")["data"]["adjusted_total_cents"] == 100000
    for quantity, expected in ((9, 90000), (8, 80000)):
        change = desk(f"workorder correct-part JJ {part} --quantity {quantity} --reason count")[
            "data"
        ]
        assert change["total_cents"] == -10000
        assert desk("invoice show IJJ")["data"]["adjusted_total_cents"] == expected
        assert desk("check")["totals"]["findings"] == 0


def test_draft_changes_no_money(desk, tmp_path):
    contract(desk)
    job(desk)
    before = january(desk, tmp_path)
    desk("invoice workorder JJ --number DRAFT --tax-rate 19")
    assert before == january(desk, tmp_path)
    desk("invoice void DRAFT --reason typo")
    assert before == january(desk, tmp_path)


def test_tax_follows_an_addition(desk, monkeypatch):
    hours, _ = job(desk, rate=100, quantity=0)
    bill(desk, tax=10)
    on(monkeypatch, "2026-04-01")
    data = desk(f"workorder correct-hours JJ {hours} --to 2026-01-12T11:00:00Z --reason overtime")[
        "data"
    ]
    assert data["total_cents"] == 11000
    assert desk("report tax")["data"][-1]["charged_cents"] == 1000
    desk("invoice credit IJJ --amount 330 --credit-number CN --reason cancelled")
    assert desk("report earned")["totals"]["net_earned_cents"] == 0
    assert desk("report job JJ")["data"]["billed_cents"] == 0
    for suffix in ("", " --by-rate"):
        assert desk("report tax" + suffix)["totals"]["due_cents"] == 0
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 0


@pytest.mark.parametrize(("day", "change"), [("20", "wording"), ("20", "part"), ("19", "day")])
def test_void_retype(desk, monkeypatch, day, change):
    on(monkeypatch, "2026-11-20")
    _, part = job(desk)
    bill(desk)
    job(desk, "NEXT", hour=12, quantity=0)
    on(monkeypatch, "2026-12-11")
    desk(f"invoice void IJJ --reason {change}")
    if change == "part":
        desk(f"workorder correct-part JJ {part} --quantity 1 --reason unused")
    desk("invoice workorder JJ --number REPLACED --tax-rate 19")
    assert "invoice issue REPLACED" in desk(f"invoice issue REPLACED --on 2026-11-{day}", fail=True)
    desk("invoice issue REPLACED")
    assert desk("report revenue --months 1 --until 2026-11-30")["totals"]["billed_cents"] == 32130
    desk("invoice workorder NEXT --number GENUINE")
    desk("invoice issue GENUINE --on 2026-11-20")


def test_in_force_and_price_on_service_day(desk, monkeypatch):
    contract(desk)
    desk("contract reprice PM --customer AA --from 2026-03-01 --price 1300")
    desk("technician cost-rate TT --cost 20")
    desk("technician cost-rate TT --from 2026-03-01 --cost 30")
    desk("stock reprice FAN --from 2026-03-01 --price 130")
    hours, _ = job(desk)
    bill(desk)
    assert desk("report cover-value")["totals"]["annual_cents"] == 1200000
    assert desk("report price-list")["data"][0]["price_cents"] == 5000
    on(monkeypatch, "2026-03-01")
    assert desk("report cover-value")["totals"]["annual_cents"] == 1560000
    assert desk("report price-list")["data"][0]["price_cents"] == 13000
    desk(f"workorder correct-hours JJ {hours} --to 2026-01-12T11:00:00Z --reason overtime")
    assert desk("report technician-cost --since 2026-03-01")["totals"]["cost_cents"] == 2000
    desk("contract suspend PM --customer AA --reason stop")
    for number in ("PM-202602", "PM-202602-2"):
        assert desk("run --month 2026-02 --customer AA")["data"]["total_cents"] == 119000
        desk(f"invoice issue {number}")
        desk(f"invoice void {number} --reason duplicate")
    assert desk("report contract-cover --since 2026-02-01 --until 2026-02-28")["data"]
    desk("contract resume PM --customer AA")
    assert desk("run --month 2026-03 --customer AA")["data"]["total_cents"] == 154700


def test_valid_month_and_exceptions(desk, monkeypatch):
    contract(desk)
    for part, first, last in (("ONE", "01", "15"), ("TWO", "16", "31")):
        desk(
            f"invoice contract PM --customer AA --from 2026-01-{first} --to 2026-01-{last} "
            f"--number {part}"
        )
        desk(f"invoice issue {part}")
    job(desk)
    bill(desk)
    desk("invoice pay IJJ --amount 321.30 --on 2026-01-12 --method cash")
    job(desk, "LOW", hour=12, rate=50, quantity=0)
    bill(desk, "LOW", tax=0)
    desk("invoice pay ILOW --amount 25 --on 2026-01-12 --method cash")
    desk("invoice credit ILOW --amount 10 --credit-number LESS --reason discount")
    on(monkeypatch, "2026-01-31")
    assert desk("check")["totals"]["findings"] == 0
    assert desk("report gaps")["totals"]["missing"] == 0
    refused = desk(
        "invoice contract PM --customer AA --from 2026-01-01 --to 2026-01-31 --number EXTRA",
        fail=True,
    )
    assert "invoice show ONE" in refused
    assert "invoice show TWO" in refused
    for report in ("contract-unbilled", "unbilled", "overdue", "losses", "variance"):
        assert desk("report " + report)["data"] == []
    desk("invoice void ONE --reason duplicate")
    desk("invoice void IJJ --reason error", fail=True)
    assert desk("report gaps")["totals"]["missing"] == 1
    assert desk("report contract-unbilled")["data"][0]["value_cents"] == 48387
    on(monkeypatch, "2026-03-05")
    assert desk("report overdue")["data"]
    desk("stock count --part FAN --location WH --counted 17 --note check")
    assert desk("report variance")["data"]
    job(desk, "MISS", hour=16)
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 27000
    assert "MISS" in desk("check", plain=True, fail=True)
    assert desk("report losses")["totals"]["lost_cents"] == 4000


def test_void_after_correction_and_returned_cash(desk, monkeypatch):
    hours, _ = job(desk)
    bill(desk)
    desk("invoice pay IJJ --method cash --amount 10 --on 2026-01-12")
    on(monkeypatch, "2026-02-01")
    desk(f"workorder correct-hours JJ {hours} --rate 90 --reason price")
    desk("invoice refund IJJ --method cash --amount 10 --on 2026-02-01 --reason wrong")
    on(monkeypatch, "2026-03-01")
    desk("invoice void IJJ --reason duplicate")
    assert desk("report revenue --months 1 --until 2026-03-31")["totals"]["billed_cents"] == -33320
    assert desk("report tax")["totals"]["due_cents"] == 0
    assert desk("report payments")["totals"]["refunded_cents"] == 1000
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 28000
    desk("invoice workorder JJ --number AGAIN --tax-rate 19")
    desk("invoice issue AGAIN")
    assert desk("check")["totals"]["findings"] == 0


def test_actual_days_and_reservations(desk, run, tmp_path):
    desk("purchase add-supplier --code SUP --name Supply")
    desk("purchase raise --number ORD --supplier SUP --line FAN:2:20")
    desk("purchase send ORD --on 2026-01-13", fail=True)
    desk(
        "workorder open --customer AA --site HQ --code JJ --kind corrective --priority "
        "normal --summary Fan"
    )
    desk("workorder start JJ")
    desk(
        "workorder hours JJ --technician TT --from 2026-01-12T22:00:00Z --to "
        "2026-01-13T01:00:00Z --rate 85",
        fail=True,
    )
    ref = desk("stock reserve --work-order JJ --part FAN --location WH --quantity 2")["data"]["id"]
    code, _, err = run("workorder", "complete", "JJ", "--note", "done")
    assert code == 0
    assert f"stock release {ref}" in err
    desk(f"stock release {ref}")
    path = tmp_path / "assets.csv"
    path.write_text(
        "customer,site,code,name,category,warranty\nAA,HQ,CH,Unit,fan,20260131\n", "utf8"
    )
    assert "YYYY-MM-DD" in desk(
        f'import assets --from "{path.as_posix()}" --all-or-nothing', fail=True
    )


def test_old_file_needs_init_and_recovers_only_known_days(run, clock, db_path, monkeypatch):
    import sqlite3

    from fieldmark.db import migrations

    when = "2026-01-12T12:00:00Z"
    with monkeypatch.context() as patch, sqlite3.connect(db_path, isolation_level=None) as db:
        patch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:23])
        assert migrations.upgrade(db, clock) == 23
        db.execute(
            "INSERT INTO customers(id,code,name,created_at,updated_at) "
            "VALUES ('account','AA','Account',?,?)",
            (when, when),
        )
        for number, status in [("SENT", "issued"), ("OLD", "void"), ("UNKNOWN", "void")]:
            db.execute(
                """INSERT INTO invoices(id,number,customer_id,status,issued_on,due_on,
                subtotal_cents,tax_cents,total_cents,created_at,updated_at)
                VALUES (?,?,'account',?,'2026-01-12','2026-02-11',27000,5130,32130,?,?)""",
                (number, number, status, when, when),
            )
            db.execute(
                """INSERT INTO invoice_lines(id,invoice_id,kind,description,quantity,
                unit_price_cents,amount_cents,tax_rate_bp,position)
                VALUES (?,?,'labour','Visit',1,27000,27000,1900,1)""",
                (number, number),
            )
        db.execute("""INSERT INTO audit_log(recorded_at,actor,action,entity,entity_id,detail)
            VALUES ('2026-03-05T12:00:00Z','desk','invoice.voided','invoice','OLD','{}')""")
    db.close()
    code, _, err = run("invoice", "show", "SENT")
    assert code == 2
    assert "fieldmark init" in err
    code, _, err = run("init")
    assert code == 0
    assert "Unknown void day for UNKNOWN" in err
    for number, day in (("SENT", None), ("OLD", "2026-03-05T12:00:00Z"), ("UNKNOWN", None)):
        code, out, _ = run("--json", "invoice", "show", number)
        assert code == 0
        sent = json.loads(out)["data"]
        assert sent["voided_at"] == day
        assert sent["total_cents"] == 32130
        assert sent["lines"][0]["amount_cents"] == 27000


def test_earned_carries_forward_and_reissue_never_doubles(desk, monkeypatch):
    contract(desk)
    period = "invoice contract PM --customer AA --from 2026-01-01 --to 2026-04-30 --number "
    desk(period + "FIRST")
    desk("invoice issue FIRST")
    jan = "report earned --months 1 --until 2026-01-31"
    first = desk(jan)
    assert first["data"][0]["earned_cents"] == 100000
    assert desk("report earned --months 1 --until 2026-02-28")["data"][0]["earned_cents"] == 100000
    on(monkeypatch, "2026-03-12")
    desk("invoice void FIRST --reason mistake")
    desk(period + "SECOND")
    desk("invoice issue SECOND --on 2026-01-12", fail=True)
    desk("invoice issue SECOND")
    assert desk(jan) == first
    assert [
        r["earned_cents"] for r in desk("report earned --months 4 --until 2026-04-30")["data"]
    ] == [100000] * 4


def test_expired_contract_and_retired_part(desk, monkeypatch):
    contract(desk)
    job(desk, extra="--asset PM --contract PM")
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 11000
    period = "invoice contract PM --customer AA --from 2026-01-01 --to 2026-12-31 --number YEAR"
    desk(period)
    desk("invoice issue YEAR")
    at_close = " --since 2026-01-01 --until 2026-01-31"
    before = desk("report contract-cover" + at_close)
    prices = desk("report price-list --until 2026-01-31")
    on(monkeypatch, "2027-01-01")
    desk("contract expire PM --customer AA")
    desk("stock adjust --part FAN --location WH --quantity -18 --note transfer")
    desk("stock retire FAN")
    assert desk("report contract-cover" + at_close) == before
    assert desk("report price-list --until 2026-01-31") == prices
    assert bill(desk)["total_cents"] == 13090
    desk("invoice void YEAR --reason replace")
    assert desk("run --month 2026-02 --customer AA")["data"]["total_cents"] == 119000


def test_quote_prices_and_void_history(desk, monkeypatch):
    desk(
        "quote raise --customer AA --site HQ --number QT --line labour:repair:2:85 --line "
        "parts:fan:2:50"
    )
    desk("quote send QT")
    desk("quote accept QT --work-order FANS")
    desk("invoice from-quote QT --number OLD --tax-rate 19")
    desk("invoice issue OLD")
    on(monkeypatch, "2026-04-01")
    desk("invoice void OLD --reason error")
    desk("invoice from-quote QT --number AGAIN --tax-rate 19")
    desk("invoice issue AGAIN --on 2026-01-12", fail=True)
    desk("invoice issue AGAIN")
    assert (
        desk("report revenue --since 2026-01-01 --until 2026-01-31")["totals"]["billed_cents"]
        == 32130
    )
    assert desk("report revenue --since 2026-04-01")["data"][0]["billed_cents"] == 0
    assert desk("report tax --since 2026-04-01")["totals"]["due_cents"] == 0


def test_receipt_after_a_later_credit(desk, monkeypatch):
    job(desk, rate=80, quantity=0)
    bill(desk, tax=0)
    on(monkeypatch, "2026-02-12")
    desk("invoice credit IJJ --amount 41 --credit-number CC --reason discount")
    desk("invoice pay IJJ --amount 160 --method cash --on 2026-01-30")
    assert desk("invoice show IJJ")["data"]["held_cents"] == 4100
    assert desk("check")["totals"]["findings"] == 0
    desk("invoice refund IJJ --amount 41 --on 2026-02-12 --method cash --reason excess")
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 0
    desk("invoice refund IJJ --amount 41 --on 2026-02-12 --method cash --reason excess", fail=True)


def test_new_rate_and_cost_after_the_boundary(desk, monkeypatch):
    desk("technician cost-rate TT --cost 20")
    desk("technician cost-rate TT --cost 30 --from 2026-03-01")
    desk("stock reprice FAN --price 130 --from 2026-03-01")
    hours, part = job(desk)
    bill(desk)
    on(monkeypatch, "2026-03-01")
    desk(
        "workorder open --customer AA --site HQ --code NEW --kind corrective --priority "
        "normal --summary Fan"
    )
    desk("workorder start NEW")
    desk(
        "workorder hours NEW --technician TT --from 2026-03-01T08:00:00Z --to "
        "2026-03-01T10:00:00Z --rate 85"
    )
    ref = desk("stock reserve --work-order NEW --part FAN --location WH --quantity 1")["data"]["id"]
    desk(f"stock issue {ref}")
    desk("workorder complete NEW --note done")
    assert bill(desk, "NEW")["total_cents"] == 35700
    assert desk("report technician-cost --since 2026-03-01")["totals"]["cost_cents"] == 6000
    desk(f"workorder correct-part JJ {part} --quantity 1 --reason spare")
    assert desk("report turnover --since 2026-03-01")["data"][0]["on_hand"] == 18
    assert desk("report parts-margin --since 2026-03-01")["data"][0]["billed_cents"] == 8000
    desk(f"workorder correct-hours JJ {hours} --from 2026-01-12T07:00:00Z --reason shift")
    assert desk("report tax --since 2026-03-01")["totals"]["due_cents"] == 6365


def test_zero_fitted_then_restored_on_the_same_terms(desk, monkeypatch):
    hours, part = job(desk)
    desk(f"workorder correct-part JJ {part} --quantity 0 --reason unused")
    assert bill(desk)["total_cents"] == 20230
    on(monkeypatch, "2026-03-01")
    desk("stock reprice FAN --price 130")
    desk(f"workorder correct-part JJ {part} --quantity 2 --reason fitted")
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 32130
    desk(f"workorder correct-hours JJ {hours} --unbillable --reason cover")
    desk(f"workorder correct-hours JJ {hours} --billable --reason chargeable")
    assert desk("invoice outstanding IJJ")["data"]["outstanding_cents"] == 32130


def test_all_void_blockers_and_rollback(desk):
    hours, part = job(desk)
    bill(desk)
    desk("invoice pay IJJ --amount 10 --method cash --on 2026-01-12")
    desk("invoice credit IJJ --amount 250 --credit-number ONE --reason concession")
    desk("invoice credit IJJ --amount 10 --credit-number TWO --reason delay")
    message = desk("invoice void IJJ --reason error", fail=True)
    for step in ("invoice refund IJJ", "invoice reverse-credit ONE", "invoice reverse-credit TWO"):
        assert step in message
    desk(f"workorder correct-part JJ {part} --quantity 0 --reason unused", fail=True)
    desk(f"workorder correct-hours JJ {hours} --unbillable --reason cover", fail=True)
    assert desk("workorder entries JJ")["data"]["corrections"] == []
    assert desk("report price-list")["data"][0]["on_hand"] == 18
    for number in ("ONE", "TWO"):
        desk(f"invoice reverse-credit {number} --reason error")
    desk("invoice refund IJJ --amount 10 --method cash --on 2026-01-12 --reason duplicate")
    desk("invoice void IJJ --reason duplicate")
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 27000


def test_same_contract_code_on_two_accounts(desk):
    contract(desk)
    desk("customer add --code BB --name Exempt --tax-exempt")
    desk("site add --customer BB --code HQ --name Depot --timezone UTC")
    contract(desk, customer="BB", price=500)
    report = desk("run --month 2026-01")["data"]
    assert report["billed"] == 2
    assert report["total_cents"] == 169000
    for line in report["lines"]:
        desk(f"invoice issue {line['invoice_number']}")
    assert desk("run --month 2026-01")["data"]["skipped"] == 2
    assert desk("report tax")["totals"]["due_cents"] == 19000
    assert "--customer" in desk("report earned --contract PM", fail=True)
    for account, amount in (("AA", 100000), ("BB", 50000)):
        page = desk(f"report earned --contract PM --customer {account}")
        assert page["data"][0]["earned_cents"] == amount
        assert desk(f"run --customer {account} --month 2026-01")["data"]["skipped"] == 1


def test_customer_cash_reports_and_exports(desk, tmp_path):
    desk("customer add --code BB --name Second")
    desk("site add --customer BB --code HQ --name Depot --timezone UTC")
    for hour, code, account, amount in [(8, "JJ", "AA", 20), (12, "OTHER", "BB", 35)]:
        job(desk, code, hour=hour, customer=account)
        bill(desk, code)
        desk(f"invoice pay I{code} --amount {amount} --method cash --on 2026-01-12")
        desk(f"invoice credit I{code} --credit-number C{code} --amount {amount} --reason reduction")
        desk(
            f"invoice refund I{code} --amount {amount} --method cash --on 2026-01-12 --reason error"
        )
    for report in ("payments", "credits", "refunds"):
        data = desk(f"report {report} --customer AA")["data"]
        assert [r["amount_cents"] for r in data] == [2000]
        assert data[0]["invoice_number"] == "IJJ"
    assert desk("report aged --customer AA")["totals"]["outstanding_cents"] == 30130
    for export in ("payments", "credits", "refunds", "invoices", "workorders"):
        path = tmp_path / (export + ".csv")
        desk(
            f'export {export} --customer AA --out "{path.as_posix()}" --since 2026-01-01',
            plain=True,
        )
        rows = list(csv.DictReader(path.read_text("utf8").splitlines()))
        assert len(rows) == 1
        assert "JJ" in str(rows[0])
        assert "OTHER" not in str(rows[0])


def test_part_correction_is_not_a_second_failure(desk):
    contract(desk)
    _, part = job(desk, extra="--asset PM --contract PM")
    bill(desk)
    desk(f"workorder correct-part JJ {part} --quantity 3 --reason count")
    assert desk("report part-failures")["data"] == []


def test_readme_correction(run, monkeypatch, tmp_path):
    test_quick_start(run, monkeypatch, tmp_path)
    text = (Path(__file__).parents[1] / "README.md").read_text("utf8")
    script = text.split("## Correcting a sent job")[1].split("```bash")[1].split("```")[0]
    values = {}
    for line in script.strip().splitlines():
        args = shlex.split(line)[1:]
        args = [values.get(arg, arg) for arg in args]
        status, out, err = run(*args)
        assert status == 0, (args, out, err)
        if args[:2] == ["stock", "reserve"]:
            code, entries, error = run("--json", "workorder", "entries", "JJ")
            assert code == 0, error
            data = json.loads(entries)["data"]
            values = {"HOURS": data["hours"][0]["id"], "RESERVATION": data["parts"][0]["id"]}
    assert "362.95" in out


def test_full_return_before_withdrawal(desk, monkeypatch):
    _, part = job(desk)
    bill(desk)
    desk("invoice pay IJJ --amount 321.30 --on 2026-01-12 --method cash")
    on(monkeypatch, "2026-02-01")
    desk(f"workorder correct-part JJ {part} --quantity 1 --reason spare")
    refund = "invoice refund IJJ --on 2026-02-01 --method cash --reason return --amount "
    desk(refund + "59.50")
    desk(refund + "59.50", fail=True)
    message = desk("invoice void IJJ --reason duplicate", fail=True)
    assert "invoice refund IJJ --for-void --amount 261.80" in message
    desk(refund + "59.50 --for-void", fail=True)
    desk(refund + "261.80 --for-void")
    desk("invoice void IJJ --reason duplicate")
    for option in ("", " --by-customer"):
        data = desk("report revenue --months 1 --until 2026-02-28" + option)["data"][0]
        assert (data["billed_cents"], data["refunded_cents"], data["cash_cents"]) == (
            -32130,
            32130,
            -32130,
        )
        jan = desk("report revenue --months 1 --until 2026-01-31" + option)["data"][0]
        assert (jan["billed_cents"], jan["cash_cents"]) == (32130, 32130)
