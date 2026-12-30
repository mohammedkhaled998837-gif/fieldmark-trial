"""What a contract earns for the equipment it has to look after.

The cover page says how much of the estate the window's work reached and the
margin page says what the contract left after the work it did. Neither answers
the question a renewal is priced from: what the fee is worth per machine the
contract has promised to look after. A fee that was fine for six machines is a
different agreement once the estate has grown to sixteen.

The machines are the ones covered today, and the fee is the contract's own price
spread over the year by its billing cadence, so a monthly agreement and an
annual one are read on the same footing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fieldmark.db.store import Store
from fieldmark.domain.reporting.window import Window, instants

PERIODS_PER_YEAR = {"monthly": 12, "quarterly": 4, "annual": 1}


@dataclass(frozen=True)
class CoverValue:
    """One live contract, its estate and what the fee comes to per machine."""

    code: str
    customer_code: str
    machines: int
    annual_cents: int
    fee_per_machine_cents: int
    jobs: int


@dataclass(frozen=True)
class CoverValueReport:
    """Every live contract with cover on it, the thinnest fee per machine first."""

    since: str
    until: str
    rows: list[CoverValue] = field(default_factory=list)

    @property
    def machines(self) -> int:
        """Machines covered across the contracts listed."""
        return sum(row.machines for row in self.rows)

    @property
    def annual_cents(self) -> int:
        """What those contracts bill in a year between them."""
        return sum(row.annual_cents for row in self.rows)


def cover_values(store: Store, *, window: Window | None = None) -> CoverValueReport:
    """Price every live contract against the equipment it carries."""
    rows = store.query_all(
        "SELECT c.code AS code, cu.code AS customer_code, c.price_cents AS price,"
        " c.billing_cadence AS cadence, count(ca.asset_id) AS machines,"
        " (SELECT count(*) FROM work_orders w WHERE w.contract_id = c.id"
        "  AND (? IS NULL OR (w.reported_at >= ? AND w.reported_at < ?))) AS jobs"
        " FROM service_contracts c"
        " JOIN customers cu ON cu.id = c.customer_id"
        " LEFT JOIN contract_assets ca ON ca.contract_id = c.id"
        " WHERE c.status IN ('active', 'suspended')"
        " GROUP BY c.id, c.code, cu.code, c.price_cents, c.billing_cadence"
        " HAVING count(ca.asset_id) > 0",
        (
            None if window is None else window.since,
            *(instants(store, window.start, window.end) if window is not None else (None, None)),
        ),
    )
    found = []
    for row in rows:
        machines = row.integer("machines")
        annual = row.integer("price") * PERIODS_PER_YEAR.get(row.text("cadence"), 1)
        found.append(
            CoverValue(
                code=row.text("code"),
                customer_code=row.text("customer_code"),
                machines=machines,
                annual_cents=annual,
                fee_per_machine_cents=annual // machines if machines else 0,
                jobs=row.integer("jobs"),
            )
        )
    found.sort(key=lambda row: (row.fee_per_machine_cents, row.code))
    since = window.since if window is not None else ""
    until = window.until if window is not None else ""
    return CoverValueReport(since=since, until=until, rows=found)
