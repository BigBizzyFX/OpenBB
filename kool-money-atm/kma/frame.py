"""Per-timeframe feature frame.

A Frame precomputes every causal feature the strategies need over a full bar
array: indicators, confirmed swing pivots, market-structure state (trend, BOS,
CHoCH), fair-value gaps, order blocks, previous-period highs/lows and candle
shape flags. Because every feature at index i only uses bars <= i, the same
frame serves the live scanner (look at the last index) and the backtester (walk
i forward) with zero lookahead.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import indicators as ta

TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800}


@dataclass
class Bars:
    tf: str
    t: np.ndarray  # bar open time, epoch seconds
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    v: np.ndarray

    @property
    def n(self) -> int:
        return len(self.t)

    def slice(self, a: int, b: int) -> "Bars":
        return Bars(self.tf, self.t[a:b], self.o[a:b], self.h[a:b], self.l[a:b], self.c[a:b], self.v[a:b])

    def head(self, n: int) -> "Bars":
        return self.slice(0, n)


@dataclass
class Event:
    idx: int  # bar index where the break closed
    kind: str  # "BOS" | "CHOCH"
    dir: int  # +1 / -1
    level: float  # the swing price that was broken
    pivot_idx: int  # bar index of the swing that was broken
    origin_idx: int  # start of the impulse leg (opposite swing before the break)


@dataclass
class Zone:
    kind: str  # "ob" | "fvg"
    dir: int  # +1 bullish (demand), -1 bearish (supply)
    lo: float
    hi: float
    born: int  # bar index at which the zone became known
    dead: int  # first bar index at which it was closed through (n if never)
    t0: int = 0


def pivots(h: np.ndarray, l: np.ndarray, k: int):
    """Indices of fractal swing highs/lows with k bars each side (confirmed k bars later)."""
    n = len(h)
    hi, lo = [], []
    if n < 2 * k + 1:
        return np.array(hi, dtype=int), np.array(lo, dtype=int)
    wh = np.lib.stride_tricks.sliding_window_view(h, 2 * k + 1)
    wl = np.lib.stride_tricks.sliding_window_view(l, 2 * k + 1)
    centre_h = wh[:, k]
    centre_l = wl[:, k]
    left_h = wh[:, :k].max(axis=1)
    right_h = wh[:, k + 1 :].max(axis=1)
    left_l = wl[:, :k].min(axis=1)
    right_l = wl[:, k + 1 :].min(axis=1)
    is_hi = (centre_h > left_h) & (centre_h >= right_h)
    is_lo = (centre_l < left_l) & (centre_l <= right_l)
    return np.where(is_hi)[0] + k, np.where(is_lo)[0] + k


def _last_confirmed(idx: np.ndarray, k: int, n: int) -> np.ndarray:
    mark = np.full(n, -1, dtype=int)
    for p in idx:
        if p + k < n:
            mark[p + k] = p
    return np.maximum.accumulate(mark)


def _prev_period_hl(t, h, l, tfsec: int, rollover_shift: int):
    n = len(t)
    nan = np.full(n, np.nan)
    if tfsec >= 604800 or n == 0:
        return nan, nan
    if tfsec >= 86400:
        days = (t // 86400)
        grp = (days + 3) // 7  # Monday-based week
    else:
        grp = (t + rollover_shift) // 86400
    _, start, counts = np.unique(grp, return_index=True, return_counts=True)
    ghi = np.maximum.reduceat(h, start)
    glo = np.minimum.reduceat(l, start)
    prev_hi = np.concatenate(([np.nan], ghi[:-1]))
    prev_lo = np.concatenate(([np.nan], glo[:-1]))
    return np.repeat(prev_hi, counts), np.repeat(prev_lo, counts)


class Frame:
    def __init__(self, bars: Bars, pivot_k: int = 3, major_k: int = 6, fx_rollover: bool = False):
        self.bars = bars
        self.tf = bars.tf
        self.tfsec = TF_SECONDS[bars.tf]
        self.n = bars.n
        self.t, self.o, self.h, self.l, self.c, self.v = bars.t, bars.o, bars.h, bars.l, bars.c, bars.v
        self.k = pivot_k
        self.major_k = major_k
        h, l, c, o = self.h, self.l, self.c, self.o

        self.atr = ta.atr(h, l, c, 14)
        self.rsi = ta.rsi(c, 14)
        self.adx = ta.adx(h, l, c, 14)
        self.ema9 = ta.ema(c, 9)
        self.ema21 = ta.ema(c, 21)
        self.ema50 = ta.ema(c, 50)
        self.ema200 = ta.ema(c, 200)
        self.bb_mid, self.bb_up, self.bb_lo = ta.bollinger(c, 20, 2.0)
        with np.errstate(divide="ignore", invalid="ignore"):
            self.bbw = (self.bb_up - self.bb_lo) / self.bb_mid
        self.bbw_min100 = ta.rolling_min(np.nan_to_num(self.bbw, nan=1.0), 100)
        self.don_hi20 = ta.rolling_max(h, 20)
        self.don_lo20 = ta.rolling_min(l, 20)

        rng = np.maximum(h - l, 1e-12)
        self.rng = rng
        self.body = np.abs(c - o)
        top = np.maximum(o, c)
        bot = np.minimum(o, c)
        self.upw = (h - top) / rng
        self.low_w = (bot - l) / rng
        self.close_pos = (c - l) / rng
        prev_c = np.concatenate(([c[0]], c[:-1]))
        prev_o = np.concatenate(([o[0]], o[:-1]))
        a = self.atr
        self.bull_pin = (self.low_w >= 0.55) & (self.body / rng <= 0.4) & (self.close_pos >= 0.55)
        self.bear_pin = (self.upw >= 0.55) & (self.body / rng <= 0.4) & (self.close_pos <= 0.45)
        self.bull_engulf = (c > o) & (prev_c < prev_o) & (c >= prev_o) & (o <= prev_c) & (self.body >= 0.45 * a)
        self.bear_engulf = (c < o) & (prev_c > prev_o) & (c <= prev_o) & (o >= prev_c) & (self.body >= 0.45 * a)
        self.disp_up = (c > o) & (rng >= 1.1 * a) & (self.body / rng >= 0.6) & (self.close_pos >= 0.7)
        self.disp_dn = (c < o) & (rng >= 1.1 * a) & (self.body / rng >= 0.6) & (self.close_pos <= 0.3)

        # swing pivots and structure
        self.ph, self.pl = pivots(h, l, pivot_k)
        self.last_ph = _last_confirmed(self.ph, pivot_k, self.n)
        self.last_pl = _last_confirmed(self.pl, pivot_k, self.n)
        self.mph, self.mpl = pivots(h, l, major_k)
        self.last_mph = _last_confirmed(self.mph, major_k, self.n)
        self.last_mpl = _last_confirmed(self.mpl, major_k, self.n)
        self.trend = np.zeros(self.n, dtype=np.int8)
        self.events: list[Event] = []
        self._structure()
        self.zones: list[Zone] = []
        self._fvgs()
        self._order_blocks()
        self.zones.sort(key=lambda z: z.born)
        self._zone_born = np.array([z.born for z in self.zones], dtype=int)

        shift = 2 * 3600 if fx_rollover else 0
        self.pd_hi, self.pd_lo = _prev_period_hl(self.t, h, l, self.tfsec, shift)

    def _structure(self):
        h, l, c = self.h, self.l, self.c
        n, k = self.n, self.k
        trend = 0
        sh_i = sl_i = -1
        sh_armed = sl_armed = False
        ph_set = set(self.ph.tolist())
        pl_set = set(self.pl.tolist())
        for i in range(n):
            p = i - k
            if p >= 0:
                if p in ph_set:
                    sh_i, sh_armed = p, True
                if p in pl_set:
                    sl_i, sl_armed = p, True
            if sh_armed and c[i] > h[sh_i]:
                origin = sl_i if sl_i >= 0 else max(0, sh_i - 5)
                self.events.append(Event(i, "BOS" if trend == 1 else "CHOCH", 1, float(h[sh_i]), sh_i, origin))
                trend, sh_armed = 1, False
            elif sl_armed and c[i] < l[sl_i]:
                origin = sh_i if sh_i >= 0 else max(0, sl_i - 5)
                self.events.append(Event(i, "BOS" if trend == -1 else "CHOCH", -1, float(l[sl_i]), sl_i, origin))
                trend, sl_armed = -1, False
            self.trend[i] = trend
        self._ev_idx = np.array([e.idx for e in self.events], dtype=int)

    def _fvgs(self):
        h, l, c, a = self.h, self.l, self.c, self.atr
        n = self.n
        for i in range(2, n):
            gap_up = l[i] - h[i - 2]
            gap_dn = l[i - 2] - h[i]
            if gap_up > 0.15 * a[i] and c[i - 1] > self.o[i - 1]:
                lo, hi = float(h[i - 2]), float(l[i])
                dead = n
                for j in range(i + 1, min(n, i + 200)):
                    if c[j] < lo:
                        dead = j
                        break
                self.zones.append(Zone("fvg", 1, lo, hi, i, dead, int(self.t[i - 1])))
            elif gap_dn > 0.15 * a[i] and c[i - 1] < self.o[i - 1]:
                lo, hi = float(h[i]), float(l[i - 2])
                dead = n
                for j in range(i + 1, min(n, i + 200)):
                    if c[j] > hi:
                        dead = j
                        break
                self.zones.append(Zone("fvg", -1, lo, hi, i, dead, int(self.t[i - 1])))

    def _order_blocks(self):
        h, l, c, o = self.h, self.l, self.c, self.o
        n = self.n
        for ev in self.events:
            a, b = max(0, ev.origin_idx), ev.idx
            if b - a < 2 or b - a > 80:
                continue
            if ev.dir == 1:
                j = a + int(np.argmin(l[a : b + 1]))
                lo, hi = float(l[j]), float(max(o[j], c[j]))
                if hi - lo < 0.2 * self.atr[b]:
                    hi = lo + 0.2 * float(self.atr[b])
                dead = n
                for m in range(b + 1, min(n, b + 300)):
                    if c[m] < lo:
                        dead = m
                        break
                self.zones.append(Zone("ob", 1, lo, hi, b, dead, int(self.t[j])))
            else:
                j = a + int(np.argmax(h[a : b + 1]))
                lo, hi = float(min(o[j], c[j])), float(h[j])
                if hi - lo < 0.2 * self.atr[b]:
                    lo = hi - 0.2 * float(self.atr[b])
                dead = n
                for m in range(b + 1, min(n, b + 300)):
                    if c[m] > hi:
                        dead = m
                        break
                self.zones.append(Zone("ob", -1, lo, hi, b, dead, int(self.t[j])))

    # ----- queries (all causal at index i) -----
    def live_zones(self, i: int, max_age: int = 120) -> list[Zone]:
        a = int(np.searchsorted(self._zone_born, i - max_age, side="left"))
        b = int(np.searchsorted(self._zone_born, i, side="right"))
        return [z for z in self.zones[a:b] if i < z.dead]

    def recent_events(self, i: int, within: int) -> list[Event]:
        if len(self._ev_idx) == 0:
            return []
        hi = np.searchsorted(self._ev_idx, i, side="right")
        lo = np.searchsorted(self._ev_idx, i - within, side="left")
        return self.events[lo:hi]

    def pivot_highs(self, i: int, lookback: int, major: bool = False):
        arr, k = (self.mph, self.major_k) if major else (self.ph, self.k)
        a = np.searchsorted(arr, i - lookback, side="left")
        b = np.searchsorted(arr, i - k, side="right")
        return arr[a:b]

    def pivot_lows(self, i: int, lookback: int, major: bool = False):
        arr, k = (self.mpl, self.major_k) if major else (self.pl, self.k)
        a = np.searchsorted(arr, i - lookback, side="left")
        b = np.searchsorted(arr, i - k, side="right")
        return arr[a:b]

    def dealing_range(self, i: int):
        """(low, high) of the current major swing range, or None."""
        ih, il = self.last_mph[i], self.last_mpl[i]
        if ih < 0 or il < 0:
            lo = float(self.l[max(0, i - 60) : i + 1].min())
            hi = float(self.h[max(0, i - 60) : i + 1].max())
            return (lo, hi) if hi > lo else None
        hi, lo = float(self.h[ih]), float(self.l[il])
        # if price has already run beyond the last major swing, extend the range to it
        hi = max(hi, float(self.h[max(ih, il) : i + 1].max()))
        lo = min(lo, float(self.l[max(ih, il) : i + 1].min()))
        return (lo, hi) if hi > lo else None

    def swing_labels(self, last: int = 14):
        """HH/HL/LH/LL labels for the most recent confirmed minor pivots."""
        piv = sorted([(int(i), float(self.h[i]), "H") for i in self.mph] + [(int(i), float(self.l[i]), "L") for i in self.mpl])
        out = []
        last_h = last_l = None
        for idx, price, kind in piv:
            if kind == "H":
                lab = None if last_h is None else ("HH" if price > last_h else "LH")
                last_h = price
            else:
                lab = None if last_l is None else ("HL" if price > last_l else "LL")
                last_l = price
            if lab:
                out.append({"t": int(self.t[idx]), "price": price, "type": lab})
        return out[-last:]
