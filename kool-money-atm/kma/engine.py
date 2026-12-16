"""The signal engine.

Pipeline for one (instrument, mode) at one moment:

    HTF bias  ->  strategies propose candidates on the entry TF  ->
    stop / target construction  ->  confluence scoring  ->  best candidate

Six strategies share one scoring model (see docs/SYSTEM.md):

    pullback        trend pullback into value (EMA / order block / FVG / discount)
    bos_retest      break (or change) of structure, then a held retest
    sweep           liquidity sweep and reclaim (stop hunt reversal)
    round_number    rejection of, or retest after a break of, a whole number
    range_fade      mean reversion at range extremes when the HTF is not trending
    breakout        squeeze -> displacement -> Donchian break with the trend
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import levels as L
from .frame import Frame
from .instruments import Instrument
from .modes import Mode

STRATEGY_LABELS = {
    "pullback": "Trend pullback",
    "bos_retest": "Structure break retest",
    "sweep": "Liquidity sweep reversal",
    "round_number": "Whole-number reaction",
    "range_fade": "Range fade",
    "breakout": "Squeeze breakout",
}

# Grade cuts sit where the walk-forward test showed expectancy rising with score
# (see docs/SYSTEM.md): the top grades are rare on purpose.
TRAIL_K = 3.0
GRADE_CUTS = ((80, "A+"), (73, "A"), (67, "B"))

# Strategies shipped switched on. bos_retest and breakout stay in the codebase for research
# (python -m kma.backtest --strategies ...) but showed no out-of-sample edge on their own.
ENABLED_STRATEGIES = ("pullback", "round_number", "sweep", "range_fade")

# (category, mode) -> minimum score, or None to switch the combination off. Set from the
# walk-forward test: these combinations lost money consistently in both halves of the data.
EDGE_GATES: dict[tuple[str, str], int | None] = {
    ("forex", "scalp"): None,
    ("forex", "day"): None,
    ("forex", "swing"): None,
    ("forex", "leap"): None,
    ("forex", "intraday"): 72,
    ("metals", "scalp"): None,
}


def grade_for(score: float) -> str:
    for cut, g in GRADE_CUTS:
        if score >= cut:
            return g
    return "C"


@dataclass
class Cand:
    dir: int
    strategy: str
    status: str  # "now" | "setup"
    invalid: float  # price that proves the idea wrong (before buffers)
    trigger_pts: float
    reasons: list = field(default_factory=list)  # (tag, kind, weight)
    level: tuple | None = None  # (price, tier) of the round level at play
    pool: float | None = None  # swept liquidity price
    loc_pts: float = 0.0
    counter_trend: bool = False
    targets: tuple | None = None  # explicit (tp1, tp2, tp3) overriding R multiples
    reversal: bool = False
    trigger_age: int = 0
    entry_ref: float | None = None


@dataclass
class Ctx:
    inst: Instrument
    mode: Mode
    fl: Frame
    fh: Frame | None
    i: int
    j: int
    now_ts: int
    price: float = 0.0
    atr: float = 0.0
    big: float = 1.0
    min_step: float = 0.0
    bias: int = 0
    bias_strength: float = 0.0
    htf_trend: str = "range"
    cfg: dict = field(default_factory=dict)
    min_score: int = 0

    # ---- helpers
    def round_near(self, price: float, max_dist: float, min_tier: int = 0):
        return L.nearest_round(price, self.big, self.min_step, max_dist, min_tier)

    def blockers(self, d: int, entry: float, horizon: float):
        """Opposing liquidity/levels ahead of entry in direction d within `horizon` price distance."""
        fl, i = self.fl, self.i
        out = []
        lb = 200
        if d == 1:
            for p in fl.pivot_highs(i, lb, major=True):
                if fl.h[p] > entry + 0.2 * self.atr and fl.h[p] <= entry + horizon:
                    out.append((float(fl.h[p]), "swing"))
            pdh = fl.pd_hi[i]
            if not math.isnan(pdh) and entry + 0.2 * self.atr < pdh <= entry + horizon:
                out.append((float(pdh), "pdh"))
        else:
            for p in fl.pivot_lows(i, lb, major=True):
                if fl.l[p] < entry - 0.2 * self.atr and fl.l[p] >= entry - horizon:
                    out.append((float(fl.l[p]), "swing"))
            pdl = fl.pd_lo[i]
            if not math.isnan(pdl) and entry - horizon <= pdl < entry - 0.2 * self.atr:
                out.append((float(pdl), "pdl"))
        for lvl, tier in L.levels_between(
            min(entry, entry + d * horizon), max(entry, entry + d * horizon), self.big, self.min_step
        ):
            if tier >= max(2, self.mode.round_min_tier) and d * (lvl - entry) > 0.2 * self.atr:
                out.append((float(lvl), f"round{tier}"))
        out.sort(key=lambda x: d * (x[0] - entry))
        return out


# --------------------------------------------------------------------------------------
# bias
# --------------------------------------------------------------------------------------
def htf_bias(fh: Frame, j: int) -> tuple[int, float, str]:
    if j < 30:
        return 0, 0.0, "range"
    s = 0.0
    s += 2.0 * fh.trend[j]
    s += 1.0 if fh.c[j] > fh.ema50[j] else -1.0
    s += 1.0 if fh.ema21[j] > fh.ema50[j] else -1.0
    slope = fh.ema50[j] - fh.ema50[max(0, j - 5)]
    s += 0.5 if slope > 0 else (-0.5 if slope < 0 else 0)
    if j >= 200:
        s += 0.5 if fh.c[j] > fh.ema200[j] else -0.5
        norm = 5.0
    else:
        norm = 4.5
    score = s / norm
    strength = abs(score)
    d = 0 if strength < 0.45 else (1 if score > 0 else -1)
    if d == 0 or (fh.adx[j] < 16 and strength < 0.7):
        label = "range"
        if fh.adx[j] < 16:
            d = 0 if strength < 0.7 else d
    else:
        label = "up" if d > 0 else "down"
    if d == 0:
        label = "range"
    return d, float(min(1.0, strength)), label


# --------------------------------------------------------------------------------------
# strategies
# --------------------------------------------------------------------------------------
def _trigger_at(fl: Frame, k: int, d: int):
    """Quality (0-1), tags for a rejection/continuation candle at bar k in direction d."""
    if k < 1:
        return 0.0, []
    tags = []
    q = 0.0
    if d == 1:
        if fl.bull_engulf[k]:
            q, tags = max(q, 0.85), tags + ["Bullish engulfing"]
        if fl.bull_pin[k]:
            q, tags = max(q, 0.7), tags + ["Bullish pin bar"]
        if fl.disp_up[k]:
            q, tags = max(q, 1.0), tags + ["Bullish displacement"]
        if q == 0 and fl.c[k] > fl.h[k - 1] and fl.c[k - 1] < fl.o[k - 1] and fl.c[k] > fl.ema9[k]:
            q, tags = 0.55, ["Close above prior high"]
    else:
        if fl.bear_engulf[k]:
            q, tags = max(q, 0.85), tags + ["Bearish engulfing"]
        if fl.bear_pin[k]:
            q, tags = max(q, 0.7), tags + ["Bearish pin bar"]
        if fl.disp_dn[k]:
            q, tags = max(q, 1.0), tags + ["Bearish displacement"]
        if q == 0 and fl.c[k] < fl.l[k - 1] and fl.c[k - 1] > fl.o[k - 1] and fl.c[k] < fl.ema9[k]:
            q, tags = 0.55, ["Close below prior low"]
    return q, tags


def _recent_trigger(ctx: Ctx, d: int, max_age: int = 1):
    fl, i = ctx.fl, ctx.i
    for age in range(0, max_age + 1):
        q, tags = _trigger_at(fl, i - age, d)
        if q > 0:
            return q, tags, age
    return 0.0, [], 0


def strat_pullback(ctx: Ctx, d: int) -> Cand | None:
    fl, i, atr = ctx.fl, ctx.i, ctx.atr
    if ctx.bias != d:
        return None
    lb = 40
    a = max(0, i - lb)
    if d == 1:
        top_i = a + int(np.argmax(fl.h[a : i + 1]))
        pb = float(fl.h[top_i] - fl.l[top_i : i + 1].min())
        extreme = float(fl.l[top_i : i + 1].min())
    else:
        top_i = a + int(np.argmin(fl.l[a : i + 1]))
        pb = float(fl.h[top_i : i + 1].max() - fl.l[top_i])
        extreme = float(fl.h[top_i : i + 1].max())
    if i - top_i < 2 or pb < 0.9 * atr:
        return None
    rng = ctx.fl.dealing_range(i)
    value = False
    reasons = []
    if d == 1:
        near_ema = fl.l[i - 2 : i + 1].min() <= fl.ema21[i] + 0.3 * atr and fl.c[i] > fl.ema50[i] - 0.5 * atr
        near_ema50 = fl.l[i - 2 : i + 1].min() <= fl.ema50[i] + 0.3 * atr and fl.c[i] > fl.ema50[i] - 0.8 * atr
    else:
        near_ema = fl.h[i - 2 : i + 1].max() >= fl.ema21[i] - 0.3 * atr and fl.c[i] < fl.ema50[i] + 0.5 * atr
        near_ema50 = fl.h[i - 2 : i + 1].max() >= fl.ema50[i] - 0.3 * atr and fl.c[i] < fl.ema50[i] + 0.8 * atr
    if near_ema or near_ema50:
        value = True
        reasons.append(("Pullback to EMA 21/50", "structure", 5))
    zone_hit = None
    for z in fl.live_zones(i):
        if z.dir != d:
            continue
        touched = fl.l[i - 2 : i + 1].min() <= z.hi and fl.h[i - 2 : i + 1].max() >= z.lo
        if d == -1:
            touched = fl.h[i - 2 : i + 1].max() >= z.lo and fl.l[i - 2 : i + 1].min() <= z.hi
        if touched:
            zone_hit = z
            value = True
            reasons.append((("Order block tap" if z.kind == "ob" else "Fair value gap tap"), "structure", 6))
            break
    if rng:
        depth = (rng[1] - fl.c[i]) / (rng[1] - rng[0]) if d == 1 else (fl.c[i] - rng[0]) / (rng[1] - rng[0])
        if depth >= 0.5:
            value = True
    if not value:
        return None
    # not a reversal: retrace must not have already broken the larger structure
    if rng and ((d == 1 and fl.c[i] < rng[0] + 0.05 * (rng[1] - rng[0])) or (d == -1 and fl.c[i] > rng[1] - 0.05 * (rng[1] - rng[0]))):
        return None
    q, tags, age = _recent_trigger(ctx, d, 1)
    for ev in fl.recent_events(i, 3):
        if ev.dir == d:
            q = max(q, 0.9)
            tags = tags + [f"{ev.kind} back with the trend"]
            break
    status = "now" if q > 0 else "setup"
    trig = 8 + 12 * q if q > 0 else 3
    reasons += [(t, "pattern", 4) for t in tags]
    return Cand(d, "pullback", status, extreme, trig, reasons, trigger_age=age)


def strat_bos_retest(ctx: Ctx, d: int) -> Cand | None:
    fl, i, atr = ctx.fl, ctx.i, ctx.atr
    if ctx.bias == -d:
        return None
    evs = [e for e in fl.recent_events(i, ctx.mode.retest_window) if e.dir == d and e.idx < i]
    if not evs:
        return None
    ev = evs[-1]
    lvl = ev.level
    seg_l, seg_h, seg_c = fl.l[ev.idx + 1 : i + 1], fl.h[ev.idx + 1 : i + 1], fl.c[ev.idx + 1 : i + 1]
    if d == 1:
        if seg_l.min() > lvl + 0.35 * atr:
            return None  # never came back
        if seg_c.min() < lvl - 0.3 * atr:
            return None  # failed
        if not (lvl <= fl.c[i] <= lvl + 1.6 * atr):
            return None
        invalid = float(min(seg_l.min(), lvl - 0.3 * atr))
    else:
        if seg_h.max() < lvl - 0.35 * atr:
            return None
        if seg_c.max() > lvl + 0.3 * atr:
            return None
        if not (lvl - 1.6 * atr <= fl.c[i] <= lvl):
            return None
        invalid = float(max(seg_h.max(), lvl + 0.3 * atr))
    q, tags, age = _recent_trigger(ctx, d, 1)
    status = "now" if q > 0 else "setup"
    trig = 8 + 12 * q if q > 0 else 3
    kind = "Break of structure" if ev.kind == "BOS" else "Change of character"
    reasons = [(f"{kind} retest {L.format_level(lvl, ctx.inst.digits_for(lvl))}", "structure", 8 if ev.kind == "BOS" else 7)]
    reasons += [(t, "pattern", 4) for t in tags]
    c = Cand(d, "bos_retest", status, invalid, trig, reasons, trigger_age=age)
    r = ctx.round_near(lvl, 0.5 * atr, ctx.mode.round_min_tier)
    if r:
        c.level = (r[0], r[1])
    if ev.kind == "CHOCH" and ctx.bias == 0:
        c.reversal = True
    return c


def _pools(ctx: Ctx, d: int):
    """Resting liquidity below price (d=+1: lows get swept) or above (d=-1)."""
    fl, i, atr = ctx.fl, ctx.i, ctx.atr
    lb = ctx.mode.sweep_lookback
    pools = []
    if d == 1:
        idxs = fl.pivot_lows(i - 1, lb)
        prices = [(int(p), float(fl.l[p])) for p in idxs]
    else:
        idxs = fl.pivot_highs(i - 1, lb)
        prices = [(int(p), float(fl.h[p])) for p in idxs]
    for p, price in prices:
        pools.append((p, price, "swing", 1.0))
    # equal highs / lows: two pivots within 0.2 ATR make a deeper pool
    for a in range(len(prices)):
        for b in range(a + 1, len(prices)):
            if abs(prices[a][1] - prices[b][1]) <= 0.2 * atr:
                pools.append((max(prices[a][0], prices[b][0]), min(prices[a][1], prices[b][1]) if d == 1 else max(prices[a][1], prices[b][1]), "equal", 1.6))
    pd = fl.pd_lo[i] if d == 1 else fl.pd_hi[i]
    if not math.isnan(pd):
        pools.append((-1, float(pd), "pdl" if d == 1 else "pdh", 1.4))
    lo = float(fl.l[max(0, i - lb) : i + 1].min()) - atr
    hi = float(fl.h[max(0, i - lb) : i + 1].max()) + atr
    for lvl, tier in L.levels_between(lo, hi, ctx.big, ctx.min_step):
        if tier >= max(1, ctx.mode.round_min_tier):
            pools.append((-1, float(lvl), f"round{tier}", 1.0 + 0.2 * tier))
    return pools


def strat_sweep(ctx: Ctx, d: int) -> Cand | None:
    fl, i, atr = ctx.fl, ctx.i, ctx.atr
    best = None
    pools = _pools(ctx, d)
    for s in (i, i - 1, i - 2):
        if s < 5:
            continue
        for p, price, kind, w in pools:
            if p >= 0 and p + fl.k > s:
                continue
            if d == 1:
                pierce = price - fl.l[s]
                if not (pierce > 0.04 * atr and fl.c[s] > price and pierce <= 2.0 * atr):
                    continue
                if fl.c[s : i + 1].min() < price - 0.1 * atr:
                    continue
                if p >= 0 and fl.c[p + 1 : s].min() < price:  # already broken by a close -> not resting liquidity
                    continue
            else:
                pierce = fl.h[s] - price
                if not (pierce > 0.04 * atr and fl.c[s] < price and pierce <= 2.0 * atr):
                    continue
                if fl.c[s : i + 1].max() > price + 0.1 * atr:
                    continue
                if p >= 0 and fl.c[p + 1 : s].max() > price:
                    continue
            if best is None or w > best[0] or (w == best[0] and s > best[1]):
                best = (w, s, price, kind)
    if best is None:
        return None
    w, s, price, kind = best
    extreme = float(fl.l[s : i + 1].min()) if d == 1 else float(fl.h[s : i + 1].max())
    if d == 1:
        confirm = fl.c[i] > fl.h[s] if s < i else (fl.bull_pin[i] or fl.bull_engulf[i] or fl.close_pos[i] >= 0.65)
    else:
        confirm = fl.c[i] < fl.l[s] if s < i else (fl.bear_pin[i] or fl.bear_engulf[i] or fl.close_pos[i] <= 0.35)
    choch = any(e.dir == d and e.idx > s for e in fl.recent_events(i, i - s + 1))
    q, tags = _trigger_at(fl, i, d)
    status = "now" if confirm else "setup"
    trig = 6.0
    if confirm:
        trig = 11 + 5 * q + (4 if choch else 0)
    names = {"swing": "swing", "equal": "equal highs/lows", "pdh": "previous-day high", "pdl": "previous-day low"}
    digits = ctx.inst.digits_for(price)
    label = names.get(kind, "round number")
    side = "lows" if d == 1 else "highs"
    reasons = [(f"Swept {label} {L.format_level(price, digits)}", "structure", 10 + int(2 * (w - 1)))]
    if choch:
        reasons.append(("Change of character after sweep", "structure", 5))
    reasons += [(t, "pattern", 3) for t in tags]
    c = Cand(d, "sweep", status, extreme, min(20.0, trig), reasons, pool=price, reversal=True, trigger_age=i - s)
    if kind.startswith("round"):
        c.level = (price, int(kind[-1]))
    else:
        r = ctx.round_near(price, 0.4 * atr, max(1, ctx.mode.round_min_tier))
        if r:
            c.level = (r[0], r[1])
    c.counter_trend = ctx.bias == -d
    return c


def strat_round_number(ctx: Ctx, d: int) -> Cand | None:
    fl, i, atr = ctx.fl, ctx.i, ctx.atr
    min_tier = ctx.mode.round_min_tier
    if d == 1:
        cand_levels = L.levels_between(float(fl.l[i]) - 0.2 * atr, float(fl.l[i]) + 0.35 * atr, ctx.big, ctx.min_step)
    else:
        cand_levels = L.levels_between(float(fl.h[i]) - 0.35 * atr, float(fl.h[i]) + 0.2 * atr, ctx.big, ctx.min_step)
    cand_levels = [x for x in cand_levels if x[1] >= min_tier]
    if not cand_levels:
        return None
    lvl, tier = max(cand_levels, key=lambda x: (x[1], -abs(x[0] - fl.c[i])))
    q, tags = _trigger_at(fl, i, d)
    digits = ctx.inst.digits_for(lvl)
    name = L.format_level(lvl, digits)
    if d == 1:
        rejected = fl.l[i] <= lvl + 0.15 * atr and fl.c[i] > lvl and fl.c[i] - lvl <= 1.5 * atr
        wick_ok = lvl - fl.l[i] <= 1.0 * atr
        extreme = float(min(fl.l[i], fl.l[i - 1]))
        broke_before = fl.c[max(0, i - 25) : i - 1].min() < lvl
    else:
        rejected = fl.h[i] >= lvl - 0.15 * atr and fl.c[i] < lvl and lvl - fl.c[i] <= 1.5 * atr
        wick_ok = fl.h[i] - lvl <= 1.0 * atr
        extreme = float(max(fl.h[i], fl.h[i - 1]))
        broke_before = fl.c[max(0, i - 25) : i - 1].max() > lvl
    if not (rejected and wick_ok):
        return None
    counter = ctx.bias == -d
    if counter and tier < 3:
        return None
    if q == 0:
        status, trig = "setup", 3.0
    else:
        status, trig = "now", 8 + 12 * q
    reasons = [(f"Reaction at whole number {name}", "level", 8 + 2 * tier)]
    reasons += [(t, "pattern", 4) for t in tags]
    if broke_before:
        reasons.append(("Broken level retested", "structure", 4))
    c = Cand(d, "round_number", status, extreme, trig, reasons, level=(lvl, tier), counter_trend=counter)
    return c


def strat_range_fade(ctx: Ctx, d: int) -> Cand | None:
    fl, fh, i, j, atr = ctx.fl, ctx.fh, ctx.i, ctx.j, ctx.atr
    if fh is None or ctx.bias != 0 or fh.adx[j] >= 22:
        return None
    rng = fl.dealing_range(i)
    if not rng:
        return None
    lo, hi = rng
    if (hi - lo) < 3.0 * atr:
        return None
    depth = (fl.c[i] - lo) / (hi - lo)
    if d == 1:
        if not (depth <= 0.22 and fl.l[i] <= fl.bb_lo[i] + 0.2 * atr and fl.rsi[i] <= 38):
            return None
    else:
        if not (depth >= 0.78 and fl.h[i] >= fl.bb_up[i] - 0.2 * atr and fl.rsi[i] >= 62):
            return None
    q, tags = _trigger_at(fl, i, d)
    if q == 0:
        return None
    eq = (lo + hi) / 2
    far = (hi if d == 1 else lo) - d * 0.1 * atr
    extreme = float(min(fl.l[i - 1], fl.l[i]) if d == 1 else max(fl.h[i - 1], fl.h[i]))
    reasons = [("Range extreme + oversold" if d == 1 else "Range extreme + overbought", "momentum", 7)]
    reasons += [(t, "pattern", 4) for t in tags]
    c = Cand(d, "range_fade", "now", extreme, 7 + 11 * q, reasons, reversal=True)
    c.targets = (eq, eq + (far - eq) * 0.6, far)
    return c


def strat_breakout(ctx: Ctx, d: int) -> Cand | None:
    fl, i, atr = ctx.fl, ctx.i, ctx.atr
    if ctx.bias == -d or i < 60:
        return None
    if d == 1:
        level = float(fl.don_hi20[i - 1])
        broke = fl.c[i] > level
        impulse = fl.disp_up[i] or (fl.rng[i] >= 1.0 * atr and fl.close_pos[i] >= 0.72 and fl.c[i] > fl.o[i])
        ext = fl.c[i] - fl.ema21[i]
    else:
        level = float(fl.don_lo20[i - 1])
        broke = fl.c[i] < level
        impulse = fl.disp_dn[i] or (fl.rng[i] >= 1.0 * atr and fl.close_pos[i] <= 0.28 and fl.c[i] < fl.o[i])
        ext = fl.ema21[i] - fl.c[i]
    if not (broke and impulse) or ext > 2.6 * atr or fl.adx[i] < 17:
        return None
    squeeze = fl.bbw[i - 1] <= 1.45 * fl.bbw_min100[i - 1] if not math.isnan(fl.bbw_min100[i - 1]) else False
    vol_ok = True
    if fl.v[i] > 0 and fl.v[max(0, i - 20) : i].mean() > 0:
        vol_ok = fl.v[i] >= 1.2 * fl.v[max(0, i - 20) : i].mean()
    if not (squeeze or ctx.bias == d):
        return None
    if not vol_ok and not squeeze:
        return None
    invalid = max(float(fl.l[i]), float(fl.c[i] - 1.6 * atr)) if d == 1 else min(float(fl.h[i]), float(fl.c[i] + 1.6 * atr))
    reasons = [(f"Break of 20-bar {'high' if d == 1 else 'low'}", "momentum", 8)]
    if squeeze:
        reasons.append(("Volatility squeeze release", "momentum", 6))
    if fl.v[i] > 0 and vol_ok:
        reasons.append(("Volume expansion", "momentum", 3))
    c = Cand(d, "breakout", "now", invalid, 12 + (4 if squeeze else 0) + (3 if vol_ok else 0), reasons)
    r = ctx.round_near(level, 0.4 * atr, ctx.mode.round_min_tier)
    if r:
        c.level = (r[0], r[1])
    return c


STRATEGIES = {
    "pullback": strat_pullback,
    "bos_retest": strat_bos_retest,
    "sweep": strat_sweep,
    "round_number": strat_round_number,
    "range_fade": strat_range_fade,
    "breakout": strat_breakout,
}


# --------------------------------------------------------------------------------------
# construction and scoring
# --------------------------------------------------------------------------------------
def _session_points(ctx: Ctx) -> tuple[float, bool]:
    """(points, tradeable) from the clock: best liquidity scores highest, dead hours are skipped."""
    inst, mode = ctx.inst, ctx.mode
    if inst.always_on or mode.ltf in ("4h", "1d", "1w"):
        return 4.0, True
    hour = (ctx.now_ts // 3600) % 24
    if inst.category == "forex" and hour in (21, 22):
        return 0.0, False  # rollover: spreads blow out
    a, b = inst.prime_hours
    if a <= hour < b:
        return 6.0, True
    dist = min((a - hour) % 24, (hour - b + 1) % 24)
    if dist <= 2:
        return 3.0, True
    return 0.0, mode.ltf == "1h"


def _divergence(fl: Frame, i: int, d: int) -> bool:
    if d == 1:
        p = fl.pivot_lows(i, 60)
        if len(p) < 2:
            return False
        a, b = int(p[-2]), int(p[-1])
        return fl.l[b] < fl.l[a] and fl.rsi[b] > fl.rsi[a] + 2
    p = fl.pivot_highs(i, 60)
    if len(p) < 2:
        return False
    a, b = int(p[-2]), int(p[-1])
    return fl.h[b] > fl.h[a] and fl.rsi[b] < fl.rsi[a] - 2


def finalize(ctx: Ctx, c: Cand) -> dict | None:
    inst, mode, fl, fh, i, j = ctx.inst, ctx.mode, ctx.fl, ctx.fh, ctx.i, ctx.j
    atr, d = ctx.atr, c.dir
    entry = float(fl.c[i]) if c.entry_ref is None else c.entry_ref
    digits = inst.digits_for(entry)

    # ---- stop
    stop = c.invalid - d * mode.stop_buf_atr * atr
    if d * (entry - stop) < mode.min_stop_atr * atr:
        stop = entry - d * mode.min_stop_atr * atr
    # tuck the stop just beyond a round number sitting near it (stops cluster on them)
    for lvl, tier in L.levels_between(stop - 0.35 * atr, stop + 0.35 * atr, ctx.big, ctx.min_step):
        if tier >= 1:
            beyond = lvl - d * 0.2 * atr
            if d * (stop - beyond) < 0.35 * atr * 1.01 and d * (stop - lvl) >= -0.05 * atr:
                stop = beyond
            break
    risk = d * (entry - stop)
    if risk <= 0 or risk > mode.max_stop_atr * atr:
        return None
    spread = inst.spread_bps * 1e-4 * entry
    if spread > mode.max_spread_risk * risk:
        return None

    # ---- targets
    r1, r2, r3 = mode.tp_r
    blockers = ctx.blockers(d, entry, 8.0 * risk)
    if c.targets:
        tps = list(c.targets)
        if any(d * (tps[k] - entry) <= 0 for k in range(3)) or d * (tps[0] - entry) < 0.7 * risk:
            tps = [entry + d * risk * r for r in (r1, r2, r3)]
            if c.strategy == "range_fade":
                return None
    else:
        tps = []
        for r in (r1, r2, r3):
            raw = entry + d * risk * r
            for lvl, kind in blockers:
                dist_r = d * (lvl - entry) / risk
                if 0.9 <= dist_r < r and r - dist_r <= 0.9 * r:
                    raw = lvl - d * 0.1 * atr
                    break
            tps.append(raw)
    # keep targets ordered and meaningfully spaced
    for k in (1, 2):
        if d * (tps[k] - tps[k - 1]) < 0.4 * risk:
            tps[k] = tps[k - 1] + d * 0.4 * risk * k
    rr = d * (tps[1] - entry) / risk
    if rr < 1.4:
        return None
    first_block = next((b for b in blockers if d * (b[0] - entry) / risk < 1.8), None)
    room_pts = 3.0
    if blockers:
        nb = d * (blockers[0][0] - entry) / risk
        if nb < 1.0:
            return None
        room_pts = 3.0 if nb >= 2.2 else (1.5 if nb >= 1.5 else 0.0)

    # ---- scoring
    reasons = list(c.reasons)
    sc = {}

    # structure (0-20): does the bigger picture agree?
    if ctx.bias == d:
        st = 8.0 + 6.0 * ctx.bias_strength
        reasons.append((f"{mode.htf} trend {'up' if d == 1 else 'down'}", "structure", int(st)))
    elif ctx.bias == 0:
        st = 4.0
    else:
        st = 0.0
        c.counter_trend = True
    if fl.trend[i] == d:
        st += 4.0
    elif any(e.dir == d for e in fl.recent_events(i, 4)):
        st += 3.0
    stack = (fl.ema9[i] > fl.ema21[i] > fl.ema50[i]) if d == 1 else (fl.ema9[i] < fl.ema21[i] < fl.ema50[i])
    if stack:
        st += 2.0
    sc["structure"] = min(20.0, st)

    # location (0-20)
    loc = c.loc_pts
    rng = fl.dealing_range(i)
    if rng:
        depth = (rng[1] - entry) / (rng[1] - rng[0]) if d == 1 else (entry - rng[0]) / (rng[1] - rng[0])
        if depth >= 0.5:
            loc += 4 + 4 * min(1.0, (depth - 0.5) / 0.3)
            zone = "discount" if d == 1 else "premium"
            reasons.append((f"In {zone} ({int(depth * 100)}% retrace)", "structure", 6))
            if 0.62 <= depth <= 0.79:
                loc += 2
                reasons.append(("Inside the 0.62-0.79 OTE band", "structure", 2))
        elif depth < 0.3:
            loc -= 3
    for z in fl.live_zones(i):
        if z.dir == d and fl.l[max(0, i - 2) : i + 1].min() <= z.hi and fl.h[max(0, i - 2) : i + 1].max() >= z.lo:
            loc += 5
            if not any("Order block" in r[0] or "gap" in r[0] for r in reasons):
                reasons.append((("Order block" if z.kind == "ob" else "Fair value gap") + " tap", "structure", 5))
            break
    near21 = abs(fl.c[i] - fl.ema21[i]) <= 0.5 * atr or abs(fl.c[i] - fl.ema50[i]) <= 0.6 * atr
    if near21:
        loc += 3
    sc["location"] = max(0.0, min(20.0, loc))

    sc["trigger"] = max(0.0, min(20.0, c.trigger_pts - (2.5 * c.trigger_age if c.trigger_age else 0)))

    # momentum (0-12)
    mom = 0.0
    rsi, rsi1 = fl.rsi[i], fl.rsi[i - 1]
    if d == 1:
        if 30 <= rsi <= 58:
            mom += 3
        if rsi > rsi1 and rsi1 < 50:
            mom += 3
    else:
        if 42 <= rsi <= 70:
            mom += 3
        if rsi < rsi1 and rsi1 > 50:
            mom += 3
    if fh is not None and fh.adx[j] >= 20 and not c.reversal:
        mom += 3
    if c.strategy == "range_fade" and fh is not None and fh.adx[j] < 22:
        mom += 3
    if _divergence(fl, i, d):
        mom += 4
        reasons.append(("RSI divergence", "momentum", 4))
    vol_ratio = atr / max(1e-12, float(np.nanmean(fl.atr[max(0, i - 50) : i + 1])))
    if 0.7 <= vol_ratio <= 2.0:
        mom += 2
    if c.strategy == "breakout":
        mom += 3
    sc["momentum"] = min(12.0, mom)

    # levels (0-14)
    lv = 0.0
    if c.level:
        lvl, tier = c.level
        lv += 3 + 6 * L.TIER_WEIGHT[tier]
        if not any(r[1] == "level" for r in reasons) and not any("whole number" in r[0] or "round" in r[0] for r in reasons):
            reasons.append((f"At whole number {L.format_level(lvl, inst.digits_for(lvl))}", "level", int(3 + 6 * L.TIER_WEIGHT[tier])))
    else:
        r = ctx.round_near(entry, 0.35 * atr, max(1, mode.round_min_tier))
        if r:
            lv += 2 + 3 * L.TIER_WEIGHT[r[1]]
            reasons.append((f"Near whole number {L.format_level(r[0], inst.digits_for(r[0]))}", "level", 3))
    lv += room_pts
    sc["levels"] = min(14.0, lv)

    sess, tradeable = _session_points(ctx)
    if not tradeable:
        return None
    sc["session"] = sess

    # prime grid: experimental, capped at 3 points
    pr_ref = c.pool if c.pool is not None else (c.level[0] if c.level else entry)
    pm = L.nearest_prime_level(pr_ref, ctx.big, 0.25 * atr)
    prime = 0.0
    if pm and not ctx.cfg.get("no_prime") and ctx.min_step <= ctx.big / 10.0 * 1.001:
        prime = 3.0 * (1 - abs(pm[1]) / (0.25 * atr))
        if prime >= 1.0:
            reasons.append((f"Prime-grid level {L.format_level(pm[0], inst.digits_for(pm[0]))}", "prime", int(round(prime))))
    sc["prime"] = round(prime, 1)

    risk_pts = 0.0
    risk_pts += 3.0 if rr >= 2.8 else (2.0 if rr >= 2.0 else 1.0)
    risk_pts += 2.0 if spread <= 0.06 * risk else (1.0 if spread <= 0.1 * risk else 0.0)
    sc["risk"] = risk_pts

    score = sum(sc.values())
    if c.counter_trend:
        score -= 8.0
    if c.status == "setup":
        score -= 4.0
    score = float(int(round(max(0.0, min(100.0, score)))))
    if score < ctx.min_score:
        return None

    unit = inst.unit_size(entry)
    reasons.sort(key=lambda r: -r[2])
    price_now = ctx.price or entry
    out = {
        "symbol": inst.symbol,
        "name": inst.name,
        "category": inst.category,
        "mode": mode.key,
        "htf": mode.htf,
        "ltf": mode.ltf,
        "direction": "BUY" if d == 1 else "SELL",
        "dir": d,
        "status": c.status,
        "strategy": c.strategy,
        "strategy_label": STRATEGY_LABELS[c.strategy],
        "grade": grade_for(score),
        "score": int(round(score)),
        "price": price_now,
        "entry": entry,
        "stop": stop,
        "tp1": tps[0],
        "tp2": tps[1],
        "tp3": tps[2],
        "rr": round(rr, 2),
        "risk_dist": risk,
        "digits": digits,
        "unit": inst.unit_name(),
        "unit_size": unit,
        "risk_units": round(risk / unit, 2),
        "tp1_units": round(abs(tps[0] - entry) / unit, 2),
        "tp2_units": round(abs(tps[1] - entry) / unit, 2),
        "tp3_units": round(abs(tps[2] - entry) / unit, 2),
        "reasons": [{"tag": t, "kind": k, "weight": int(w)} for t, k, w in reasons[:8]],
        "breakdown": {k: int(round(v)) for k, v in sc.items()},
        "breakdown_max": {"structure": 20, "location": 20, "trigger": 20, "momentum": 12, "levels": 14, "session": 6, "prime": 3, "risk": 5},
        "htf_trend": ctx.htf_trend,
        "rsi": round(float(rsi), 1),
        "adx": round(float(fh.adx[j] if fh is not None else fl.adx[i]), 1),
        "atr": float(atr),
        "round_level": ({"price": c.level[0], "tier": c.level[1], "label": L.format_level(c.level[0], inst.digits_for(c.level[0]))} if c.level else None),
        "trail_k": TRAIL_K,
        "trail_dist": TRAIL_K * atr,
        "trail_units": round(TRAIL_K * atr / unit, 2),
        "bar_t": int(fl.t[i]),
        "spread": spread,
        "counter_trend": bool(c.counter_trend),
    }
    out["note"] = make_note(out, c)
    return out


def make_note(s: dict, c: Cand) -> str:
    side = "Buy" if s["dir"] == 1 else "Sell"
    base = {
        "pullback": f"{side} the pullback with the {s['htf']} trend; stop beyond the pullback extreme.",
        "bos_retest": f"{side} the retest of the broken structure level; stop beyond the retest extreme.",
        "sweep": f"{side} the reclaim after liquidity was swept; stop beyond the wick.",
        "round_number": f"{side} the reaction at the whole number; stop beyond the wick.",
        "range_fade": f"{side} the range edge back toward the middle; the {s['htf']} trend is flat.",
        "breakout": f"{side} the squeeze breakout with the trend; stop back inside the range.",
    }[s["strategy"]]
    if s["status"] == "setup":
        base += " Wait for a confirming candle before entering."
    if c.counter_trend:
        base += f" Counter-trend to the {s['htf']} bias: smaller size."
    if s["mode"] == "leap" and s["category"] == "stocks":
        base += " Position-trade horizon: shares or a long-dated (LEAPS) call, sized as a defined-risk trade."
    return base


def analyze(inst: Instrument, mode: Mode, fl: Frame, fh: Frame | None, i: int, j: int, now_ts: int,
            price: float | None = None, strategies=None, cfg: dict | None = None) -> dict | None:
    """Return the best signal for (inst, mode) as of closed entry-TF bar i and closed bias-TF bar j."""
    if i < mode.ltf_min or fh is None or j < mode.htf_min:
        return None
    cfg = cfg or {}
    gate_min = mode.min_score
    if not cfg.get("no_gates"):
        key = (inst.category, mode.key)
        if key in EDGE_GATES:
            if EDGE_GATES[key] is None:
                return None
            gate_min = max(gate_min, EDGE_GATES[key])
    atr = float(fl.atr[i])
    if not atr > 0:
        return None
    ctx = Ctx(inst, mode, fl, fh, i, j, now_ts, cfg=cfg)
    ctx.min_score = max(gate_min, int(cfg.get("min_score", 0)))
    ctx.price = float(price) if price is not None else float(fl.c[i])
    ctx.atr = atr
    ctx.big = inst.big_step(float(fl.c[i]))
    ctx.min_step = mode.level_min_step_atr * atr
    ctx.bias, ctx.bias_strength, ctx.htf_trend = htf_bias(fh, j)
    best: dict[int, dict] = {}
    for name in strategies or cfg.get("strategies") or ENABLED_STRATEGIES:
        fn = STRATEGIES[name]
        for d in (1, -1):
            try:
                c = fn(ctx, d)
            except IndexError:
                c = None
            if c is None:
                continue
            sig = finalize(ctx, c)
            if sig and (d not in best or sig["score"] > best[d]["score"]):
                best[d] = sig
    if not best:
        return None
    if len(best) == 2:
        a, b = best[1], best[-1]
        if abs(a["score"] - b["score"]) < 6:
            return None
        return a if a["score"] > b["score"] else b
    return next(iter(best.values()))
