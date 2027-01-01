"""Billing routes, equipment cover, stock and fees across closed periods."""

import shlex

from tests.test_desk_billing import bill, contract, desk, january, job, on

__all__ = ["desk"]


def test_quote_and_job_share_a_bill(desk, monkeypatch):
    desk("quote raise --customer AA --site HQ --number Q1 --line labour:repair:2:100")
    desk("quote send Q1")
    desk("quote accept Q1 --work-order QJ")
    desk("workorder start QJ")
    hours = desk(
        "workorder hours QJ --technician TT --from 2026-01-12T08:00:00Z "
        "--to 2026-01-12T10:00:00Z --rate 95"
    )["data"]["id"]
    part = desk("stock reserve --work-order QJ --part FAN --location WH --quantity 1")["data"]["id"]
    desk(f"stock issue {part}")
    desk("workorder complete QJ --note done")
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 20000
    quote = "invoice from-quote Q1 --number "
    work = "invoice workorder QJ --number "
    desk(quote + "F1")
    for step in ("draft", "issued"):
        if step == "issued":
            desk("invoice issue F1")
        refusal = desk(work + "F2", fail=True)
        assert "F1" in refusal
        assert "workorder follow-up QJ" in refusal
    assert desk("report unbilled")["data"] == []
    assert desk("check")["totals"]["findings"] == 0
    assert desk("report job QJ")["data"]["billed_cents"] == 20000
    past = "report unbilled --until 2026-01-31"
    closed = desk(past, plain=True)
    on(monkeypatch, "2026-02-03")
    for cmd in (f"hours QJ {hours} --rate 100", f"part QJ {part} --quantity 2"):
        assert "Fixed quote" in desk("workorder correct-" + cmd + " --reason actual", plain=True)
    assert desk("invoice show F1")["data"]["total_cents"] == 20000
    assert desk("report job QJ")["data"]["parts_cost_cents"] == 4000
    desk("invoice void F1 --reason wrong")
    assert desk(work + "F2")["data"]["total_cents"] == 30000
    assert "F2" in desk(quote + "F3", fail=True)
    desk("invoice issue F2")
    assert "F2" in desk(quote + "F3", fail=True)
    desk("invoice void F2 --reason error")
    desk(quote + "F3")
    desk("invoice void F3 --reason error")
    desk(work + "F4")
    assert desk(past, plain=True) == closed
    desk("workorder follow-up QJ --code EXTRA")


def test_machine_warning_and_late_attachment(desk, run, monkeypatch):
    contract(desk, "CA", "parts_and_labour")

    def warned(line):
        rc, out, err = run(*shlex.split(line))
        assert rc == 0, (out, err)
        assert "no asset" in err
        assert "workorder set-asset JJ" in err

    warned(
        "workorder open --customer AA --site HQ --code JJ --kind corrective "
        "--priority normal --summary Fan --contract CA"
    )
    desk("workorder start JJ")
    desk(
        "workorder hours JJ --technician TT --from 2026-01-12T08:00:00Z "
        "--to 2026-01-12T10:00:00Z --rate 85"
    )
    part = desk("stock reserve --work-order JJ --part FAN --location WH --quantity 1")["data"]["id"]
    desk(f"stock issue {part}")
    warned("workorder complete JJ --note done")
    warned("report unbilled")
    past = "report unbilled --until 2026-01-31"
    before = desk(past)
    assert before["totals"]["at_stake_cents"] == 22500
    on(monkeypatch, "2026-02-02")
    desk("workorder set-asset JJ --asset CA")
    assert desk("report unbilled")["totals"]["at_stake_cents"] == 0
    assert bill(desk)["total_cents"] == 0
    assert "invoice void IJJ" in desk("workorder set-asset JJ --asset CA", fail=True)
    assert before == desk(past)


def shelf(desk):
    return desk("stock valuation")["data"]["valuation_cents"]


