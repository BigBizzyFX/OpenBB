"""Build the chart payload for /api/chart."""

from __future__ import annotations

import math

import numpy as np

from . import levels as L
from .frame import Frame
from .instruments import Instrument
from .modes import Mode


def _nn(a):
    return [None if (x is None or (isinstance(x, float) and math.isnan(x))) else float(x) for x in a]


def chart_payload(inst: Instrument, mode: Mode, fl: Frame, fh: Frame | None, raw_last, signal, others, bars: int = 140) -> dict:
    n = fl.n
    a = max(0, n - bars)
    t, o, h, l, c, v = fl.t[a:], fl.o[a:], fl.h[a:], fl.l[a:], fl.c[a:], fl.v[a:]
    candles = [[int(t[k]), float(o[k]), float(h[k]), float(l[k]), float(c[k]), float(v[k])] for k in range(len(t))]
    if raw_last is not None:
        rt, ro, rh, rl, rc, rv = raw_last
        if rt > t[-1]:
            candles.append([int(rt), float(ro), float(rh), float(rl), float(rc), float(rv)])
    lo = min(x[3] for x in candles)
    hi = max(x[2] for x in candles)
    if signal:
        lo, hi = min(lo, signal["stop"], signal["tp1"]), max(hi, signal["stop"], signal["tp1"], signal["tp2"])
    pad = (hi - lo) * 0.08
    lo, hi = lo - pad, hi + pad
    atr = float(fl.atr[-1])
    price = float(c[-1])
    big = inst.big_step(price)
    digits = inst.digits_for(price)
    lvls = []
    min_step = mode.level_min_step_atr * atr
    rl_ = L.levels_between(lo, hi, big, min_step, 200)
    while len(rl_) > 16 and min_step < big:
        min_step *= 1.6
        rl_ = L.levels_between(lo, hi, big, min_step, 200)
    for p, tier in rl_:
        kind = {3: "round3", 2: "round2", 1: "round1", 0: "round1"}[tier]
        lvls.append({"price": float(p), "kind": kind, "label": L.format_level(p, digits), "strength": tier})
    fine = big / 10.0
    if (hi - lo) / fine < 400:
        for k in range(int(lo / fine), int(hi / fine) + 2):
            p = k * fine
            if lo <= p <= hi and L.is_prime_level(p, big) and L._is_prime(k):
                lvls.append({"price": float(p), "kind": "prime", "label": L.format_level(p, digits), "strength": 0})
    i = n - 1
    for p in fl.pivot_highs(i, bars, major=True)[-4:]:
        lvls.append({"price": float(fl.h[p]), "kind": "swing_high", "label": "SH", "strength": 1})
    for p in fl.pivot_lows(i, bars, major=True)[-4:]:
        lvls.append({"price": float(fl.l[p]), "kind": "swing_low", "label": "SL", "strength": 1})
    if not math.isnan(fl.pd_hi[i]):
        lvls.append({"price": float(fl.pd_hi[i]), "kind": "pdh", "label": "PDH", "strength": 2})
        lvls.append({"price": float(fl.pd_lo[i]), "kind": "pdl", "label": "PDL", "strength": 2})
    dr = fl.dealing_range(i)
    zones = []
    t0 = int(t[0])
    if dr:
        eq = (dr[0] + dr[1]) / 2
        lvls.append({"price": float(eq), "kind": "eq", "label": "EQ", "strength": 1})
        zones.append({"from": float(eq), "to": float(dr[1]), "kind": "premium", "t0": t0})
        zones.append({"from": float(dr[0]), "to": float(eq), "kind": "discount", "t0": t0})
    for z in fl.live_zones(i, max_age=bars):
        kind = ("ob_" if z.kind == "ob" else "fvg_") + ("bull" if z.dir == 1 else "bear")
        zones.append({"from": z.lo, "to": z.hi, "kind": kind, "t0": int(fl.t[z.born])})
    pub = lambda s: None if s is None else {k: v for k, v in s.items() if k not in ("dir", "bar_t", "spread")}
    return {
        "symbol": inst.symbol, "tf": mode.ltf, "htf": mode.htf, "digits": digits, "unit": inst.unit_name(),
        "unit_size": inst.unit_size(price), "candles": candles,
        "ema": {"fast": _nn(fl.ema21[a:]) + ([None] if len(candles) > len(t) else []),
                "slow": _nn(fl.ema50[a:]) + ([None] if len(candles) > len(t) else [])},
        "levels": lvls,
        "swings": [s for s in fl.swing_labels(16) if s["t"] >= t0],
        "zones": zones,
        "signal": pub(signal),
        "other_signals": [pub(s) for s in others],
    }
