"""Reading records in from a CSV a spreadsheet produced."""

from __future__ import annotations

import csv
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import click

from fieldmark.cli.context import CliContext
from fieldmark.cli.output import emit_record
from fieldmark.cli.resolve import customer as resolve_customer
from fieldmark.cli.resolve import site as resolve_site
from fieldmark.db.store import Store
from fieldmark.domain.assets import AssetRepository
from fieldmark.domain.customers import CustomerRepository
from fieldmark.domain.inventory import InventoryRepository
from fieldmark.domain.workorders import WorkOrderRepository
from fieldmark.errors import FieldmarkError, ValidationError
from fieldmark.money import parse_cents

REQUIRED_COLUMNS = ("code", "customer", "site", "kind", "priority", "summary")
PART_COLUMNS = ("sku", "name", "category", "cost", "price")
CUSTOMER_COLUMNS = ("code", "name")
ASSET_COLUMNS = ("customer", "site", "code", "name", "category")


@dataclass
class Imported:
    """What one import run did, in counts and in reasons."""

    created: int = 0
    skipped: int = 0
    failed: int = 0

    def describe(self) -> str:
        return f"created {self.created}, skipped {self.skipped}, failed {self.failed}"


@click.group(name="import")
def group() -> None:
    """Read records in from a file another program wrote."""


def _read(source: Path, columns: tuple[str, ...]) -> list[dict[str, str]]:
    """Read the file, refusing one that is missing a column it needs.

    The refusal is a typed error rather than a sentence on the way past, so a
    caller that asked for JSON gets one envelope and a code it can read.
    """
    with source.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [name for name in columns if name not in (reader.fieldnames or [])]
        if missing:
            raise ValidationError(
                f"the file has no {', '.join(missing)} column",
                field=missing[0],
                missing=missing,
            )
        return list(reader)


SOURCE_OPTION = click.option(
    "--from",
    "source",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="CSV file to read.",
)
ALL_OR_NOTHING_OPTION = click.option(
    "--all-or-nothing",
    is_flag=True,
    default=False,
    help="Roll the whole file back if any row cannot be used.",
)


def _run(
    context: CliContext,
    source: Path,
    columns: tuple[str, ...],
    action: Callable[[Store, dict[str, str]], bool],
    *,
    all_or_nothing: bool,
) -> int:
    """Read a file, apply one action per row, and report what happened.

    ``action`` answers True when it wrote a row and False when the row was
    already there. A row that raises is counted and reported with its line.
    """
    store = context.store(write=True)
    rows = _read(source, columns)
    tally = Imported()
    problems: list[str] = []
    guard: Any = store.transaction() if all_or_nothing else nullcontext()
    try:
        with guard:
            for number, row in enumerate(rows, start=2):
                try:
                    if action(store, row):
                        tally.created += 1
                    else:
                        tally.skipped += 1
                except FieldmarkError as refused:
                    tally.failed += 1
                    problems.append(f"line {number}: {refused.message}")
                    if all_or_nothing:
                        raise
    except FieldmarkError:
        _report(context, tally, problems, rolled_back=True)
        return 1
    _report(context, tally, problems)
    return 1 if tally.failed else 0


def _report(
    context: CliContext, tally: Imported, problems: list[str], *, rolled_back: bool = False
) -> None:
    """Say what the file did: one envelope in JSON, one line a problem in text."""
    sentence = "nothing was written: the file was rolled back" if rolled_back else tally.describe()
    emit_record(
        context,
        data={**asdict(tally), "problems": problems, "rolled_back": rolled_back},
        sentence=sentence,
    )
    if not context.json_output:
        for problem in problems:
            click.echo(problem)


@group.command("workorders")
@SOURCE_OPTION
@ALL_OR_NOTHING_OPTION
@click.pass_obj
def import_workorders(context: CliContext, source: Path, all_or_nothing: bool) -> int:
    """Open a work order for every row, skipping the codes already there."""
    return _run(context, source, REQUIRED_COLUMNS, _work_order_row, all_or_nothing=all_or_nothing)


