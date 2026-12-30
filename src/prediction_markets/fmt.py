"""How the write-up prints a figure: rounded against the claim it supports.

The rule (README, "How figures are rounded"): a claimed effect rounds toward the weaker claim,
an interval's ends round outward, and p-values, standard errors, shares of misses and costs
round up. Rounding is exact in decimal after snapping away binary noise (0.0050000000000000044
is 0.005, not a hair above it), so a figure that is exact at the printed precision is printed
as it is.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_UP, Decimal

_SNAP = 9  # decimal places kept before rounding, far below any printed precision


def _q(x: float, places: int, mode: str) -> Decimal:
    v = Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-(places + _SNAP)), rounding="ROUND_HALF_EVEN")
    return v.quantize(Decimal(1).scaleb(-places), rounding=mode)


def _s(d: Decimal, places: int) -> str:
    s = f"{d:.{places}f}"
    if s.startswith("-") and set(s[1:]) <= set("0."):
        s = s[1:]  # never print a negative zero
    return s.replace("-", "−")


def up(x: float, places: int) -> str:
    """Toward +infinity: p-values, standard errors, shares of misses, costs."""
    return _s(_q(x, places, ROUND_CEILING), places)


def down(x: float, places: int) -> str:
    """Toward -infinity."""
    return _s(_q(x, places, ROUND_FLOOR), places)


def weaker(x: float, places: int) -> str:
    """A claimed effect, toward zero: a loss prints smaller, a gap narrower, a slope flatter."""
    return _s(_q(x, places, ROUND_DOWN), places)


def stronger(x: float, places: int) -> str:
    """Away from zero: a baseline the claimed effect is compared against."""
    return _s(_q(x, places, ROUND_UP), places)


def interval(lo: float, hi: float, places: int, sep: str = " to ") -> str:
    """An interval rounded outward, so it never prints narrower than it is."""
    return f"{down(lo, places)}{sep}{up(hi, places)}"
