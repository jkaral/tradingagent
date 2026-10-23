"""Decimal arithmetic helpers for money, prices and quantities.

Rules enforced here:
* Floats never enter financial values. ``to_decimal`` rejects them.
* Rounding is always explicit: quantities round *down* to the supported
  increment (we never buy or sell more than planned), reported money rounds
  half-even to the currency's minor unit.
* Statistical code (backtest metrics) may use floats, but must convert back
  through ``to_decimal(str(x))`` before touching a ledger.
"""

from __future__ import annotations

from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_UP, Decimal, InvalidOperation, localcontext

ZERO = Decimal("0")
ONE = Decimal("1")
CENT = Decimal("0.01")

# Minor units by ISO currency; extend deliberately, never guess.
MINOR_UNITS: dict[str, Decimal] = {"CAD": CENT, "USD": CENT}


class MoneyError(ValueError):
    """Raised for invalid financial inputs (floats, NaN, wrong increments)."""


def to_decimal(value: object) -> Decimal:
    """Convert str/int/Decimal to a finite Decimal. Floats are rejected."""
    if isinstance(value, bool):
        raise MoneyError("booleans are not numeric amounts")
    if isinstance(value, float):
        raise MoneyError(f"float {value!r} rejected: pass a string or Decimal")
    if isinstance(value, Decimal):
        d = value
    elif isinstance(value, int):
        d = Decimal(value)
    elif isinstance(value, str):
        try:
            d = Decimal(value.strip().replace(",", ""))
        except InvalidOperation as exc:
            raise MoneyError(f"not a decimal: {value!r}") from exc
    else:
        raise MoneyError(f"unsupported numeric type {type(value).__name__}")
    if not d.is_finite():
        raise MoneyError(f"non-finite amount: {value!r}")
    return d


def minor_unit(currency: str) -> Decimal:
    try:
        return MINOR_UNITS[currency]
    except KeyError as exc:
        raise MoneyError(f"unsupported currency {currency!r}") from exc


def round_money(amount: Decimal, currency: str) -> Decimal:
    """Round to the currency minor unit, half-even (for reporting/ledger)."""
    return amount.quantize(minor_unit(currency), rounding=ROUND_HALF_EVEN)


def round_down_to_increment(value: Decimal, increment: Decimal) -> Decimal:
    """Largest multiple of ``increment`` that is <= ``value`` (value >= 0)."""
    if increment <= ZERO:
        raise MoneyError("increment must be positive")
    if value < ZERO:
        raise MoneyError("cannot round a negative quantity down to an increment")
    with localcontext() as ctx:
        ctx.prec = 50
        steps = (value / increment).to_integral_value(rounding=ROUND_DOWN)
        return steps * increment if steps else ZERO


def round_up_to_increment(value: Decimal, increment: Decimal) -> Decimal:
    if increment <= ZERO:
        raise MoneyError("increment must be positive")
    with localcontext() as ctx:
        ctx.prec = 50
        steps = (value / increment).to_integral_value(rounding=ROUND_UP)
        return steps * increment


def is_multiple_of(value: Decimal, increment: Decimal) -> bool:
    if increment <= ZERO:
        raise MoneyError("increment must be positive")
    with localcontext() as ctx:
        ctx.prec = 50
        return (value % increment) == ZERO


def safe_div(numerator: Decimal, denominator: Decimal) -> Decimal | None:
    """Division that returns None instead of raising when denominator is 0."""
    if denominator == ZERO:
        return None
    with localcontext() as ctx:
        ctx.prec = 34
        return numerator / denominator
