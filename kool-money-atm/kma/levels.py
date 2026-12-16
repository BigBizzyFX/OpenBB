"""Whole-number (round number) grid and the experimental prime-number grid.

Round numbers are where orders cluster: stops sit just beyond them, limit
orders sit on them, options strikes and barrier levels pin to them. The grid
has four tiers derived from the instrument's "big figure" (see
Instrument.big_step):

    tier 3  big            e.g. EURUSD 1.0800, XAUUSD 2600, BTC 100000
    tier 2  big / 2        1.0850, 2650, 95000
    tier 1  big / 5        the 20 / 40 / 60 / 80 levels
    tier 0  big / 10       the 10s

A tier is only used when its spacing is at least `min_step_atr` x ATR of the
timeframe being traded, so a scalper sees fine levels and a position trader
only sees the big ones.

The prime grid is an experiment: tier-0 grid points whose integer index is
prime. They are sparse (roughly one in seven) and carry a tiny score weight,
so the backtester can show whether they add anything. See docs/SYSTEM.md.
"""

from __future__ import annotations

import math

TIER_WEIGHT = {3: 1.0, 2: 0.75, 1: 0.45, 0: 0.25}
TIER_NAME = {3: "round3", 2: "round2", 1: "round1", 0: "round1"}


def _is_prime(n: int) -> bool:
    if n < 2:
        return False
    if n < 4:
        return True
    if n % 2 == 0 or n % 3 == 0:
        return False
    r = int(math.isqrt(n))
    f = 5
    while f <= r:
        if n % f == 0 or n % (f + 2) == 0:
            return False
        f += 6
    return True


def _aligned(x: float, step: float) -> bool:
    q = x / step
    return abs(q - round(q)) < 1e-6 * max(1.0, abs(q)) + 1e-9


def tier_of(level: float, big: float) -> int | None:
    for tier, div in ((3, 1), (2, 2), (1, 5), (0, 10)):
        if _aligned(level, big / div):
            return tier
    return None


def is_prime_level(level: float, big: float) -> bool:
    step = big / 10.0
    if not _aligned(level, step):
        return False
    return _is_prime(int(round(level / step)))


def levels_between(lo: float, hi: float, big: float, min_step: float, max_levels: int = 120):
    """Round-number levels in [lo, hi] as (price, tier), using each point's highest tier.

    Only tiers whose spacing is >= min_step are returned, and only the coarsest grid
    that can contain them is walked, so the cost is bounded by (hi - lo) / min_step.
    """
    out = []
    if big <= 0 or hi <= lo:
        return out
    for div in (10, 5, 2, 1):  # finest eligible grid first
        if big / div >= min_step:
            break
    else:
        return out
    g = big / div
    mult = 10 // div  # grid index -> index on the tier-0 (big/10) grid
    k0, k1 = math.ceil(lo / g - 1e-9), math.floor(hi / g + 1e-9)
    if k1 - k0 > max_levels * 4:
        return out
    for k in range(k0, k1 + 1):
        m = k * mult
        tier = 3 if m % 10 == 0 else (2 if m % 5 == 0 else (1 if m % 2 == 0 else 0))
        out.append((round(k * g, 10), tier))
        if len(out) >= max_levels:
            break
    return out


def format_level(price: float, digits: int) -> str:
    return f"{price:,.{digits}f}" if price >= 10000 else f"{price:.{digits}f}"


def nearest_round(price: float, big: float, min_step: float, max_dist: float, min_tier: int = 0):
    """Closest eligible round level within max_dist of price -> (level, tier, signed_dist) or None."""
    best = None
    for lvl, tier in levels_between(price - max_dist, price + max_dist, big, min_step):
        if tier < min_tier:
            continue
        d = lvl - price
        # prefer higher tiers when the distance is similar
        score = abs(d) - 0.15 * max_dist * TIER_WEIGHT[tier]
        if best is None or score < best[0]:
            best = (score, lvl, tier, d)
    if best is None:
        return None
    return best[1], best[2], best[3]


def nearest_prime_level(price: float, big: float, max_dist: float):
    fine = big / 10.0
    k0 = math.floor((price - max_dist) / fine)
    k1 = math.ceil((price + max_dist) / fine)
    best = None
    for k in range(k0, k1 + 1):
        if _is_prime(k):
            lvl = k * fine
            d = lvl - price
            if abs(d) <= max_dist and (best is None or abs(d) < abs(best[1])):
                best = (lvl, d)
    return best
