"""Exact money arithmetic.

Amounts are integer minor units (cents) below the CLI. Anything arriving as
text is parsed with :class:`decimal.Decimal` and refused when it carries a
fraction of a cent, so a rounded figure is never presented as the real one.
Percentages are basis points (1% is 100) for the same reason: a rate that
cannot be represented exactly is a rate that silently loses money.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from fieldmark.errors import ValidationError

BASIS_POINTS_PER_UNIT = 10_000
CENTS_PER_UNIT = 100


class MoneyFormatError(ValidationError):
    """A money or rate value cannot be read exactly."""

    code = "FM-1110"


def parse_cents(text: str, *, field: str = "amount", allow_negative: bool = False) -> int:
    """Read a decimal amount of currency into integer cents.

    ``"12.30"`` becomes ``1230``. ``"12.305"`` is refused rather than rounded,
    and a negative value is refused unless the caller explicitly allows it.
    """
    raw = text.strip()
    if not raw:
        raise MoneyFormatError(f"{field} is required", field=field)
    try:
        amount = Decimal(raw)
    except InvalidOperation as error:
        raise MoneyFormatError(f"{field} is not a decimal number: {raw!r}", field=field) from error
    if not amount.is_finite():
        raise MoneyFormatError(f"{field} must be a finite number: {raw!r}", field=field)
    scaled = amount * CENTS_PER_UNIT
    if scaled != scaled.to_integral_value():
        raise MoneyFormatError(
            f"{field} carries a fraction of a cent: {raw!r}", field=field, value=raw
        )
    cents = int(scaled)
    if cents < 0 and not allow_negative:
        raise MoneyFormatError(f"{field} cannot be negative: {raw!r}", field=field)
    return cents


def parse_basis_points(text: str, *, field: str = "rate", maximum: int = 10_000) -> int:
    """Read a percentage such as ``"7.25"`` into basis points (``725``)."""
    raw = text.strip().rstrip("%").strip()
    if not raw:
        raise MoneyFormatError(f"{field} is required", field=field)
    try:
        percent = Decimal(raw)
    except InvalidOperation as error:
        raise MoneyFormatError(f"{field} is not a percentage: {raw!r}", field=field) from error
    scaled = percent * 100
    if scaled != scaled.to_integral_value():
        raise MoneyFormatError(
            f"{field} needs at most two decimal places: {raw!r}", field=field, value=raw
        )
    basis_points = int(scaled)
    if basis_points < 0:
        raise MoneyFormatError(f"{field} cannot be negative: {raw!r}", field=field)
    if basis_points > maximum:
        raise MoneyFormatError(
            f"{field} cannot exceed {maximum / 100:.2f}%: {raw!r}", field=field, value=raw
        )
    return basis_points


def format_cents(cents: int) -> str:
    """Render integer cents as a plain grouped decimal string."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), CENTS_PER_UNIT)
    return f"{sign}{whole:,}.{part:02d}"


def format_money(cents: int, currency: str = "USD") -> str:
    """Render integer cents with their currency, for human-facing output."""
    return f"{currency} {format_cents(cents)}"


def apply_basis_points(cents: int, basis_points: int) -> int:
    """Apply a rate to an amount, rounding half away from zero exactly once."""
    if basis_points < 0:
        raise MoneyFormatError("a rate cannot be negative", field="rate")
    exact = Decimal(cents) * Decimal(basis_points) / Decimal(BASIS_POINTS_PER_UNIT)
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def divide_rounded(total: int, by: int) -> int:
    """Divide and round half away from zero, the way SQLite's round does.

    Reports used to divide inside SQL, where ``round`` rounds a half away from
    zero. Dividing in Python with ``round`` rounds a half to the even number, so
    an average that lands exactly on a half came out one lower than the same
    figure read from SQL.
    """
    if by == 0:
        raise MoneyFormatError("cannot divide by nothing", field="by")
    exact = Decimal(total) / Decimal(by)
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def share_bp(part: int, whole: int) -> int:
    """``part`` as a share of ``whole`` in basis points, nothing when there is no whole.

    A half rounds to the even number here, where :func:`divide_rounded` rounds it
    away from zero. Reports print figures from both, so the two are not
    interchangeable.
    """
    return 0 if whole == 0 else round(BASIS_POINTS_PER_UNIT * part / whole)


def allocate(total: int, weights: list[int]) -> list[int]:
    """Split ``total`` across ``weights`` so the parts add up exactly.

    Used wherever a period or a bundle has to be divided: the remainder cents go
    to the largest fractional shares first, which keeps the split stable and
    means the caller never has to paper over a one-cent gap.
    """
    if total < 0:
        raise MoneyFormatError("only non-negative totals can be allocated")
    if not weights:
        raise MoneyFormatError("allocation needs at least one weight")
    if any(weight < 0 for weight in weights):
        raise MoneyFormatError("allocation weights cannot be negative")
    weight_total = sum(weights)
    if weight_total == 0:
        raise MoneyFormatError("allocation weights cannot all be zero")
    shares = []
    remainders = []
    for index, weight in enumerate(weights):
        share, remainder = divmod(total * weight, weight_total)
        shares.append(share)
        remainders.append((remainder, index))
    leftover = total - sum(shares)
    remainders.sort(key=lambda pair: (-pair[0], pair[1]))
    for _, index in remainders[:leftover]:
        shares[index] += 1
    return shares
