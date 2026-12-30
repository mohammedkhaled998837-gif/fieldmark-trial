"""Money and rate arithmetic, including the cases that must be refused."""

from __future__ import annotations

import itertools

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fieldmark.money import (
    MoneyFormatError,
    allocate,
    apply_basis_points,
    format_cents,
    format_money,
    parse_basis_points,
    parse_cents,
    sum_cents,
)


def test_parse_reads_two_decimals_into_cents() -> None:
    assert parse_cents("12.30") == 1230
    assert parse_cents(" 7 ") == 700
    assert parse_cents("0.01") == 1


def test_parse_refuses_a_fraction_of_a_cent() -> None:
    with pytest.raises(MoneyFormatError) as raised:
        parse_cents("12.305")
    assert raised.value.code == "FM-1110"
    assert raised.value.context["field"] == "amount"


def test_parse_refuses_negative_unless_asked() -> None:
    with pytest.raises(MoneyFormatError):
        parse_cents("-2.00")
    assert parse_cents("-2.00", allow_negative=True) == -200


def test_parse_refuses_text_that_is_not_a_number() -> None:
    for value in ("", "  ", "twelve", "1,20", "nan", "inf"):
        with pytest.raises(MoneyFormatError):
            parse_cents(value)


def test_parse_accepts_exact_exponent_notation() -> None:
    assert parse_cents("1e2") == 10_000


def test_basis_points_need_at_most_two_decimals() -> None:
    assert parse_basis_points("7.25") == 725
    assert parse_basis_points("7.25%") == 725
    with pytest.raises(MoneyFormatError):
        parse_basis_points("7.255")
    with pytest.raises(MoneyFormatError):
        parse_basis_points("100.01")
    with pytest.raises(MoneyFormatError):
        parse_basis_points("-1")


def test_format_groups_and_keeps_the_sign() -> None:
    assert format_cents(123_456) == "1,234.56"
    assert format_cents(-5) == "-0.05"
    assert format_money(1_000_000, "EUR") == "EUR 10,000.00"


def test_apply_basis_points_rounds_half_away_from_zero() -> None:
    assert apply_basis_points(1000, 725) == 73
    assert apply_basis_points(100, 1250) == 13
    assert apply_basis_points(0, 5000) == 0


def test_sum_refuses_values_that_are_not_cents() -> None:
    assert sum_cents([100, 250, 5]) == 355
    with pytest.raises(MoneyFormatError):
        sum_cents([100, 2.5])  # type: ignore[list-item]
    with pytest.raises(MoneyFormatError):
        sum_cents([True])  # type: ignore[list-item]


def test_allocate_gives_the_remainder_to_the_largest_shares() -> None:
    assert allocate(100, [1, 1, 1]) == [34, 33, 33]
    assert allocate(10, [1, 1, 1, 1]) == [3, 3, 2, 2]
    assert allocate(0, [1, 2]) == [0, 0]


def test_allocate_refuses_impossible_inputs() -> None:
    with pytest.raises(MoneyFormatError):
        allocate(10, [])
    with pytest.raises(MoneyFormatError):
        allocate(10, [0, 0])
    with pytest.raises(MoneyFormatError):
        allocate(10, [-1, 2])
    with pytest.raises(MoneyFormatError):
        allocate(-10, [1])


@given(
    total=st.integers(min_value=0, max_value=10_000_000),
    weights=st.lists(st.integers(min_value=0, max_value=10_000), min_size=1, max_size=12),
)
def test_allocate_never_loses_or_invents_a_cent(total: int, weights: list[int]) -> None:
    if sum(weights) == 0:
        return
    shares = allocate(total, weights)
    assert sum(shares) == total
    assert all(share >= 0 for share in shares)
    assert len(shares) == len(weights)


@given(
    total=st.integers(min_value=1, max_value=10_000_000),
    tax=st.integers(min_value=0, max_value=1_000_000),
    first=st.integers(min_value=0, max_value=10_000_000),
)
def test_a_credit_never_hands_back_more_tax_than_the_invoice_charged(
    total: int, tax: int, first: int
) -> None:
    """However an invoice is split, the tax that comes back is the tax charged."""
    from fieldmark.domain.billing_reads import credit_tax

    opening = min(first, total)
    taken = credit_tax(total, tax, amount_cents=opening, credited_before_cents=0)
    assert 0 <= taken <= tax
    rest = credit_tax(total, tax, amount_cents=total - opening, credited_before_cents=opening)
    assert 0 <= rest <= tax - taken
    assert taken + rest == tax


@given(
    total=st.integers(min_value=1, max_value=1_000_000),
    tax=st.integers(min_value=0, max_value=100_000),
    amounts=st.lists(st.integers(min_value=1, max_value=100_000), min_size=1, max_size=5),
)
def test_a_run_of_credits_stops_at_the_tax_it_charged(
    total: int, tax: int, amounts: list[int]
) -> None:
    """A run of notes can never hand back more than the invoice charged."""
    from fieldmark.domain.billing_reads import credit_tax

    credited = 0
    handed_back = 0
    for amount in amounts:
        if credited >= total:
            break
        share = credit_tax(total, tax, amount_cents=amount, credited_before_cents=credited)
        assert share >= 0
        credited = min(credited + amount, total)
        handed_back += share
        assert handed_back <= tax


@given(
    amount=st.integers(min_value=0, max_value=1_000_000),
    total=st.integers(min_value=1, max_value=400),
    cuts=st.lists(st.integers(min_value=1, max_value=399), min_size=1, max_size=6),
)
def test_a_whole_cut_into_slices_adds_back_up_to_it(
    amount: int, total: int, cuts: list[int]
) -> None:
    """However a whole is cut, the slices together come to the whole.

    Rounding each slice on its own loses or invents a cent; measuring each slice
    as the difference of two cumulative figures cannot.
    """
    from fieldmark.domain.contract_terms import prorate_slice

    edges = sorted({0, total, *(cut % (total + 1) for cut in cuts)})
    pieces = 0
    for start, end in itertools.pairwise(edges):
        piece = prorate_slice(amount, before=start, taken=end - start, total=total)
        assert piece >= 0
        pieces += piece
    assert pieces == amount


def test_a_half_rounds_away_from_zero_the_way_sql_does() -> None:
    """A report that divides in Python rounds like the SQL it replaced."""
    from fieldmark.money import divide_rounded

    assert divide_rounded(5, 2) == 3
    assert divide_rounded(7, 2) == 4
    assert divide_rounded(-5, 2) == -3
    assert divide_rounded(10, 4) == 3
