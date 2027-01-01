"""Reading work orders in from a CSV file."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

Run = Callable[..., tuple[int, str, str]]

HEADER = "code,customer,site,kind,priority,summary\n"


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "orders.csv"
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def test_every_row_becomes_a_work_order(prepared: Run, tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "WO-1,ACME,HQ,corrective,high,Chiller tripped\n"
        "WO-2,ACME,HQ,preventive,normal,Quarterly visit\n",
    )
    status, out, err = prepared("import", "workorders", "--from", str(path))
    assert status == 0, err
    assert "created 2, skipped 0, failed 0" in out
    status, out, _ = prepared("workorder", "show", "WO-2")
    assert status == 0
    assert "Quarterly visit" in out


def test_a_code_already_in_the_book_is_skipped(prepared: Run, tmp_path: Path) -> None:
    prepared(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--code",
        "WO-1",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "First report",
    )
    path = _write(tmp_path, "WO-1,ACME,HQ,corrective,high,Second report\n")
    status, out, err = prepared("import", "workorders", "--from", str(path))
    assert status == 0, err
    assert "created 0, skipped 1, failed 0" in out


def test_a_bad_row_is_reported_and_the_run_answers_negatively(
    prepared: Run, tmp_path: Path
) -> None:
    path = _write(
        tmp_path,
        "WO-3,NOPE,HQ,corrective,high,Unknown customer\n"
        "WO-4,ACME,HQ,corrective,high,Known customer\n",
    )
    status, out, _ = prepared("import", "workorders", "--from", str(path))
    assert status == 1
    assert "created 1, skipped 0, failed 1" in out
    assert "line 2" in out


def test_a_file_without_the_columns_is_refused(prepared: Run, tmp_path: Path) -> None:
    path = tmp_path / "wrong.csv"
    path.write_text("code,summary\nWO-9,Missing columns\n", encoding="utf-8")
    status, _, err = prepared("import", "workorders", "--from", str(path))
    assert status == 2
    assert "no customer, site, kind, priority column" in err


PART_HEADER = "sku,name,category,cost,price,unit,reorder_point\n"


def _write_parts(path: Path, *rows: str) -> str:
    """Write a parts file with the header already in place."""
    path.write_text(PART_HEADER + "".join(f"{row}\n" for row in rows), encoding="utf-8")
    return str(path)


def test_parts_are_read_from_a_file(prepared: Run, tmp_path: Path) -> None:
    source = _write_parts(
        tmp_path / "parts.csv",
        "FILT-1,Filter,consumable,12.00,19.50,each,4",
        "BELT-2,Belt,drive,8.00,14.00,each,2",
    )
    status, out, err = prepared("import", "parts", "--from", source)
    assert status == 0, err
    assert "created 2, skipped 0, failed 0" in out
    status, out, _ = prepared("stock", "parts")
    assert status == 0
    assert "FILT-1" in out


def test_a_sku_already_in_the_catalogue_is_skipped(prepared: Run, tmp_path: Path) -> None:
    prepared(
        "stock",
        "add-part",
        "--sku",
        "FILT-1",
        "--name",
        "Filter",
        "--category",
        "consumable",
        "--cost",
        "12.00",
        "--price",
        "19.50",
    )
    path = tmp_path / "parts.csv"
    path.write_text(PART_HEADER + "FILT-1,Filter,consumable,12.00,19.50,each,4\n", encoding="utf-8")
    status, out, err = prepared("import", "parts", "--from", str(path))
    assert status == 0, err
    assert "created 0, skipped 1, failed 0" in out


def test_a_part_row_with_a_bad_price_is_reported(prepared: Run, tmp_path: Path) -> None:
    path = tmp_path / "parts.csv"
    path.write_text(
        PART_HEADER + "FILT-9,Filter,consumable,12.005,19.50,each,4\n", encoding="utf-8"
    )
    status, out, _ = prepared("import", "parts", "--from", str(path))
    assert status == 1
    assert "line 2" in out


def test_all_or_nothing_rolls_the_whole_file_back(prepared: Run, tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "WO-90,ACME,HQ,corrective,high,Good row\nWO-91,NOPE,HQ,corrective,high,Bad customer\n",
    )
    status, out, _ = prepared("import", "workorders", "--from", str(path), "--all-or-nothing")
    assert status == 1
    assert "nothing was written: the file was rolled back" in out
    status, out, _ = prepared("workorder", "show", "WO-90")
    assert status != 0


def test_without_the_flag_good_rows_stay(prepared: Run, tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "WO-92,ACME,HQ,corrective,high,Good row\nWO-93,NOPE,HQ,corrective,high,Bad customer\n",
    )
    status, _out, _ = prepared("import", "workorders", "--from", str(path))
    assert status == 1
    status, shown, _ = prepared("workorder", "show", "WO-92")
    assert status == 0
    assert "WO-92" in shown


def test_parts_can_be_imported_all_or_nothing(prepared: Run, tmp_path: Path) -> None:
    source = _write_parts(
        tmp_path / "parts.csv",
        "FILT-30,Filter,consumable,12.00,19.50,each,4",
        "FILT-31,Belt,drive,8.005,14.00,each,2",
    )
    status, out, _ = prepared("import", "parts", "--from", source, "--all-or-nothing")
    assert status == 1
    assert "rolled back" in out
    status, out, _ = prepared("stock", "parts")
    assert status == 0
    assert "FILT-30" not in out


def test_customers_and_assets_can_be_imported(prepared: Run, tmp_path: Path) -> None:
    customers = tmp_path / "customers.csv"
    customers.write_text(
        "code,name,email,terms\nNW-1,Northwind,nw@example.com,45\n", encoding="utf-8"
    )
    status, out, err = prepared("import", "customers", "--from", str(customers))
    assert status == 0, err
    assert "created 1, skipped 0, failed 0" in out
    status, out, _ = prepared("import", "customers", "--from", str(customers))
    assert "created 0, skipped 1, failed 0" in out

    assets = tmp_path / "assets.csv"
    assets.write_text(
        "customer,site,code,name,category\nACME,HQ,CH-9,Chiller,chiller\n", encoding="utf-8"
    )
    status, out, err = prepared("import", "assets", "--from", str(assets))
    assert status == 0, err
    assert "created 1, skipped 0, failed 0" in out
    status, shown, _ = prepared("asset", "show", "--customer", "ACME", "--site", "HQ", "CH-9")
    assert status == 0
    assert "Chiller" in shown


def test_a_json_import_prints_one_envelope_even_when_it_fails(
    prepared: Run, tmp_path: Path
) -> None:
    """A caller that asked for JSON has to be able to parse what it gets.

    The import commands printed their progress as plain text before the
    envelope, and a file with a column missing printed a sentence and exit 2
    with no JSON at all, so `fieldmark --json import parts ... | jq` failed.
    """
    good = tmp_path / "parts.csv"
    good.write_text(
        "sku,name,category,cost,price\nFILT-7,Filter,consumable,10.00,19.00\n", encoding="utf-8"
    )
    status, out, err = prepared("--json", "import", "parts", "--from", str(good))
    assert status == 0, err
    assert json.loads(out)["ok"] is True

    bad = tmp_path / "bad.csv"
    bad.write_text("sku,name\nFILT-8,Filter\n", encoding="utf-8")
    status, out, err = prepared("--json", "import", "parts", "--from", str(bad))
    assert status == 2
    payload = json.loads(err)
    assert payload["ok"] is False
    assert "cost" in json.dumps(payload)


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("customers", "code,name,email,terms\nNW-1,Northwind,nw@example.com,45\n"),
        ("assets", "customer,site,code,name,category\nACME,HQ,CH-9,Chiller,chiller\n"),
        ("parts", PART_HEADER + "FILT-1,Filter,consumable,12.00,19.50,each,4\n"),
        ("workorders", HEADER + "WO-1,ACME,HQ,corrective,high,Chiller tripped\n"),
    ],
)
def test_a_file_saved_by_excel_as_csv_utf8_is_read(
    prepared: Run, tmp_path: Path, kind: str, body: str
) -> None:
    source = tmp_path / "excel.csv"
    source.write_text(body, encoding="utf-8-sig")
    status, out, err = prepared("import", kind, "--from", str(source))
    assert status == 0, err
    assert "created 1, skipped 0, failed 0" in out
