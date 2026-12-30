"""How long a contract went between visits."""

from __future__ import annotations

from datetime import date

from tests.support import _issued


def test_a_contract_is_read_by_the_gaps_between_its_visits(store, account, site, contract) -> None:
    from fieldmark.domain.reporting.visit_gap import visit_gaps
    from fieldmark.domain.reporting.window import Window

    for code in ("WO-101", "WO-102"):
        _issued(store, account, site, contract, code=code, technician_code=f"T-{code[-3:]}")
    report = visit_gaps(store)
    assert len(report.rows) == 1
    only = report.rows[0]
    assert only.code == contract.code
    assert only.visits == 2
    assert only.last_visit == "2026-03-02"
    assert only.average_gap_days == 0
    empty = visit_gaps(store, window=Window(start=date(2026, 6, 1), end=date(2026, 6, 30)))
    assert empty.rows == []
