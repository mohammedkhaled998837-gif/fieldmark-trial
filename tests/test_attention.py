"""One list for everything that falls due, soonest first."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from fieldmark.domain.attention import Attention
from fieldmark.domain.workorders import WorkOrderRepository

UTC = timezone.utc
NOW = datetime(2026, 3, 2, 8, tzinfo=UTC)


def test_a_job_whose_promise_falls_due_is_listed(store, account, site, contract) -> None:
    order = WorkOrderRepository(store).create(
        code="WO-1",
        customer_id=account.id,
        site_id=site.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=NOW,
    )
    items = Attention(store).list(within_days=7)
    kinds = [item.kind for item in items]
    assert "promise at risk" in kinds
    listed = next(item for item in items if item.reference == order.code)
    assert listed.days_left <= 7


def test_a_contract_ending_inside_the_window_is_listed(store, account, site, asset) -> None:
    from fieldmark.domain.contract_coverage import ContractCoverage
    from fieldmark.domain.contract_lifecycle import ContractLifecycle
    from fieldmark.domain.contracts import ContractRepository

    contracts = ContractRepository(store)
    drafted = contracts.create(
        customer_id=account.id,
        code="PM-SHORT",
        name="Short cover",
        coverage="parts_and_labour",
        billing_cadence="monthly",
        price_cents=10_000,
        labour_rate_cents=8_000,
        starts_on="2026-01-01",
        ends_on="2026-03-05",
        notice_days=30,
    )
    ContractCoverage(store).cover_asset(drafted.id, asset.id)
    ContractLifecycle(store).activate(drafted.id)
    items = Attention(store).contracts(within_days=7)
    assert [item.reference for item in items] == ["PM-SHORT"]
    assert "notice by 2026-02-03" in items[0].detail


def test_nothing_due_means_an_empty_list(store, account) -> None:
    assert Attention(store).list(within_days=1) == []


def test_the_list_is_ordered_by_how_soon_it_is_due(store, account, site, contract) -> None:
    orders = WorkOrderRepository(store)
    for code in ("WO-2", "WO-3"):
        orders.create(
            code=code,
            customer_id=account.id,
            site_id=site.id,
            contract_id=contract.id,
            kind="corrective",
            priority="high",
            summary="Chiller tripped",
            reported_at=NOW,
        )
    items = Attention(store).list(within_days=7)
    assert len(items) >= 2
    assert [item.days_left for item in items] == sorted(item.days_left for item in items)


@pytest.mark.parametrize(
    ("lead_days", "ordered_on", "sku", "number", "expected"),
    [
        (3, "2026-02-20", "FILT-9", "PO-9", True),
        (30, "2026-03-01", "FILT-8", "PO-8", False),
    ],
)
def test_an_order_is_listed_only_once_its_lead_time_has_run(
    store, lead_days: int, ordered_on: str, sku: str, number: str, expected: bool
) -> None:
    from fieldmark.domain.inventory import InventoryRepository
    from fieldmark.domain.purchasing import Purchasing

    part = InventoryRepository(store).add_part(
        sku=sku,
        name="Filter",
        category="consumable",
        unit_cost_cents=1_000,
        sell_price_cents=2_000,
    )
    buying = Purchasing(store)
    supplier = buying.add_supplier(code=f"SUP-{lead_days}", name="Parts Ltd", lead_days=lead_days)
    order = buying.raise_order(number=number, supplier_id=supplier.id, lines=[(part.id, 2, 1_000)])
    buying.mark_ordered(order.id, ordered_on=ordered_on)
    items = Attention(store).orders()
    if not expected:
        assert items == []
        return
    assert [item.reference for item in items] == [number]
    assert items[0].days_left < 0


def test_a_quote_about_to_lapse_is_listed(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes

    quote = Quotes(store).raise_quote(
        number="Q-ATT",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Strip down", 2, 8_500)],
        valid_until="2026-03-06",
    )
    items = Attention(store).quotes(within_days=7)
    assert [item.reference for item in items] == [quote.number]
    assert items[0].days_left == 4


def test_a_settled_quote_is_not_listed(store, account, site) -> None:
    from fieldmark.domain.quotes import Quotes

    quotes = Quotes(store)
    quote = quotes.raise_quote(
        number="Q-SET",
        customer_id=account.id,
        site_id=site.id,
        lines=[("labour", "Strip down", 2, 8_500)],
        valid_until="2026-03-06",
    )
    quotes.decline(quote.id, reason="went elsewhere")
    assert Attention(store).quotes(within_days=7) == []


def test_a_certificate_running_out_is_on_the_same_list(store) -> None:
    from fieldmark.domain.technicians import TechnicianRepository

    repository = TechnicianRepository(store)
    technician = repository.create(code="T-50", name="Sami Gaber")
    repository.add_certification(
        technician.id, name="F-gas", issued_on="2024-01-01", expires_on="2026-03-10"
    )
    items = Attention(store).certificates(within_days=30)
    assert [item.reference for item in items] == ["T-50"]
    assert items[0].kind == "certificate expiring"
    assert items[0].days_left == 8
    assert "F-gas" in items[0].detail
    listed = Attention(store).list(within_days=30)
    assert any(item.kind == "certificate expiring" for item in listed)


def test_equipment_coming_out_of_warranty_is_on_the_list(store, site) -> None:
    from fieldmark.domain.assets import AssetRepository

    AssetRepository(store).create(
        site_id=site.id,
        code="CH-40",
        name="Chiller",
        category="chiller",
        warranty_until="2026-03-20",
    )
    items = Attention(store).warranties(within_days=30)
    assert [item.reference for item in items] == ["CH-40"]
    assert items[0].kind == "warranty ending"
    assert items[0].days_left == 18
    assert any(item.kind == "warranty ending" for item in Attention(store).list(within_days=30))


def test_a_promise_due_after_midnight_in_cairo_is_the_next_day(
    store, account, site, contract
) -> None:
    """The list is read in the morning where the operator is, not in UTC."""
    from datetime import datetime, timezone

    from fieldmark.clock import format_instant
    from fieldmark.domain.attention import Attention
    from fieldmark.domain.workorders import WorkOrderRepository

    store.zone = "Africa/Cairo"
    order = WorkOrderRepository(store).create(
        code="WO-LATE",
        customer_id=account.id,
        site_id=site.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
        reported_at=datetime(2026, 3, 2, 8, tzinfo=timezone.utc),
    )
    store.execute(
        "UPDATE work_orders SET resolution_due_at = ? WHERE id = ?",
        (format_instant(datetime(2026, 3, 2, 22, 30, tzinfo=timezone.utc)), order.id),
    )
    today = Attention(store).promises(within_days=0)
    assert today == []
    tomorrow = Attention(store).promises(within_days=1)
    assert [(item.reference, item.due_on, item.days_left) for item in tomorrow] == [
        ("WO-LATE", "2026-03-03", 1)
    ]
