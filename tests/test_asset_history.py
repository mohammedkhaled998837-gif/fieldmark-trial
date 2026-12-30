"""One machine's story, in the order it happened."""

from __future__ import annotations

import pytest


def test_the_history_reads_jobs_and_the_plan(store, account, site, asset, contract) -> None:
    from fieldmark.domain.asset_history import asset_history
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    first = orders.create(
        code="WO-600",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Chiller tripped",
    )
    orders.create(
        code="WO-600-2",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        contract_id=contract.id,
        kind="corrective",
        priority="high",
        summary="Return visit",
        follows_up_id=first.id,
    )
    history = asset_history(store, asset.id)
    assert history.code == asset.code
    codes = [entry.reference for entry in history.entries]
    assert "WO-600" in codes
    assert "WO-600-2" in codes
    return_visit = next(entry for entry in history.entries if entry.reference == "WO-600-2")
    assert "return visit after WO-600" in return_visit.detail
    assert history.open_jobs == 2


def test_an_asset_with_no_work_has_an_empty_history(store, asset) -> None:
    from fieldmark.domain.asset_history import asset_history

    history = asset_history(store, asset.id)
    assert history.entries == []
    assert history.open_jobs == 0


def test_a_history_for_an_unknown_asset_is_refused(store) -> None:
    from fieldmark.domain.asset_history import asset_history
    from fieldmark.errors import NotFoundError

    with pytest.raises(NotFoundError):
        asset_history(store, "ast_missing")


def test_a_cancelled_job_is_not_open_work_on_the_machine(store, account, site, asset) -> None:
    """The page and the job book agree: work nobody did is not work waiting."""
    from fieldmark.domain.asset_history import asset_history
    from fieldmark.domain.workorder_lifecycle import WorkOrderLifecycle
    from fieldmark.domain.workorders import WorkOrderRepository

    orders = WorkOrderRepository(store)
    job = orders.create(
        code="WO-610",
        customer_id=account.id,
        site_id=site.id,
        asset_id=asset.id,
        kind="corrective",
        priority="normal",
        summary="Reported in error",
    )
    WorkOrderLifecycle(store).cancel(job.id, "the customer called it off")

    history = asset_history(store, asset.id)
    entry = next(entry for entry in history.entries if entry.reference == "WO-610")
    assert entry.detail == "normal job, cancelled"
    assert entry.open is False
    assert history.open_jobs == 0
    assert all(open_job.id != job.id for open_job in orders.list_open())
