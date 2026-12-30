"""The shared value checks, including everything they must refuse."""

from __future__ import annotations

import pytest

from fieldmark.domain.validation import (
    check_choice,
    check_clock_time,
    check_email,
    check_integer,
    check_iso_date,
    check_timezone,
    normalise_code,
    optional_text,
    require_text,
)
from fieldmark.errors import ValidationError


def test_required_text_is_trimmed_and_measured() -> None:
    assert require_text("  Head office  ", field="name", maximum=120) == "Head office"
    with pytest.raises(ValidationError):
        require_text("   ", field="name", maximum=120)
    with pytest.raises(ValidationError) as raised:
        require_text("x" * 121, field="name", maximum=120)
    assert raised.value.context["length"] == 121


def test_optional_text_treats_blank_as_absent() -> None:
    assert optional_text(None, field="notes", maximum=10) is None
    assert optional_text("   ", field="notes", maximum=10) is None
    assert optional_text(" note ", field="notes", maximum=10) == "note"
    with pytest.raises(ValidationError):
        optional_text("x" * 11, field="notes", maximum=10)


def test_codes_are_upper_cased_and_limited() -> None:
    assert normalise_code("acme-1_a") == "ACME-1_A"
    for bad in ("", "  ", "-LEADING", "a b", "a/b"):
        with pytest.raises(ValidationError):
            normalise_code(bad)


def test_email_addresses_are_lowered_and_checked() -> None:
    assert check_email("AP@Acme.Example") == "ap@acme.example"
    assert check_email(None) is None
    for bad in ("nope", "a@b", "a b@c.example"):
        with pytest.raises(ValidationError):
            check_email(bad)


def test_only_real_zones_are_accepted() -> None:
    assert check_timezone("Africa/Cairo") == "Africa/Cairo"
    for bad in ("", "Mars/Olympus"):
        with pytest.raises(ValidationError):
            check_timezone(bad)


def test_clock_times_are_strict() -> None:
    assert check_clock_time("08:05", field="opens") == "08:05"
    for bad in ("8:05", "24:00", "08:60", "0805", ""):
        with pytest.raises(ValidationError):
            check_clock_time(bad, field="opens")


def test_dates_are_iso_and_checked() -> None:
    assert check_iso_date("2024-02-29", field="installed_on") == "2024-02-29"
    assert check_iso_date("  ", field="installed_on") is None
    with pytest.raises(ValidationError):
        check_iso_date("29/02/2024", field="installed_on")


def test_whole_numbers_have_bounds() -> None:
    assert check_integer(30, field="days", minimum=0, maximum=180) == 30
    with pytest.raises(ValidationError):
        check_integer(-1, field="days", minimum=0)
    with pytest.raises(ValidationError):
        check_integer(181, field="days", minimum=0, maximum=180)
    with pytest.raises(ValidationError):
        check_integer(True, field="days", minimum=0)


def test_choices_are_closed_sets() -> None:
    assert check_choice(" HIGH ", field="criticality", allowed=("low", "high")) == "high"
    with pytest.raises(ValidationError) as raised:
        check_choice("urgent", field="criticality", allowed=("low", "high"))
    assert raised.value.context["value"] == "urgent"