def test_three_prices_last_unit_transfer_and_return(desk, monkeypatch):
    receive = "stock receive --part FAN --location WH --quantity "
    desk(receive + "1 --cost 20")
    desk("purchase add-supplier --code SUP --name Supply")
    desk("purchase raise --number PO --supplier SUP --line FAN:10:30")
    desk("purchase send PO")
    desk("purchase receive PO --location WH")
    assert shelf(desk) == 72000
    _, part = job(desk, quantity=28)
    assert shelf(desk) == 6968
    assert desk("report job JJ")["data"]["parts_cost_cents"] == 65032
    assert desk("report parts-margin")["data"][0]["cost_cents"] == 65032
    assert desk("report technician-parts")["data"][0]["parts_cost_cents"] == 65032
    past = "report stock-value --until 2026-01-31"
    before = desk(past, plain=True)
    on(monkeypatch, "2026-02-01")
    desk("stock add-location --code BIN --name Depot --kind warehouse")
    desk("stock transfer --part FAN --from WH --to BIN --quantity 2")
    assert shelf(desk) == 6968
    desk("stock transfer --part FAN --from BIN --to WH --quantity 2")
    desk(receive + "2 --cost 40")
    assert shelf(desk) == 14968
    desk(f"workorder correct-part JJ {part} --quantity 0 --reason returned")
    assert shelf(desk) == 80000
    desk(f"workorder correct-part JJ {part} --quantity 33 --reason fitted")
    assert shelf(desk) == 0
    assert desk("report job JJ")["data"]["parts_cost_cents"] == 80000
    assert before == desk(past, plain=True)


def test_count_uses_average(desk):
    desk("stock receive --part FAN --location WH --quantity 20 --cost 30")
    for count in (39, 42, 0):
        desk(f"stock count --part FAN --location WH --counted {count} --note audit")
        assert shelf(desk) == 2500 * count


def term(desk, code, cadence, price, start, end, *, through=None, tax=0):
    desk(f"asset add --customer AA --site HQ --code {code} --name Motor --category fan")
    desk(
        f"contract add --customer AA --code {code} --name Cover --coverage labour_only "
        f"--cadence {cadence} --price {price} --labour-rate 85 --parts-markup 10 "
        f"--tax-rate {tax} --starts {start} --ends {end}"
    )
    desk(f"contract cover {code} --customer AA --site HQ --asset {code}")
    desk(f"contract activate {code} --customer AA")
    desk(f"invoice contract {code} --customer AA --from {start} --to {through or end} --number F1")


def test_cancel_draft_replace_only_served_days(desk, monkeypatch):
    on(monkeypatch, "2026-02-20")
    term(desk, "CB", "monthly", "285.48", "2026-02-01", "2026-12-31", through="2026-02-28")
    assert desk("report contract-unbilled")["totals"]["value_cents"] == 19372
    warning = desk("contract cancel CB --customer AA --reason closed", plain=True)
    assert "285.48" in warning
    assert "invoice void F1" in warning
    assert "81.57" in warning
    assert "2026-02-20" in desk("invoice issue F1", fail=True)
    desk("invoice void F1 --reason cancellation")
    cmd = "invoice contract CB --customer AA --number NEW --from 2026-02-01 --to "
    desk(cmd + "2026-02-21", fail=True)
    assert desk(cmd + "2026-02-20")["data"]["subtotal_cents"] == 20391
    desk("invoice issue NEW")
    assert desk("report contract-unbilled")["totals"]["value_cents"] == 0


