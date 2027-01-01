"""What the parts cost the last time they arrived, against the time before.

A supplier does not announce a price rise; the receipt does. This reads the
receipts in the window and compares the unit cost on the first one with the cost
on the last one, so a buyer can see which parts quietly got dearer and by how
much, weighted by what is still on the shelf.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.clock import local_day, parse_instant
from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants
from fieldmark.money import divide_rounded


@dataclass(frozen=True)
class PartPrice:
    """One part's cost on its first and last receipt in the window."""

    sku: str
    name: str
    receipts: int
    first_cents: int
    last_cents: int
    change_cents: int
    change_bp: int
    on_hand: int

    @property
    def dearer(self) -> bool:
        """Whether the part costs more on the last receipt than on the first."""
        return self.change_cents > 0


@dataclass(frozen=True)
class PriceBand:
    """One band of price movement, the parts in it and what is on the shelf."""

    band: str
    parts: int
    on_hand: int
    average_change_bp: int


PRICE_BANDS = (
    ("cheaper", -100_000, -1),
    ("unchanged", 0, 0),
    ("up to a tenth dearer", 1, 999),
    ("over a tenth dearer", 1000, 100_000),
)


def _price_band(change_bp: int) -> str:
    """Which band a part's price movement falls in."""
    for name, low, high in PRICE_BANDS:
        if low <= change_bp <= high:
            return name
    return "over a tenth dearer"


def prices_by_band(report: PriceReport) -> list[PriceBand]:
    """Gather the parts by how much their cost moved between the receipts.

    A part per row says which line to reprice. The bands say whether the shelf
    is carrying a general rise or a handful of lines, which is the difference
    between renegotiating a contract and fixing a price list.
    """
    order = {name: index for index, (name, _, _) in enumerate(PRICE_BANDS)}
    gathered: dict[str, dict[str, int]] = {}
    for row in report.rows:
        band = _price_band(row.change_bp)
        seen = gathered.setdefault(band, {"parts": 0, "on_hand": 0, "change": 0})
        seen["parts"] += 1
        seen["on_hand"] += row.on_hand
        seen["change"] += row.change_bp
    bands = [
        PriceBand(
            band=name,
            parts=counts["parts"],
            on_hand=counts["on_hand"],
            average_change_bp=round(counts["change"] / counts["parts"]),
        )
        for name, counts in gathered.items()
    ]
    return sorted(bands, key=lambda item: (order.get(item.band, 9), item.band))


@dataclass(frozen=True)
class PriceReport:
    """Every part that arrived more than once in the window, the steepest first."""

    since: str
    until: str
    rows: list[PartPrice] = field(default_factory=list)

    @property
    def dearer(self) -> int:
        """How many parts cost more on the last receipt than on the first."""
        return sum(1 for row in self.rows if row.dearer)

    @property
    def cheaper(self) -> int:
        """How many got cheaper."""
        return sum(1 for row in self.rows if row.change_cents < 0)


FIRST_RECEIPT_SQL = (
    "SELECT m.part_id AS part_id, m.unit_cost_cents AS cost FROM stock_moves m"
    " WHERE m.kind = 'receipt' AND m.recorded_at >= ? AND m.recorded_at < ?"
    " AND m.recorded_at = (SELECT min(m2.recorded_at) FROM stock_moves m2"
    "  WHERE m2.part_id = m.part_id AND m2.kind = 'receipt'"
    "  AND m2.recorded_at >= ? AND m2.recorded_at < ?)"
    " ORDER BY m.recorded_at, m.id"
)

LAST_RECEIPT_SQL = (
    "SELECT m.part_id AS part_id, m.unit_cost_cents AS cost FROM stock_moves m"
    " WHERE m.kind = 'receipt' AND m.recorded_at >= ? AND m.recorded_at < ?"
    " AND m.recorded_at = (SELECT max(m2.recorded_at) FROM stock_moves m2"
    "  WHERE m2.part_id = m.part_id AND m2.kind = 'receipt'"
    "  AND m2.recorded_at >= ? AND m2.recorded_at < ?)"
    " ORDER BY m.recorded_at DESC, m.id DESC"
)


def _receipt_cost(store: Store, *, window: Window, newest: bool) -> dict[str, int]:
    """The unit cost on the first or the last receipt of each part in the window.

    The two statements are written out rather than assembled: a query built by
    joining strings is a query nobody can read in a review, and the rule about
    money written once applies to the reading side too.
    """
    statement = LAST_RECEIPT_SQL if newest else FIRST_RECEIPT_SQL
    rows = store.query_all(statement, (*instants(store, window.start, window.end),) * 2)
    return {row.text("part_id"): row.integer("cost") for row in rows}


