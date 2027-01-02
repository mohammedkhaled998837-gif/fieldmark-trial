"""Helpers the money and export tests share: one job, one invoice, one payment.

Four test modules ask the same questions of the same book, so the book is built
here once. They are ordinary functions rather than fixtures because a test that
needs two invoices calls the builder twice.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime

Run = Callable[..., tuple[int, str, str]]

UTC_DAY = "2026-03-02"

#: A new invoice number for every example, so a book that keeps the invoices of
#: the examples before it still has no two of them sharing a number.
SERIAL = itertools.count(1)

#: The moves a manager can make on an invoice, in any order.
BOOK_OPS = ("pay", "credit", "reverse", "void")


@contextmanager
def work_day(store, day):
    """Set up historical work before returning to the collection desk."""
    from fieldmark.clock import FrozenClock

    current = store.clock
    try:
        store.clock = FrozenClock(datetime.fromisoformat(day + "T12:00:00+00:00"))
        yield
    finally:
        store.clock = current


def _invoice(
    store, account, site, contract, technician, *, code: str = "WO-900", part=False, tax: int = 0
):
    from fieldmark.domain.billing import BillingService
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    order = WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    if part:
        _issue_a_part(store, order.id)

    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=store.clock.now().replace(hour=9, minute=0, second=0, microsecond=0),
        ended_at=store.clock.now().replace(hour=11, minute=0, second=0, microsecond=0),
        rate_cents=8_500,
        billable=True,
    )
    lifecycle.complete(order.id, resolution_note="Fixed")
    billing = BillingService(store)
    invoice = billing.invoice_work_order(order.id, number=f"INV-{code[3:]}", tax_rate_bp=tax)
    return billing, invoice


def _issue_a_part(store, work_order_id: str) -> None:
    """Put one part on the job, so its invoice carries a second line."""
    from fieldmark.domain.inventory import InventoryRepository

    inventory = InventoryRepository(store)
    item = inventory.add_part(
        sku="FLT-900",
        name="Filter",
        category="consumable",
        unit_cost_cents=1_500,
        sell_price_cents=4_000,
    )
    shelf = inventory.add_location(code="WH-90", name="Van", kind="warehouse")
    inventory.record_move(part_id=item.id, location_id=shelf.id, kind="receipt", quantity=3)
    reservation = inventory.reserve(
        work_order_id=work_order_id, part_id=item.id, location_id=shelf.id, quantity=1
    )
    inventory.issue(reservation.id)


def _issued(
    store,
    account,
    site,
    contract,
    *,
    code: str,
    technician_code: str,
    part: bool = False,
    tax: int = 0,
    issued_on: str = UTC_DAY,
):
    """A technician, one completed job, and its invoice, already issued."""
    from fieldmark.domain.technicians import TechnicianRepository

    technician = TechnicianRepository(store).create(
        code=technician_code, name=f"Technician {technician_code}"
    )
    with work_day(store, min(issued_on, UTC_DAY)):
        billing, invoice = _invoice(
            store, account, site, contract, technician, code=code, part=part, tax=tax
        )
    billing.issue(invoice.id, issued_on=issued_on)
    return billing, invoice


def _credit(billing, invoice, *, number: str, amount: int, reason: str, day: str = UTC_DAY):
    """Take money off an invoice the way a manager would."""
    return billing.credit(
        invoice.id, number=number, amount_cents=amount, reason=reason, issued_on=day
    )


def _pay(billing, invoice, *, amount: int, method: str = "bank_transfer", day: str = UTC_DAY):
    """Record money received against an invoice."""
    return billing.record_payment(invoice.id, amount_cents=amount, received_on=day, method=method)


def _an_asset(store, site):
    from fieldmark.domain.assets import AssetRepository

    found = AssetRepository(store).list_for_site(site.id)
    assert found, "the site needs an asset for cover"
    return found[0].id


def _contract_fee(billing, invoice) -> int:
    """What an invoice charges for contract time, with nothing else on it."""
    return sum(
        line.amount_cents for line in billing.lines(invoice.id) if line.kind == "contract_fee"
    )


def _job(store, contract, asset, technician, code: str, *, reported: datetime):
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    order = orders.create(
        code=code,
        customer_id=contract.customer_id,
        site_id=asset.site_id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=reported,
    )
    return order, WorkOrderLifecycle(store)


def _booked_job(store, account, site, contract, technician, *, code: str):
    """A job under the contract, attended for two hours by one technician."""
    from fieldmark.domain.workorder_labour import WorkOrderLabour
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    order = WorkOrderRepository(store).create(
        code=code,
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=store.clock.now().replace(hour=9, minute=0, second=0, microsecond=0),
    )
    lifecycle = WorkOrderLifecycle(store)
    lifecycle.start(order.id)
    WorkOrderLabour(store).add(
        work_order_id=order.id,
        technician_id=technician.id,
        started_at=store.clock.now().replace(hour=9, minute=0, second=0, microsecond=0),
        ended_at=store.clock.now().replace(hour=11, minute=0, second=0, microsecond=0),
        rate_cents=8_500,
        billable=True,
    )
    return order, lifecycle


def _reported_job(run: Run) -> None:
    """The one job on the prepared chiller, opened from the command line as WO-1."""
    status, _, err = run(
        "workorder",
        "open",
        "--customer",
        "ACME",
        "--site",
        "HQ",
        "--asset",
        "CH-01",
        "--code",
        "WO-1",
        "--kind",
        "corrective",
        "--priority",
        "high",
        "--summary",
        "Chiller tripped",
        "--reported",
        "2026-03-02T09:00:00Z",
    )
    assert status == 0, err