def test_prepaid_year_stops_earning(desk, monkeypatch):
    on(monkeypatch, "2027-04-01")
    term(desk, "CY", "annual", 1200, "2027-04-01", "2028-03-31")
    desk("invoice issue F1")
    desk("invoice pay F1 --amount 1200 --method cash --on 2027-04-01")
    past = "report earned --until 2027-05-31"
    before = desk(past, plain=True)
    on(monkeypatch, "2027-06-30")
    warning = desk("contract cancel CY --customer AA --reason closed", plain=True)
    assert "901.64" in warning
    assert "invoice credit F1" in warning
    on(monkeypatch, "2027-09-30")
    report = "report earned --months 12 --until 2027-09-30"
    totals = desk(report)["totals"]
    assert totals["earned_cents"] == 29836
    assert totals["ahead_cents"] == 90164
    suggested = warning.split("Use ")[1].split(" (")[0]
    assert "--amount 901.64" in suggested
    desk(suggested)
    totals = desk(report)["totals"]
    assert totals["ahead_cents"] == 0
    assert totals["net_earned_cents"] == 29836
    assert desk("invoice show F1")["data"]["held_cents"] == 90164
    desk("invoice reverse-credit NEW-F1 --reason mistake")
    assert desk(report)["totals"]["ahead_cents"] == 90164
    assert desk(past, plain=True) == before


def test_gaps_end_at_the_cutoff(desk, monkeypatch):
    term(desk, "CB", "monthly", 100, "2026-01-12", "2027-12-31")
    desk("invoice void F1 --reason range")
    desk("invoice contract CB --customer AA --from 2026-01-01 --to 2026-12-31 --number YEAR")
    desk("invoice issue YEAR")
    on(monkeypatch, "2027-02-15")
    assert desk("report contract-unbilled --as-of 2026-12-31")["totals"]["value_cents"] == 0
    assert desk("report gaps --on 2026-12-31")["totals"]["missing"] == 0


def test_separate_credit_and_split_transfer(desk):
    job(desk)
    bill(desk)
    job(desk, "KK", hour=11)
    bill(desk, "KK")
    payment = " --amount 100 --on 2026-01-12 --method bank_transfer --reference BT2"
    desk("invoice pay IJJ" + payment)
    assert "two bills" in desk("invoice pay IKK" + payment, fail=True)
    desk("invoice pay IKK" + payment + " --separate")
    credit = "invoice credit IJJ --amount 10 --reason delay --credit-number "
    desk(credit + "AA1")
    refusal = desk(credit + "AA2", fail=True)
    assert "AA1" in refusal
    assert "--separate" in refusal
    desk(credit + "AA2 --separate")
    assert desk("invoice show IJJ")["data"]["outstanding_cents"] == 20130


def test_receipt_corrections_are_dated_differences(desk, monkeypatch):
    desk("stock receive --location WH --part FAN --quantity 10 --cost 30")
    read = "stock receipts --part FAN --location WH"
    receipt = next(r["id"] for r in desk(read)["data"] if r["quantity"] == 10)
    jan = "report stock-value --until 2026-01-31"
    closed = desk(jan, plain=True)
    on(monkeypatch, "2026-02-15")
    cmd = f"stock correct-receipt {receipt} --reason paperwork "
    assert desk(cmd + "--quantity 9")["data"]["change_cents"] == -3000
    assert desk(cmd + "--cost 32")["data"]["change_cents"] == 1800
    assert shelf(desk) == 68800
    assert desk("report prices --by-month --since 2026-02-01")["data"][0]["spend_cents"] == -1200
    assert desk(jan, plain=True) == closed
    assert desk("report stock-moves --since 2026-02-01")["data"][0]["cost_cents"] == 4800
    job(desk, quantity=29)
    assert shelf(desk) == 0


def test_additional_fitting_return_restores_exact_value(desk):
    _, part = job(desk, quantity=20)
    desk("stock receive --part FAN --location WH --quantity 2 --cost 30")
    for units, value in [(21, 3000), (20, 6000), (0, 46000)]:
        desk(f"workorder correct-part JJ {part} --quantity {units} --reason inventory")
        assert shelf(desk) == value


