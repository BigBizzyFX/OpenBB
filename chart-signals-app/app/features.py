"""Turns OHLCV data into the feature table the strategies score.

Three timeframes are combined without look-ahead: the entry timeframe (LTF, e.g. 1h)
is the row index; 4h (MTF) and 1d (HTF) features come only from *completed* higher
timeframe bars. Prefixes: none = LTF, m_ = MTF, h_ = HTF.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as ta

HTF_RULES = {"m": "4h", "h": "1D"}


def _base_features(df: pd.DataFrame, pivot_k: int = 3) -> pd.DataFrame:
    f = pd.DataFrame(index=df.index)
    c = df["close"]
    f["open"], f["high"], f["low"], f["close"] = df["open"], df["high"], df["low"], c
    f["ema9"] = ta.ema(c, 9)
    f["ema21"] = ta.ema(c, 21)
    f["ema50"] = ta.ema(c, 50)
    f["ema50_slope"] = (f["ema50"] - f["ema50"].shift(5)) / f["ema50"].shift(5)
    f["rsi"] = ta.rsi(c, 14)
    _, _, hist = ta.macd(c)
    f["macd_hist"] = hist
    f["macd_hist_prev"] = hist.shift(1)
    f["atr"] = ta.atr(df, 14)
    f["adx"] = ta.adx(df, 14)
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    f["clv"] = (c - df["low"]) / rng
    f["body"] = (c - df["open"]).abs() / rng
    vol = df["volume"].replace(0, np.nan) if "volume" in df else pd.Series(np.nan, index=df.index)
    f["relvol"] = vol / vol.rolling(20, min_periods=10).mean()
    f["atr_ratio"] = f["atr"] / f["atr"].rolling(100, min_periods=50).mean()
    for n in (24, 48):
        dh, dl = ta.donchian(df, n)
        f[f"don_hi{n}"], f[f"don_lo{n}"] = dh, dl
    f["min_low5"] = df["low"].rolling(5, min_periods=5).min()
    f["max_high5"] = df["high"].rolling(5, min_periods=5).max()
    f["prev_high"] = df["high"].shift(1)
    f["prev_low"] = df["low"].shift(1)
    piv = ta.confirmed_pivots(df, pivot_k)
    return f.join(piv)


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in df:
        agg["volume"] = "sum"
    out = df.resample(rule, label="left", closed="left").agg(agg)
    return out.dropna(subset=["open", "close"])


def build_multitf(ltf: pd.DataFrame, ltf_delta: pd.Timedelta = pd.Timedelta(hours=1)) -> pd.DataFrame:
    """Feature table indexed by LTF bar open time. Row i describes the market as of the
    *close* of LTF bar i; higher timeframe values come from bars completed by then."""
    base = _base_features(ltf)
    base["close_time"] = base.index + ltf_delta
    base.index.name = "time"
    base = base.reset_index()
    for prefix, rule in HTF_RULES.items():
        htf = resample_ohlcv(ltf, rule)
        hf = _base_features(htf, pivot_k=2)
        keep = ["close", "ema21", "ema50", "ema50_slope", "rsi", "macd_hist", "atr", "adx", "struct", "last_ph", "prev_ph", "last_pl", "prev_pl"]
        hf = hf[keep].add_prefix(f"{prefix}_")
        hf[f"{prefix}_avail"] = htf.index + pd.Timedelta(rule if rule != "1D" else "1D")
        hf = hf.reset_index(drop=True).sort_values(f"{prefix}_avail")
        base = pd.merge_asof(base.sort_values("close_time"), hf, left_on="close_time", right_on=f"{prefix}_avail", direction="backward")
    base = base.set_index("time").sort_index()
    _add_room(base)
    return base


def build_single(df: pd.DataFrame) -> pd.DataFrame:
    """Single-timeframe table (used for chart photos where only one timeframe is visible).
    Higher-timeframe columns are filled from the slow structure of the same series."""
    f = _base_features(df, pivot_k=3)
    for p in ("m", "h"):
        f[f"{p}_close"] = f["close"]
        f[f"{p}_ema21"] = f["ema21"]
        f[f"{p}_ema50"] = f["ema50"]
        f[f"{p}_ema50_slope"] = f["ema50_slope"]
        f[f"{p}_rsi"] = f["rsi"]
        f[f"{p}_macd_hist"] = f["macd_hist"]
        f[f"{p}_atr"] = f["atr"]
        f[f"{p}_adx"] = f["adx"]
        f[f"{p}_struct"] = f["struct"]
        for c in ("last_ph", "prev_ph", "last_pl", "prev_pl"):
            f[f"{p}_{c}"] = f[c]
    _add_room(f)
    return f


def _add_room(f: pd.DataFrame) -> None:
    """Distance (in ATR) from price to the nearest confirmed swing resistance above and
    support below, using 4h and daily swing points."""
    close = f["close"].to_numpy()
    cand_hi = np.column_stack([f[c].to_numpy() for c in ("m_last_ph", "m_prev_ph", "h_last_ph", "h_prev_ph") if c in f])
    cand_lo = np.column_stack([f[c].to_numpy() for c in ("m_last_pl", "m_prev_pl", "h_last_pl", "h_prev_pl") if c in f])
    above = np.where(cand_hi > close[:, None], cand_hi, np.inf).min(axis=1)
    below = np.where(cand_lo < close[:, None], cand_lo, -np.inf).max(axis=1)
    atr = f["atr"].to_numpy()
    f["res_level"] = np.where(np.isfinite(above), above, np.nan)
    f["sup_level"] = np.where(np.isfinite(below), below, np.nan)
    f["room_up_atr"] = np.where(np.isfinite(above), (above - close) / atr, np.inf)
    f["room_dn_atr"] = np.where(np.isfinite(below), (close - below) / atr, np.inf)
