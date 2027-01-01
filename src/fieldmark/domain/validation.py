"""Small, shared checks on the values a record is allowed to hold.

Each helper raises :class:`ValidationError` with the field name attached, so a
caller never has to guess which of several inputs was refused.
"""

from __future__ import annotations

import re
from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fieldmark.errors import ValidationError

_CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]*$")
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CLOCK_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def require_text(value: str, *, field: str, maximum: int, minimum: int = 1) -> str:
    """Trim a required piece of text and check its length."""
    cleaned = value.strip()
    if len(cleaned) < minimum:
        raise ValidationError(f"{field} is required", field=field)
    if len(cleaned) > maximum:
        raise ValidationError(
            f"{field} cannot be longer than {maximum} characters", field=field, length=len(cleaned)
        )
    return cleaned


def optional_text(value: str | None, *, field: str, maximum: int) -> str | None:
    """Trim optional text, treating an empty string as absent."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > maximum:
        raise ValidationError(
            f"{field} cannot be longer than {maximum} characters", field=field, length=len(cleaned)
        )
    return cleaned


def normalise_code(value: str, *, field: str = "code", minimum: int = 1) -> str:
    """Upper-case an account-style code and reject anything unreadable.

    ``minimum`` is the shortest code the table this code belongs to accepts, so
    a code the database would refuse is refused here, where the operator can
    read why.
    """
    cleaned = value.strip().upper()
    if not cleaned:
        raise ValidationError(f"{field} is required", field=field)
    if len(cleaned) < minimum:
        raise ValidationError(
            f"{field} has to be at least {minimum} characters", field=field, value=value
        )
    if len(cleaned) > 24:
        raise ValidationError(f"{field} cannot be longer than 24 characters", field=field)
    if not _CODE_PATTERN.match(cleaned):
        raise ValidationError(
            f"{field} may only contain letters, digits, dashes and underscores", field=field
        )
    return cleaned


def check_email(value: str | None, *, field: str = "billing_email") -> str | None:
    cleaned = optional_text(value, field=field, maximum=254)
    if cleaned is None:
        return None
    if not _EMAIL_PATTERN.match(cleaned):
        raise ValidationError(f"{field} is not an email address: {cleaned!r}", field=field)
    return cleaned.lower()


def check_timezone(value: str, *, field: str = "timezone") -> str:
    """Accept only an IANA zone name the system can resolve."""
    cleaned = value.strip()
    if not cleaned:
        raise ValidationError(f"{field} is required", field=field)
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValidationError(
            f"{field} is not a known IANA timezone: {cleaned!r}", field=field
        ) from error
    return cleaned


def check_clock_time(value: str, *, field: str) -> str:
    """Accept a wall-clock time written as HH:MM."""
    cleaned = value.strip()
    if not _CLOCK_PATTERN.match(cleaned):
        raise ValidationError(f"{field} must be a time written as HH:MM: {cleaned!r}", field=field)
    return cleaned


def check_iso_date(value: str | None, *, field: str) -> str | None:
    """Accept an ISO date (YYYY-MM-DD) or nothing at all."""
    if value is None or not value.strip():
        return None
    try:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError
        return value
    except ValueError as error:
        raise ValidationError(
            f"{field} must be a date written as YYYY-MM-DD", field=field
        ) from error


def check_integer(value: int, *, field: str, minimum: int, maximum: int | None = None) -> int:
    """Check a whole number against its allowed range."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{field} must be a whole number", field=field)
    if value < minimum:
        raise ValidationError(f"{field} cannot be less than {minimum}", field=field, value=value)
    if maximum is not None and value > maximum:
        raise ValidationError(f"{field} cannot be more than {maximum}", field=field, value=value)
    return value


def check_choice(value: str, *, field: str, allowed: tuple[str, ...]) -> str:
    """Accept one of a closed set of values."""
    cleaned = value.strip().lower()
    if cleaned not in allowed:
        raise ValidationError(
            f"{field} must be one of {', '.join(allowed)}", field=field, value=value
        )
    return cleaned


def event_day(value: str | None, *, field: str, today: date) -> str:
    if value is not None and not value.strip():
        raise ValidationError(f"Use YYYY-MM-DD for {field}", field=field)
    day = check_iso_date(value, field=field) or today.isoformat()
    if day > today.isoformat():
        raise ValidationError(
            f"{field} cannot be in the future. Use YYYY-MM-DD on or before {today}", field=field
        )
    return day
