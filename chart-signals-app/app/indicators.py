"""Vectorised technical indicators (pandas/numpy). All functions are causal: the
value at bar t only uses data up to and including bar t."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(dn != 0, 100.0).where(up.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus = np.where((up > dn) & (up > 0), up, 0.0)
    minus = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    pdi = 100 * pd.Series(plus, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    mdi = 100 * pd.Series(minus, index=df.index).ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / tr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def confirmed_pivots(df: pd.DataFrame, k: int = 3) -> pd.DataFrame:
    """Swing highs/lows with k bars each side. A pivot at bar j is only *known* at
    bar j+k, so values are shifted by k to stay causal. Returns the last two confirmed
    pivot highs/lows, available at every bar."""
    hi, lo = df["high"], df["low"]
    w = 2 * k + 1
    ph = hi.where(hi == hi.rolling(w, center=True, min_periods=w).max()).shift(k)
    pl = lo.where(lo == lo.rolling(w, center=True, min_periods=w).min()).shift(k)

    def last_two(s: pd.Series):
        valid = s.dropna()
        last = s.ffill()
        prev = valid.shift(1).reindex(s.index).ffill()
        return last, prev

    lph, pph = last_two(ph)
    lpl, ppl = last_two(pl)
    struct = pd.Series(0, index=df.index, dtype=float)
    struct[(lph > pph) & (lpl > ppl)] = 1.0
    struct[(lph < pph) & (lpl < ppl)] = -1.0
    struct[lph.isna() | pph.isna() | lpl.isna() | ppl.isna()] = np.nan
    return pd.DataFrame({"last_ph": lph, "prev_ph": pph, "last_pl": lpl, "prev_pl": ppl, "struct": struct})


def donchian(df: pd.DataFrame, n: int):
    """Prior-n-bar channel, excluding the current bar (so a breakout is detectable)."""
    return df["high"].rolling(n, min_periods=n).max().shift(1), df["low"].rolling(n, min_periods=n).min().shift(1)