def test_upgrade_keeps_the_old_value_and_links_the_quote(run, db_path, clock, monkeypatch):
    import sqlite3

    from fieldmark.db import migrations

    with monkeypatch.context() as patch, sqlite3.connect(db_path, isolation_level=None) as db:
        patch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:25])
        assert migrations.upgrade(db, clock) == 25
        db.executescript("""
        INSERT INTO customers(id,code,name,created_at,updated_at)
            VALUES('a','AA','Account','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z');
        INSERT INTO sites(id,customer_id,code,name,timezone,created_at,updated_at)
            SELECT 's',id,'HQ','Depot','UTC',created_at,updated_at FROM customers;
        INSERT INTO work_orders(id,code,customer_id,site_id,kind,priority,summary,status,
            reported_at,completed_at,created_at,updated_at)
            SELECT 'w','QJ','a','s','corrective','normal','Repair','completed',
              created_at,created_at,created_at,updated_at FROM customers;
        INSERT INTO quotes(id,number,customer_id,site_id,status,work_order_id,created_at,updated_at)
            SELECT 'q','Q1','a','s','accepted','w',created_at,updated_at FROM customers;
        INSERT INTO invoices(id,number,customer_id,status,quote_id,issued_on,due_on,
            subtotal_cents,total_cents,created_at,updated_at)
            SELECT 'i','F1','a','issued','q','2026-01-01','2026-01-31',20000,20000,
              created_at,updated_at FROM customers;
        INSERT INTO invoice_lines(id,invoice_id,kind,description,quantity,unit_price_cents,
            amount_cents,tax_rate_bp,position) VALUES('l','i','labour','Repair',1,20000,20000,0,1);
        INSERT INTO invoices(id,number,customer_id,status,subtotal_cents,total_cents,
            created_at,updated_at)
            SELECT 'd','OLD','a','draft',24000,24000,created_at,updated_at FROM customers;
        INSERT INTO invoice_lines(id,invoice_id,kind,description,quantity,unit_price_cents,
            amount_cents,tax_rate_bp,position,work_order_id)
            VALUES('d1','d','labour','Repair',1,24000,24000,0,1,'w');
        INSERT INTO stock_locations(id,code,name,kind,created_at)
            SELECT 'wh','WH','Shelf','warehouse',created_at FROM customers;
        INSERT INTO parts(id,sku,name,category,unit_cost_cents,sell_price_cents,
            created_at,updated_at)
            SELECT 'fan','FAN','Fan','motor',2000,5000,created_at,updated_at FROM customers;
        INSERT INTO stock_moves(id,part_id,location_id,kind,quantity,unit_cost_cents,
            recorded_at,created_at)
            SELECT 'first','fan','wh','receipt',21,2000,created_at,created_at FROM customers
            UNION ALL SELECT 'second','fan','wh','receipt',10,3000,created_at,created_at
            FROM customers;
        INSERT INTO stock_moves(id,part_id,location_id,kind,quantity,unit_cost_cents,
            work_order_id,recorded_at,created_at)
            SELECT 'fitting','fan','wh','issue',-28,2000,'w',created_at,created_at FROM customers;
        INSERT INTO stock_locations(id,code,name,kind,created_at)
            SELECT 'bin','BIN','Bin','warehouse',created_at FROM customers;
        INSERT INTO stock_moves(id,part_id,location_id,kind,quantity,unit_cost_cents,
            recorded_at,created_at)
            SELECT 'in','fan','bin','receipt',10,3000,created_at,created_at FROM customers
            UNION ALL SELECT 'out','fan','bin','issue',-10,2000,created_at,created_at
            FROM customers;
        INSERT INTO part_reservations(id,part_id,location_id,work_order_id,quantity,status,
            cost_cents,created_at,resolved_at)
            SELECT 'r','fan','wh','w',28,'issued',2000,created_at,created_at FROM customers;
        """)
    db.close()
    assert "fieldmark init" in run("stock", "valuation")[2]
    code, output, errors = run("init")
    assert code == 0, errors
    assert "Existing shelf values retained" in output
    assert "100.00 on empty shelves" in output
    assert "160.00" in run("stock", "valuation")[1]
    assert "F1" in run("invoice", "issue", "OLD")[2]
    assert run("invoice", "void", "OLD", "--reason", "duplicate")[0] == 0
    assert "200.00" in run("report", "job", "QJ")[1]
    assert "F1" in run("invoice", "workorder", "QJ", "--number", "F2")[2]
    rc, _, err = run(
        "workorder", "correct-part", "QJ", "r", "--quantity", "27", "--reason", "spare"
    )
    assert rc == 0, err
    assert "180.00" in run("stock", "valuation")[1]
    rc, _, err = run("stock", "count", "--part", "FAN", "--location", "WH", "--counted", "0")
    assert rc == 0, err
    assert "worth USD 0.00 at cost" in run("stock", "valuation")[1]


