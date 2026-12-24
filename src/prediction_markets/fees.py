"""Trading-fee models, as published by the venues.

Kalshi (fee schedule; Bürgi, Deng & Whelan 2026, section 2.2 and 3.3):
    taker fee on an order of C contracts at price P = ceil_to_cent(0.07 * C * P * (1 - P))
    maker fee (series with fee_type "quadratic_with_maker_fees", from mid-2025)
        = ceil_to_cent(0.0175 * C * P * (1 - P))
    Both scale with the series' fee_multiplier.
The paper imputes a per-contract taker fee from a 100-contract order rounded up to the
cent (fee at 50c = 1.77% of price instead of 1.75%). We use the same convention so our
numbers are comparable with theirs.

Polymarket (docs.polymarket.com/trading/fees): taker fee = C * feeRate * p * (1 - p);
makers pay nothing. feeRate depends on category and changed over time.
"""

from __future__ import annotations

import math

KALSHI_TAKER_COEF = 0.07
KALSHI_MAKER_COEF = 0.0175
PAPER_IMPUTED_CONTRACTS = 100


def ceil_to(x: float, step: float) -> float:
    # Small epsilon so that exact multiples (up to float error) do not round up a step.
    return math.ceil(x / step - 1e-9) * step


def kalshi_order_fee(price: float, contracts: float, coef: float, *, step: float = 0.01) -> float:
    """Total fee in dollars for one order of `contracts` at `price` (dollars)."""
    if not 0.0 < price < 1.0:
        raise ValueError(f"price must be in (0, 1), got {price}")
    return ceil_to(coef * contracts * price * (1.0 - price), step)


def kalshi_fee_per_contract(
    price: float,
    *,
    coef: float = KALSHI_TAKER_COEF,
    multiplier: float = 1.0,
    contracts: int = PAPER_IMPUTED_CONTRACTS,
) -> float:
    """The paper's imputed per-contract fee: fee on a 100-contract order, divided by 100."""
    if coef == 0.0 or multiplier == 0.0:
        return 0.0
    return kalshi_order_fee(price, contracts, coef * multiplier) / contracts


def kalshi_fees(fee_type: str, multiplier: float, price: float) -> tuple[float, float]:
    """(taker, maker) per-contract fee for a series fee regime at `price`."""
    if fee_type == "quadratic":
        return kalshi_fee_per_contract(price, multiplier=multiplier), 0.0
    if fee_type == "quadratic_with_maker_fees":
        return (
            kalshi_fee_per_contract(price, multiplier=multiplier),
            kalshi_fee_per_contract(price, coef=KALSHI_MAKER_COEF, multiplier=multiplier),
        )
    if fee_type in ("flat", "none", "free"):
        # Flat fees are not used by any series in our samples; treat as unknown.
        raise ValueError(f"fee_type {fee_type!r} has no per-contract model here")
    raise ValueError(f"unknown fee_type {fee_type!r}")


def polymarket_taker_fee(price: float, fee_rate: float) -> float:
    """Per-share taker fee on Polymarket (no rounding stated in the docs)."""
    if not 0.0 < price < 1.0:
        raise ValueError(f"price must be in (0, 1), got {price}")
    return fee_rate * price * (1.0 - price)
