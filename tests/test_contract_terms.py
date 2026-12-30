"""Calendar and proration arithmetic a contract depends on."""

from __future__ import annotations

from datetime import date

import pytest

from fieldmark.domain.contract_terms import (
    add_months,
    annualised,
    days_between,
    days_inclusive,
    monthly_equivalent,
    next_period_end,
    notice_deadline,
    overlap_days,
    period_bounds,
    periods_between,
    price_per_day,
    prorate,
)
from fieldmark.errors import ValidationError


def test_months_clamp_to_the_end_of_a_shorter_month() -> None:
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months(date(2026, 1, 15), 12) == date(2027, 1, 15)
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)


def test_a_period_is_anchored_on_the_contract_start() -> None:
    assert period_bounds(date(2026, 3, 15), "monthly", date(2026, 4, 2)) == (
        date(2026, 3, 15),
        date(2026, 4, 15),
    )
    assert period_bounds(date(2026, 3, 15), "monthly", date(2026, 3, 15)) == (
        date(2026, 3, 15),
        date(2026, 4, 15),
    )
    assert period_bounds(date(2026, 3, 15), "quarterly", date(2026, 8, 1)) == (
        date(2026, 6, 15),
        date(2026, 9, 15),
    )


def test_a_date_before_the_contract_starts_is_refused() -> None:
    with pytest.raises(ValidationError) as raised:
        period_bounds(date(2026, 3, 15), "monthly", date(2026, 3, 1))
    assert raised.value.context["field"] == "on"


def test_periods_cover_a_range_end_to_end() -> None:
    periods = periods_between(date(2026, 1, 1), "quarterly", date(2026, 1, 1), date(2026, 12, 31))
    assert periods == [
        (date(2026, 1, 1), date(2026, 4, 1)),
        (date(2026, 4, 1), date(2026, 7, 1)),
        (date(2026, 7, 1), date(2026, 10, 1)),
        (date(2026, 10, 1), date(2027, 1, 1)),
    ]
    with pytest.raises(ValidationError):
        periods_between(date(2026, 1, 1), "quarterly", date(2026, 6, 1), date(2026, 5, 1))


def test_proration_rounds_once_and_adds_back_up() -> None:
    assert prorate(10_000, 1, 3) == 3333
    assert prorate(10_000, 2, 3) == 6667
    assert prorate(10_000, 3, 3) == 10_000
    assert prorate(0, 0, 30) == 0
    assert prorate(10_000, 15, 30) == 5000
    assert prorate(10_000, 1, 30) == 333
    assert prorate(10_000, 29, 30) == 9667


def test_proration_refuses_impossible_arithmetic() -> None:
    with pytest.raises(ValidationError):
        prorate(100, 4, 3)
    with pytest.raises(ValidationError):
        prorate(100, 1, 0)
    with pytest.raises(ValidationError):
        prorate(-1, 1, 3)


def test_day_counts_and_overlap() -> None:
    assert days_between(date(2026, 3, 1), date(2026, 3, 31)) == 30
    assert days_inclusive(date(2026, 3, 1), date(2026, 3, 31)) == 31
    march = (date(2026, 3, 1), date(2026, 4, 1))
    assert overlap_days(march, (date(2026, 3, 16), date(2026, 4, 16))) == 16
    assert overlap_days(march, (date(2026, 5, 1), date(2026, 6, 1))) == 0


def test_notice_and_renewal_dates() -> None:
    assert notice_deadline(date(2026, 9, 2), 30) == date(2026, 8, 3)
    assert notice_deadline(date(2026, 9, 2), 0) == date(2026, 9, 2)
    assert next_period_end("monthly", date(2026, 9, 2)) == date(2026, 10, 2)


def test_annualising_and_monthly_equivalents() -> None:
    assert annualised(1_000, "monthly") == 12_000
    assert annualised(3_000, "quarterly") == 12_000
    assert annualised(12_000, "annual") == 12_000
    assert monthly_equivalent(3_000, "quarterly") == 1_000
    assert monthly_equivalent(1_000, "annual") == 83
    assert price_per_day(3_000, 90) == 33
    with pytest.raises(ValidationError):
        annualised(100, "weekly")