def part_prices(store: Store, *, window: Window) -> PriceReport:
    """What each part cost on its first and its last receipt in the window."""
    first = _receipt_cost(store, window=window, newest=False)
    last = _receipt_cost(store, window=window, newest=True)
    rows = store.query_all(
        "SELECT p.id AS part_id, p.sku AS sku, p.name AS name,"
        " count(*) AS receipts,"
        " coalesce((SELECT sum(m2.quantity) FROM stock_ledger m2"
        " WHERE m2.part_id = p.id), 0) AS on_hand"
        " FROM parts p JOIN stock_moves m ON m.part_id = p.id"
        " WHERE m.kind = 'receipt' AND m.recorded_at >= ? AND m.recorded_at < ?"
        " GROUP BY p.id, p.sku, p.name",
        instants(store, window.start, window.end),
    )
    found = []
    for row in rows:
        part_id = row.text("part_id")
        before = first.get(part_id)
        after = last.get(part_id)
        if before is None or after is None:
            continue
        change = after - before
        found.append(
            PartPrice(
                sku=row.text("sku"),
                name=row.text("name"),
                receipts=row.integer("receipts"),
                first_cents=before,
                last_cents=after,
                change_cents=change,
                change_bp=0 if before == 0 else divide_rounded(change * 10_000, before),
                on_hand=row.integer("on_hand"),
            )
        )
    found.sort(key=lambda row: (-row.change_bp, row.sku))
    return PriceReport(since=window.since, until=window.until, rows=found)


@dataclass(frozen=True)
class SupplierPrices:
    """One supplier's parts in the window, and how their cost moved."""

    supplier_code: str
    parts: int
    dearer: int
    on_hand: int
    average_change_bp: int


def prices_by_supplier(store: Store, report: PriceReport) -> list[SupplierPrices]:
    """Gather the price movements under the supplier who charged them.

    A part at a time is a line in a catalogue. A supplier at a time is a
    conversation, and usually a better one: a buyer who can say that four parts
    from the same place went up a fifth in six months has something to negotiate
    with, and no per-part list makes that case. Parts with nobody recorded
    against them are gathered under ``unassigned`` rather than dropped.
    """
    names = {
        row.text("id"): row.text("code")
        for row in store.query_all("SELECT id, code FROM suppliers", ())
    }
    owners = {
        row.text("sku"): row.optional_text("supplier_id")
        for row in store.query_all("SELECT sku, supplier_id FROM parts", ())
    }
    gathered: dict[str, list[PartPrice]] = {}
    for row in report.rows:
        supplier_id = owners.get(row.sku)
        code = names.get(supplier_id, "unassigned") if supplier_id else "unassigned"
        gathered.setdefault(code, []).append(row)
    lines = [
        SupplierPrices(
            supplier_code=code,
            parts=len(rows),
            dearer=sum(1 for row in rows if row.dearer),
            on_hand=sum(row.on_hand for row in rows),
            average_change_bp=divide_rounded(sum(row.change_bp for row in rows), len(rows)),
        )
        for code, rows in gathered.items()
    ]
    lines.sort(key=lambda row: (-row.average_change_bp, -row.parts, row.supplier_code))
    return lines


@dataclass(frozen=True)
class MonthPrices:
    """One month of buying parts: how much came in and what it cost a piece."""

    month: str
    receipts: int
    parts: int
    units: int
    spend_cents: int
    average_cents: int


def prices_by_month(store: Store, *, window: Window) -> list[MonthPrices]:
    """Gather the receipts under the month they arrived, newest month first.

    The part view says which shelf got dearer and the supplier view who charged
    it. The month says when the buying got dearer across the board: a month
    where the average piece costs a tenth more than the month before is a
    supplier reprice or a change of what the work uses, and a per-part row
    cannot show the difference between one bad line and a general rise.
    """
    rows = store.query_all(
        "SELECT m.recorded_at AS recorded_at, m.part_id AS part_id,"
        " m.quantity AS units,m.value_cents AS spend,m.kind"
        " FROM stock_ledger m WHERE m.kind IN ('receipt','receipt_change')"
        " AND m.recorded_at >= ? AND m.recorded_at < ?",
        instants(store, window.start, window.end),
    )
    totals: dict[str, list[int]] = {}
    parts_seen: dict[str, set[str]] = {}
    for row in rows:
        # The month is where the shelf is: a receipt booked just after midnight
        # on the first belongs to the month that has just started.
        arrived_on = local_day(parse_instant(row.text("recorded_at")), store.zone)
        month = arrived_on.strftime("%Y-%m")
        counted = totals.setdefault(month, [0, 0, 0])
        counted[0] += int(row.text("kind") == "receipt")
        counted[1] += row.integer("units")
        counted[2] += row.integer("spend")
        parts_seen.setdefault(month, set()).add(row.text("part_id"))
    found = []
    for month, counted in sorted(totals.items(), reverse=True):
        units = counted[1]
        spend = counted[2]
        found.append(
            MonthPrices(
                month=month,
                receipts=counted[0],
                parts=len(parts_seen[month]),
                units=units,
                spend_cents=spend,
                average_cents=0 if units <= 0 or spend < 0 else divide_rounded(spend, units),
            )
        )
    return found
