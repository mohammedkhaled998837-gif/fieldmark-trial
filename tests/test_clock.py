"""Instants are always aware, always UTC, and always written the same way."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fieldmark.clock import FrozenClock, SystemClock, format_instant, parse_instant, to_utc
from tests.conftest import START


def test_the_system_clock_is_aware() -> None:
    assert SystemClock().now().tzinfo is not None


def test_instants_are_stored_in_utc() -> None:
    cairo = timezone(timedelta(hours=2))
    moment = datetime(2026, 3, 2, 10, 30, tzinfo=cairo)
    assert format_instant(moment) == "2026-03-02T08:30:00Z"
    assert to_utc(moment).hour == 8


def test_a_stored_instant_reads_back_to_the_same_moment() -> None:
    moment = parse_instant("2026-03-02T08:30:00Z")
    assert moment == datetime(2026, 3, 2, 8, 30, tzinfo=timezone.utc)
    assert format_instant(moment) == "2026-03-02T08:30:00Z"


def test_naive_times_are_refused() -> None:
    with pytest.raises(ValueError, match="naive"):
        to_utc(datetime(2026, 3, 2, 8, 0))  # noqa: DTZ001
    with pytest.raises(ValueError, match="timezone-aware"):
        FrozenClock(datetime(2026, 3, 2, 8, 0)).now()  # noqa: DTZ001


def test_the_frozen_clock_only_moves_forward() -> None:
    clock = FrozenClock(START)
    assert clock.now() == START
    clock.advance(timedelta(hours=3))
    assert clock.now() == START + timedelta(hours=3)
    assert clock.moves == [timedelta(hours=3)]
    with pytest.raises(ValueError, match="backwards"):
        clock.advance(timedelta(minutes=-1))