def test_quote_issued_before_the_work_closes(desk):
    desk("quote raise --customer AA --site HQ --number Q1 --line labour:repair:2:100")
    desk("quote accept Q1 --work-order QJ")
    desk("invoice from-quote Q1 --number F1")
    desk("invoice issue F1")
    desk("workorder start QJ")
    assert desk("workorder complete QJ --note done")["data"]["status"] == "invoiced"
    assert "F1" in desk("invoice workorder QJ --number F2", fail=True)
    desk("invoice void F1 --reason duplicate")
    assert desk("workorder show QJ")["data"]["status"] == "completed"


def test_prepaid_tax_and_existing_credit(desk, monkeypatch):
    on(monkeypatch, "2027-04-01")
    term(desk, "CY", "annual", 1200, "2027-04-01", "2028-03-31", tax=19)
    desk("invoice issue F1")
    desk("invoice credit F1 --credit-number OLD --reason service --amount 11.90")
    before = desk("report earned --until 2027-05-31", plain=True)
    on(monkeypatch, "2027-06-30")
    result = desk("contract cancel CY --customer AA --reason closed")["data"]["fees"][0]
    assert result["gross_cents"] == 106105
    assert desk("report earned")["totals"]["ahead_cents"] == 89164
    desk(result["action"].split("Use ")[1].split(" (")[0])
    totals = desk("report earned")["totals"]
    assert totals["ahead_cents"] == 0
    assert totals["net_earned_cents"] == 29836
    assert before == desk("report earned --until 2027-05-31", plain=True)


def test_year_movements_leave_january_as_sent(desk, monkeypatch, tmp_path):
    term(desk, "PM", "annual", 1200, "2026-01-01", "2026-12-31", tax=19)
    desk("invoice issue F1")
    desk("invoice pay F1 --amount 1428 --method bank_transfer --reference TX --on 2026-01-12")
    desk("stock receive --part FAN --location WH --quantity 10 --cost 30")
    job(desk, extra="--contract PM")
    desk("quote raise --customer AA --site HQ --number PRICE --line labour:repair:2:100")
    desk("quote accept PRICE --work-order FIXED")
    desk("workorder start FIXED")
    hours = desk(
        "workorder hours FIXED --technician TT --from 2026-01-12T11:00:00Z "
        "--to 2026-01-12T13:00:00Z --rate 120"
    )["data"]["id"]
    desk("workorder complete FIXED --note done")
    desk("invoice from-quote PRICE --number QUOTED")
    desk("invoice issue QUOTED")
    on(monkeypatch, "2026-01-31")
    before = january(desk, tmp_path)
    assert len(before) == 105
    on(monkeypatch, "2026-03-12")
    desk("workorder set-asset JJ --asset PM")
    bill(desk)
    desk(f"workorder correct-hours FIXED {hours} --rate 95 --reason actual")
    desk("invoice void QUOTED --reason error")
    desk("invoice workorder FIXED --number TIME")
    desk("invoice issue TIME")
    receipt = next(
        r["id"]
        for r in desk("stock receipts --part FAN --location WH")["data"]
        if r["quantity"] == 10
    )
    desk(f"stock correct-receipt {receipt} --cost 40 --reason delivery")
    desk("stock add-location --code DEPOT --name Store --kind warehouse")
    desk("stock transfer --part FAN --quantity 6 --from WH --to DEPOT")
    notice = desk("contract cancel PM --customer AA --reason closed")["data"]["fees"][0]
    desk(notice["action"].split("Use ")[1].split(" (")[0])
    assert before == january(desk, tmp_path)


