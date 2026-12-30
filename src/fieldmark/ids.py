"""Sortable public identifiers.

Records are addressed by an identifier that sorts by creation time and carries
a type prefix, so a stray identifier in a log line or an error message says
what kind of record it points at.
"""

from __future__ import annotations

import secrets
from typing import Final

from fieldmark.clock import Clock
from fieldmark.errors import ValidationError

_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_TIME_LENGTH: Final = 10
_ENTROPY_LENGTH: Final = 16
_ENTROPY_BITS: Final = 80

CUSTOMER: Final = "cus"
SITE: Final = "ste"
ASSET: Final = "ast"
CONTRACT: Final = "con"
TECHNICIAN: Final = "tec"
WORK_ORDER: Final = "wor"
PART: Final = "prt"
INVOICE: Final = "inv"
INVOICE_PERIOD: Final = "inp"


def encode_base32(value: int, length: int) -> str:
    """Render ``value`` as fixed-width Crockford base32, most significant first."""
    if value < 0:
        raise ValueError("only non-negative integers can be encoded")
    digits = []
    remaining = value
    for _ in range(length):
        digits.append(_ALPHABET[remaining % 32])
        remaining //= 32
    if remaining:
        raise ValueError(f"{value} does not fit in {length} base32 digits")
    return "".join(reversed(digits))


def decode_base32(text: str) -> int:
    """Inverse of :func:`encode_base32`."""
    total = 0
    for character in text:
        position = _ALPHABET.find(character)
        if position < 0:
            raise ValueError(f"{character!r} is not a base32 digit")
        total = total * 32 + position
    return total


class IdGenerator:
    """Issues identifiers that sort by creation time within one process."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._last_millisecond = -1
        self._entropy = 0

    def new(self, prefix: str) -> str:
        moment = self._clock.now()
        millisecond = int(moment.timestamp() * 1000)
        if millisecond > self._last_millisecond:
            self._last_millisecond = millisecond
            self._entropy = secrets.randbits(_ENTROPY_BITS)
        else:
            millisecond = self._last_millisecond
            self._entropy += 1
            if self._entropy >> _ENTROPY_BITS:
                raise RuntimeError("identifier entropy exhausted within one millisecond")
        stamp = encode_base32(millisecond, _TIME_LENGTH)
        tail = encode_base32(self._entropy, _ENTROPY_LENGTH)
        return f"{prefix}_{stamp}{tail}"


def check_id(value: str, prefix: str) -> str:
    """Accept only a well-formed identifier of the expected kind."""
    head, separator, body = value.partition("_")
    if not separator or head != prefix or len(body) != _TIME_LENGTH + _ENTROPY_LENGTH:
        raise ValidationError(f"{value!r} is not a {prefix} identifier", field="id", value=value)
    try:
        decode_base32(body)
    except ValueError as error:
        raise ValidationError(f"{value!r} is not a {prefix} identifier", field="id") from error
    return value
