"""Causal indicators: the value at index i only ever depends on bars <= i."""

from __future__ import annotations

import numpy as np


def ema(x: np.ndarray, n: int) -> np.ndarray:
    out = np.empty(len(x), dtype=float)
    if len(x) == 0:
        return out
    a = 2.0 / (n + 1.0)
    prev = float(x[0])
    out[0] = prev
    for i in range(1, len(x)):
        prev = prev + a * (float(x[i]) - prev)
        out[i] = prev
    return out


def wilder(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    prev = float(np.nanmean(x[:n]))
    out[n - 1] = prev
    for i in range(n, len(x)):
        prev = (prev * (n - 1) + float(x[i])) / n
        out[i] = prev
    return out


def true_range(h, l, c):
    pc = np.concatenate(([c[0]], c[:-1]))
    return np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))


def atr(h, l, c, n: int = 14) -> np.ndarray:
    out = wilder(true_range(h, l, c), n)
    # warm-up: back-fill with the first valid value so early bars are usable
    valid = np.where(~np.isnan(out))[0]
    if len(valid):
        out[: valid[0]] = out[valid[0]]
    else:
        out[:] = np.mean(h - l) if len(h) else 0.0
    return out


def rsi(c: np.ndarray, n: int = 14) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    au = wilder(up, n)
    ad = wilder(dn, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = au / ad
        out = 100.0 - 100.0 / (1.0 + rs)
    out = np.where(ad == 0, 100.0, out)
    out[np.isnan(au)] = 50.0
    return out


def adx(h, l, c, n: int = 14) -> np.ndarray:
    up = np.diff(h, prepend=h[0])
    dn = -np.diff(l, prepend=l[0])
    plus = np.where((up > dn) & (up > 0), up, 0.0)
    minus = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = wilder(true_range(h, l, c), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100 * wilder(plus, n) / tr
        mdi = 100 * wilder(minus, n) / tr
        dx = 100 * np.abs(pdi - mdi) / (pdi + mdi)
    dx = np.nan_to_num(dx, nan=0.0)
    out = np.full(len(c), np.nan)
    if len(c) >= 2 * n:
        prev = float(np.mean(dx[n : 2 * n]))
        out[2 * n - 1] = prev
        for i in range(2 * n, len(c)):
            prev = (prev * (n - 1) + dx[i]) / n
            out[i] = prev
    out = np.where(np.isnan(out), 20.0, out)
    return out


def rolling_mean(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    cs = np.cumsum(np.insert(x, 0, 0.0))
    out[n - 1 :] = (cs[n:] - cs[:-n]) / n
    return out


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    w = np.lib.stride_tricks.sliding_window_view(x, n)
    out[n - 1 :] = w.std(axis=1)
    return out


def bollinger(c: np.ndarray, n: int = 20, k: float = 2.0):
    mid = rolling_mean(c, n)
    sd = rolling_std(c, n)
    return mid, mid + k * sd, mid - k * sd


def rolling_max(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(x, n).max(axis=1)
    return out


def rolling_min(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) < n:
        return out
    out[n - 1 :] = np.lib.stride_tricks.sliding_window_view(x, n).min(axis=1)
    return out
