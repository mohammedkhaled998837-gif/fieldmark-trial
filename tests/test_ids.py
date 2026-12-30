"""Identifiers sort by creation time and say what they point at."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fieldmark.clock import FrozenClock
from fieldmark.errors import ValidationError
from fieldmark.ids import ASSET, CUSTOMER, IdGenerator, check_id, decode_base32, encode_base32
from tests.conftest import START


def test_base32_round_trip() -> None:
    assert decode_base32(encode_base32(1_234_567_890, 10)) == 1_234_567_890
    with pytest.raises(ValueError, match="does not fit"):
        encode_base32(32**10, 10)
    with pytest.raises(ValueError, match="not a base32 digit"):
        decode_base32("U")


def test_identifiers_sort_in_creation_order() -> None:
    clock = FrozenClock(START)
    generator = IdGenerator(clock)
    first = generator.new(CUSTOMER)
    clock.advance(timedelta(seconds=1))
    second = generator.new(CUSTOMER)
    assert first < second
    assert first.startswith("cus_")
    assert len(first) == len("cus_") + 26


def test_identifiers_inside_one_millisecond_stay_unique() -> None:
    generator = IdGenerator(FrozenClock(START))
    issued = [generator.new(ASSET) for _ in range(500)]
    assert len(set(issued)) == 500
    assert sorted(issued) == issued


def test_check_id_accepts_only_the_expected_kind() -> None:
    generator = IdGenerator(FrozenClock(START))
    identifier = generator.new(ASSET)
    assert check_id(identifier, ASSET) == identifier
    with pytest.raises(ValidationError):
        check_id(identifier, CUSTOMER)
    with pytest.raises(ValidationError):
        check_id("ast_short", ASSET)
    with pytest.raises(ValidationError):
        check_id("ast_" + "U" * 26, ASSET)