def _work_order_row(store: Store, row: dict[str, str]) -> bool:
    """Open one work order, or say it was already in the book."""
    orders = WorkOrderRepository(store)
    account = resolve_customer(store, row["customer"] or "")
    place = resolve_site(store, account.id, row["site"] or "")
    if orders.find_by_code(row["code"] or "") is not None:
        return False
    orders.create(
        code=row["code"] or "",
        customer_id=account.id,
        site_id=place.id,
        kind=row["kind"] or "",
        priority=row["priority"] or "",
        summary=row["summary"] or "",
    )
    return True


@group.command("parts")
@SOURCE_OPTION
@ALL_OR_NOTHING_OPTION
@click.pass_obj
def import_parts(context: CliContext, source: Path, all_or_nothing: bool) -> int:
    """Add every part in the file, skipping SKUs already in the catalogue."""
    return _run(context, source, PART_COLUMNS, _part_row, all_or_nothing=all_or_nothing)


def _part_row(store: Store, row: dict[str, str]) -> bool:
    """Add one part, or say it was already in the catalogue."""
    inventory = InventoryRepository(store)
    if inventory.find_by_sku(row["sku"] or "") is not None:
        return False
    try:
        reorder = int(row.get("reorder_point") or 0)
    except ValueError as refused:
        raise ValidationError(f"reorder_point is not a whole number: {refused}") from refused
    inventory.add_part(
        sku=row["sku"] or "",
        name=row["name"] or "",
        category=row["category"] or "",
        unit_cost_cents=parse_cents(row["cost"] or "0", field="cost"),
        sell_price_cents=parse_cents(row["price"] or "0", field="price"),
        unit=row.get("unit") or "each",
        reorder_point=reorder,
    )
    return True


@group.command("customers")
@SOURCE_OPTION
@ALL_OR_NOTHING_OPTION
@click.pass_obj
def import_customers(context: CliContext, source: Path, all_or_nothing: bool) -> int:
    """Open an account for every row, skipping the codes already there."""
    return _run(context, source, CUSTOMER_COLUMNS, _customer_row, all_or_nothing=all_or_nothing)


def _customer_row(store: Store, row: dict[str, str]) -> bool:
    """Open one customer, or say it was already on the books."""
    customers = CustomerRepository(store)
    if customers.find_by_code(row["code"] or "") is not None:
        return False
    terms = (row.get("terms") or "").strip()
    customers.create(
        code=row["code"] or "",
        name=row["name"] or "",
        billing_email=(row.get("email") or "").strip() or None,
        payment_terms_days=int(terms) if terms else 30,
    )
    return True


@group.command("assets")
@SOURCE_OPTION
@ALL_OR_NOTHING_OPTION
@click.pass_obj
def import_assets(context: CliContext, source: Path, all_or_nothing: bool) -> int:
    """Record an asset for every row, skipping the tags already on the site."""
    return _run(context, source, ASSET_COLUMNS, _asset_row, all_or_nothing=all_or_nothing)


def _maybe(value: str | None) -> str | None:
    """A cell that was left empty is nothing, not an empty string."""
    return (value or "").strip() or None


def _asset_row(store: Store, row: dict[str, str]) -> bool:
    """Record one asset, or say that tag is already on the site."""
    assets = AssetRepository(store)
    account = resolve_customer(store, row["customer"] or "")
    place = resolve_site(store, account.id, row["site"] or "")
    if assets.find_by_code(place.id, row["code"] or "") is not None:
        return False
    assets.create(
        site_id=place.id,
        code=row["code"] or "",
        name=row["name"] or "",
        category=row["category"] or "",
        manufacturer=_maybe(row.get("manufacturer")),
        model=_maybe(row.get("model")),
        serial_number=_maybe(row.get("serial")),
        warranty_until=_maybe(row.get("warranty")),
    )
    return True