def test_days_served_before_a_cancellation_reach_a_bill(desk, monkeypatch):
    """620.00 a month, cancelled on the 12th: twelve days are owed, whoever asks first."""
    contract(desk, "CB", price=620)
    contract(desk, "CC", price=620)
    desk("invoice contract CC --customer AA --number C1 --from 2026-01-01 --to 2026-01-05")
    desk("invoice issue C1")
    said = desk("contract cancel CB --customer AA --reason closed", plain=True)
    assert "invoice contract CB --customer AA --from 2026-01-01 --to 2026-01-12" in said
    said = desk("contract cancel CC --customer AA --reason closed", plain=True)
    assert "--from 2026-01-06 --to 2026-01-12" in said
    on(monkeypatch, "2026-02-02")
    gaps = {row["code"]: row for row in desk("report gaps --on 2026-01-31")["data"]}
    assert gaps["CB"]["oldest_missing"] == "2026-01-01"
    assert gaps["CC"]["oldest_missing"] == "2026-01-06"
    found = desk("run --month 2026-01")["data"]
    assert {line["contract_code"]: line["total_cents"] for line in found["lines"]} == {
        "CB": 28560,
        "CC": 16660,
    }
    assert desk("report contract-unbilled --as-of 2026-01-31")["totals"]["value_cents"] == 38000
    for line in found["lines"]:
        desk(f"invoice issue {line['invoice_number']} --on 2026-01-31")
    again = desk("run --month 2026-01")["data"]
    assert (again["billed"], again["skipped"], again["failed"]) == (0, 2, 0)
    assert desk("report gaps --on 2026-01-31")["data"] == []
    assert desk("run --month 2026-02")["data"]["lines"] == []


def test_hours_on_a_quoted_job_name_the_agreed_price(desk, run):
    desk("quote raise --customer AA --site HQ --number Q1 --line labour:repair:1:400")
    desk("quote send Q1")
    desk("quote accept Q1 --work-order QJ")
    desk("workorder start QJ")
    desk(
        "workorder hours QJ --technician TT --from 2026-01-12T07:00:00Z "
        "--to 2026-01-12T12:00:00Z --rate 90"
    )
    desk("workorder complete QJ --note done")
    assert "400.00" in desk("report unbilled", plain=True)
    code, _, warning = run(*shlex.split("invoice workorder QJ --number F1"))
    assert code == 0
    for words in ("400.00", "quote Q1", "invoice void F1", "invoice from-quote Q1"):
        assert words in warning
    desk("invoice void F1 --reason price")
    assert desk("invoice from-quote Q1 --number F2")["data"]["total_cents"] == 40000


def test_the_printed_command_keeps_the_tax_rate(desk, run):
    """Typed word for word, the advice bills the agreed price at the rate just named."""
    desk("quote raise --customer AA --site HQ --number Q1 --line labour:repair:1:366.50")
    desk("quote send Q1")
    desk("quote accept Q1 --work-order QJ")
    desk("workorder start QJ")
    desk(
        "workorder hours QJ --technician TT --from 2026-01-12T07:00:00Z "
        "--to 2026-01-12T12:00:00Z --rate 97.50"
    )
    desk("workorder complete QJ --note done")
    _, _, untaxed = run(*shlex.split("invoice workorder QJ --number F0"))
    assert "--tax-rate" not in untaxed
    desk("invoice void F0 --reason price")
    _, _, warning = run(*shlex.split("invoice workorder QJ --number F1 --tax-rate 20"))
    withdraw, replace = warning.split(" use ")[1].strip().split(" then ")
    desk(withdraw.replace("TEXT", "price"))
    drafted = desk(replace)["data"]
    assert (drafted["number"], drafted["tax_cents"], drafted["total_cents"]) == (
        "NEW-F1",
        7330,
        43980,
    )
