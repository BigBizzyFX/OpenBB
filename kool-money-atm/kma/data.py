"""Market data: Yahoo Finance (free, delayed ~minutes), CSV files, a pushed MT5 feed, and a
deterministic synthetic generator used for DEMO mode and tests.

All providers return `Bars` (open-time stamped, UTC seconds). The hub caches them,
resamples 1h -> 4h, and hands the scanner only fully closed bars.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request
import zlib

import numpy as np

from .frame import TF_SECONDS, Bars
from .instruments import Instrument

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval={iv}&range={rng}&includePrePost=false"
YAHOO_IV = {"5m": "5m", "15m": "15m", "1h": "1h", "1d": "1d", "1w": "1wk"}
RANGE_LIVE = {"5m": "10d", "15m": "30d", "1h": "180d", "1d": "3y", "1w": "10y"}
RANGE_LONG = {"5m": "59d", "15m": "59d", "1h": "729d", "1d": "15y", "1w": "20y"}
KEEP = {"5m": 1800, "15m": 1500, "1h": 1300, "4h": 1100, "1d": 900, "1w": 520}
TTL = {"5m": 45, "15m": 90, "1h": 240, "4h": 240, "1d": 900, "1w": 3600}
UA = "Mozilla/5.0"


def empty(tf: str) -> Bars:
    z = np.zeros(0)
    return Bars(tf, z.astype(np.int64), z, z, z, z, z)


def resample(b: Bars, tf: str) -> Bars:
    """Aggregate to a coarser timeframe aligned to UTC multiples."""
    step = TF_SECONDS[tf]
    if b.n == 0:
        return empty(tf)
    g = (b.t // step) * step
    _, start = np.unique(g, return_index=True)
    return Bars(
        tf,
        g[start].astype(np.int64),
        b.o[start],
        np.maximum.reduceat(b.h, start),
        np.minimum.reduceat(b.l, start),
        b.c[np.r_[start[1:] - 1, b.n - 1]],
        np.add.reduceat(b.v, start),
    )


def drop_forming(b: Bars, now: float) -> Bars:
    if b.n and now < b.t[-1] + TF_SECONDS[b.tf]:
        return b.head(b.n - 1)
    return b


def fetch_yahoo(inst: Instrument, tf: str, long: bool = False, timeout: float = 15.0) -> Bars:
    base = "1h" if tf == "4h" else tf
    rng = (RANGE_LONG if long else RANGE_LIVE)[base]
    url = YAHOO.format(sym=urllib.parse.quote(inst.yahoo, safe=""), iv=YAHOO_IV[base], rng=rng)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    res = data["chart"]["result"]
    if not res:
        raise RuntimeError(f"no data for {inst.symbol}")
    res = res[0]
    ts = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    arr = np.array(
        [ts, q["open"], q["high"], q["low"], q["close"], q.get("volume") or [0] * len(ts)], dtype=float
    )
    arr = arr[:, ~np.isnan(arr[:5]).any(axis=0)] if arr.size else arr
    if arr.shape[1] == 0:
        raise RuntimeError(f"empty data for {inst.symbol}")
    b = Bars(base, arr[0].astype(np.int64), arr[1], arr[2], arr[3], arr[4], np.nan_to_num(arr[5]))
    # Yahoo sometimes repeats the last timestamp
    keep = np.r_[True, np.diff(b.t) > 0]
    b = Bars(base, b.t[keep], b.o[keep], b.h[keep], b.l[keep], b.c[keep], b.v[keep])
    return resample(b, "4h") if tf == "4h" else b


def load_csv(path: str, tf: str) -> Bars:
    """CSV with header: time,open,high,low,close[,volume]; time is epoch seconds or ISO-8601."""
    import csv
    from datetime import datetime, timezone

    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            r = {k.strip().lower(): v for k, v in r.items()}
            t = r.get("time") or r.get("timestamp") or r.get("date") or r.get("datetime")
            try:
                ts = int(float(t))
            except ValueError:
                ts = int(datetime.fromisoformat(t.replace("Z", "+00:00")).replace(tzinfo=timezone.utc).timestamp()) if "+" not in t else int(datetime.fromisoformat(t).timestamp())
            rows.append((ts, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r.get("volume") or 0)))
    rows.sort()
    a = np.array(rows, dtype=float)
    return Bars(tf, a[:, 0].astype(np.int64), a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5])


# ----------------------------------------------------------------------------- synthetic
DEMO_BASE = {
    "EURUSD": 1.0850, "GBPUSD": 1.2700, "USDJPY": 149.5, "AUDUSD": 0.6550, "NZDUSD": 0.5950, "USDCAD": 1.3600,
    "USDCHF": 0.8800, "EURGBP": 0.8550, "EURJPY": 162.0, "GBPJPY": 190.0, "AUDJPY": 98.0, "EURAUD": 1.6550,
    "GBPCAD": 1.7300, "EURCHF": 0.9550, "XAUUSD": 2650.0, "XAGUSD": 31.0, "XPTUSD": 980.0, "XCUUSD": 4.2,
    "US500": 6000.0, "NAS100": 21000.0, "US30": 43500.0, "US2000": 2350.0, "GER40": 20200.0, "UK100": 8300.0,
    "FRA40": 7400.0, "JPN225": 39000.0, "HK50": 19800.0, "AUS200": 8300.0, "BTCUSD": 97000.0, "ETHUSD": 3600.0,
    "SOLUSD": 220.0, "XRPUSD": 2.3, "BNBUSD": 690.0, "DOGEUSD": 0.38, "ADAUSD": 1.05, "LINKUSD": 24.0,
    "AVAXUSD": 42.0, "USOIL": 70.0, "UKOIL": 74.0, "NATGAS": 3.2,
}
DEMO_VOL = {"forex": 0.0006, "metals": 0.0011, "indices": 0.0010, "crypto": 0.0028, "stocks": 0.0018, "energy": 0.0020}


def _regimes(rng: np.random.Generator, n: int, mean_len: int):
    """Piecewise-constant regime path: 0 range, +1 up-trend, -1 down-trend."""
    out = np.zeros(n)
    i = 0
    while i < n:
        ln = int(rng.exponential(mean_len)) + mean_len // 4
        out[i : i + ln] = rng.choice([-1, 0, 0, 1])
        i += ln
    return out


def _path(rng, n, base, vol, mean_len):
    reg = _regimes(rng, n, mean_len)
    volclust = np.exp(0.35 * np.convolve(rng.standard_normal(n), np.ones(30) / 30, "same") * 5.5)
    drift = reg * vol * 0.12
    # ranges mean-revert; trends persist
    r = drift + vol * volclust * rng.standard_normal(n)
    mr = np.zeros(n)
    x = 0.0
    for k in range(n):
        if reg[k] == 0:
            x = 0.92 * x + r[k]
            r[k] = r[k] - 0.05 * x
        else:
            x = 0.0
    c = base * np.exp(np.cumsum(r))
    return c, vol * volclust


def _ohlc(rng, c, base_open, v):
    o = np.concatenate(([base_open], c[:-1]))
    hi = np.maximum(o, c) * (1 + np.abs(rng.standard_normal(len(c))) * v * 0.45)
    lo = np.minimum(o, c) * (1 - np.abs(rng.standard_normal(len(c))) * v * 0.45)
    return o, hi, lo


def synth(inst: Instrument, now: float) -> dict[str, Bars]:
    """Deterministic multi-timeframe synthetic history ending at `now`."""
    seed = zlib.crc32(inst.symbol.encode())
    vol5 = DEMO_VOL[inst.category]
    base = DEMO_BASE.get(inst.symbol, 100.0)
    day = int(now // 86400)
    # daily history: 1500 days up to 30 days ago
    rng = np.random.default_rng(seed)
    nd = 1500
    vol_d = vol5 * math.sqrt(288) * 0.9
    cd, vd = _path(rng, nd, base, vol_d, 60)
    cd = cd * (base / cd[-1]) ** 1.0  # end near base
    # last 30 days at 5m, continuing from the daily path, re-seeded per day so it moves slowly
    rng5 = np.random.default_rng(seed ^ (day * 2654435761 % (2**32)))
    n5 = 30 * 288
    t_end5 = int(now // 300) * 300
    t5 = t_end5 - np.arange(n5)[::-1] * 300
    c5, v5 = _path(rng5, n5, float(cd[-1]), vol5, 700)
    o5, h5, l5 = _ohlc(rng5, c5, float(cd[-1]), v5)
    b5 = Bars("5m", t5.astype(np.int64), o5, h5, l5, c5, np.abs(rng5.standard_normal(n5)) * 1000 + 500)
    td = (t5[0] // 86400 - np.arange(nd)[::-1] - 1) * 86400
    od, hd, ld = _ohlc(np.random.default_rng(seed + 1), cd, float(cd[0]), vd * math.sqrt(288))
    bd = Bars("1d", td.astype(np.int64), od, hd, ld, cd, np.full(nd, 1e6))
    b5d = resample(b5, "1d") if False else None
    out = {"5m": b5, "15m": resample(b5, "15m"), "1h": resample(b5, "1h"), "4h": resample(b5, "4h")}
    d5 = _resample_to(b5, 86400, "1d")
    bd_all = Bars("1d", np.concatenate((bd.t, d5.t)), np.concatenate((bd.o, d5.o)), np.concatenate((bd.h, d5.h)),
                  np.concatenate((bd.l, d5.l)), np.concatenate((bd.c, d5.c)), np.concatenate((bd.v, d5.v)))
    out["1d"] = bd_all
    out["1w"] = _resample_to(bd_all, 604800, "1w", offset=345600)  # weeks start Monday
    return out


def _resample_to(b: Bars, step: int, tf: str, offset: int = 0) -> Bars:
    g = ((b.t - offset) // step) * step + offset
    _, start = np.unique(g, return_index=True)
    return Bars(tf, g[start].astype(np.int64), b.o[start], np.maximum.reduceat(b.h, start),
                np.minimum.reduceat(b.l, start), b.c[np.r_[start[1:] - 1, b.n - 1]], np.add.reduceat(b.v, start))


# ----------------------------------------------------------------------------- hub
class DataHub:
    """Thread-safe cache of bars by (symbol, tf) with per-timeframe TTL."""

    def __init__(self, source: str = "yahoo", csv_dir: str | None = None):
        self.source = source
        self.csv_dir = csv_dir
        self._raw: dict[tuple[str, str], Bars] = {}
        self._stamp: dict[tuple[str, str], float] = {}
        self._err: dict[tuple[str, str], str] = {}
        self._pushed: dict[tuple[str, str], Bars] = {}
        self._lock = threading.Lock()
        self.errors = 0
        self.fetches = 0

    @property
    def demo(self) -> bool:
        return self.source == "demo"

    def stale(self, inst: Instrument, tf: str, now: float) -> bool:
        k = (inst.symbol, tf)
        return now - self._stamp.get(k, 0) > TTL[tf]

    def refresh(self, inst: Instrument, tf: str, now: float | None = None) -> bool:
        now = now or time.time()
        k = (inst.symbol, tf)
        try:
            if self.source == "demo":
                for t2, b in synth(inst, now).items():
                    with self._lock:
                        self._raw[(inst.symbol, t2)] = b
                        self._stamp[(inst.symbol, t2)] = now
                return True
            if self.source == "csv":
                path = os.path.join(self.csv_dir or ".", f"{inst.symbol}_{tf}.csv")
                b = load_csv(path, tf)
            elif self.source == "push":
                b = self._pushed.get(k)
                if b is None:
                    return False
            else:
                self.fetches += 1
                b = fetch_yahoo(inst, tf)
            b = b.slice(max(0, b.n - KEEP[tf]), b.n)
            with self._lock:
                self._raw[k] = b
                self._stamp[k] = now
                self._err.pop(k, None)
            return True
        except Exception as e:  # network hiccup, rate limit, delisted symbol
            self.errors += 1
            with self._lock:
                self._err[k] = f"{type(e).__name__}: {e}"
                self._stamp[k] = now - TTL[tf] * 0.6  # retry sooner than a normal refresh, but not in a hot loop
            return False

    def push(self, inst: Instrument, tf: str, bars: Bars):
        self._pushed[(inst.symbol, tf)] = bars
        self.refresh(inst, tf)

    def raw(self, inst: Instrument, tf: str) -> Bars | None:
        return self._raw.get((inst.symbol, tf))

    def closed(self, inst: Instrument, tf: str, now: float | None = None) -> Bars | None:
        b = self.raw(inst, tf)
        if b is None or b.n == 0:
            return None
        return drop_forming(b, now or time.time())

    def last_price(self, inst: Instrument) -> float | None:
        best = None
        for tf in ("5m", "15m", "1h", "1d"):
            b = self.raw(inst, tf)
            if b is not None and b.n and (best is None or b.t[-1] > best[0]):
                best = (b.t[-1], float(b.c[-1]))
        return best[1] if best else None

    def last_time(self, inst: Instrument) -> int | None:
        ts = [int(b.t[-1]) for tf in ("5m", "15m", "1h", "1d") if (b := self.raw(inst, tf)) is not None and b.n]
        return max(ts) if ts else None

    def change_pct(self, inst: Instrument) -> float | None:
        b = self.raw(inst, "1d")
        if b is None or b.n < 2:
            return None
        return float((b.c[-1] / b.c[-2] - 1) * 100)
