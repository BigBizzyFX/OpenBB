"""Daily-timeframe strategies. Unlike the hourly engine, entries here are explicit rules (so the
live signal is exactly what was backtested); the 0-100 *quality* score only describes how well the
supporting conditions line up and is checked for usefulness in the report's calibration table.

* DonchianTrend (indices, stocks): close beyond the prior N-day channel in the direction of the long-term
  trend; exit on the opposite M-day channel or an ATR trailing stop.
* Rsi2Reversion (forex): short-term exhaustion (RSI(2) extreme) against a longer-term trend, exit on
  reversion to the 5-day average.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .. import indicators as ta
from .base import Component, Strategy, sgn


def prep_daily(df: pd.DataFrame) -> pd.DataFrame:
    f = df[["open", "high", "low", "close", "volume"]].copy()
    f["atr"] = ta.atr(f, 14)
    f["adx"] = ta.adx(f, 14)
    f["sma5"], f["sma50"], f["sma200"] = (ta.sma(f.close, n) for n in (5, 50, 200))
    f["rsi2"], f["rsi14"] = ta.rsi(f.close, 2), ta.rsi(f.close, 14)
    vol = f["volume"].replace(0, np.nan)
    f["relvol"] = vol / vol.rolling(20, min_periods=10).mean()
    for n in (10, 20, 55, 126):
        f[f"hi{n}"], f[f"lo{n}"] = ta.donchian(f, n)
    f["ret3"] = f.close / f.close.shift(3) - 1
    return f


class DailyStrategy(Strategy):
    timeframe = "1d"

    def rules(self, f: pd.DataFrame):
        raise NotImplementedError

    def exit_model(self) -> str:
        raise NotImplementedError


class DonchianTrend(DailyStrategy):
    key = "donchian_trend"
    title = "Daily trend breakout"
    description = (
        "Daily close beyond the prior N-day high (or low) in the direction of the long-term trend. The position is "
        "managed with an ATR trailing stop and an opposite-channel exit. Trend-following: it expects many small losses and "
        "occasional large winners."
    )

    def __init__(self, params: dict, asset_class: str = "index"):
        super().__init__(params)
        self.asset_class = asset_class
        n = int(params["n"])
        self.hi, self.lo = f"hi{n}", f"lo{n}"
        hi, lo = self.hi, self.lo

        self.components = [
            Component("Channel breakout", 30, lambda c, s: np.where(sgn(s, c["close"], np.where(s > 0, c[hi], c[lo])), 30.0, 0.0),
                      lambda c, s, i: f"Closed {'above' if s>0 else 'below'} the prior {n}-day {'high' if s>0 else 'low'} ({c[hi if s>0 else lo][i]:.6g})."),
            Component("Long-term trend", 15, lambda c, s: np.where(sgn(s, c["close"], c["sma200"]), 15.0, 0.0),
                      lambda c, s, i: f"Price is {'above' if s>0 else 'below'} its 200-day average."),
            Component("Trend structure", 10, lambda c, s: np.where(sgn(s, c["sma50"], c["sma200"]), 10.0, 0.0),
                      lambda c, s, i: f"50-day average is {'above' if s>0 else 'below'} the 200-day."),
            Component("Trend strength", 10, lambda c, s: np.where(c["adx"] >= 20, 10.0, 0.0),
                      lambda c, s, i: f"Daily ADX {c['adx'][i]:.0f} shows a trending market."),
            Component("Participation", 10, lambda c, s: np.where(c["relvol"] >= 1.3, 10.0, 0.0),
                      lambda c, s, i: f"Volume {c['relvol'][i]:.1f}x its 20-day average."),
            Component("Momentum", 10, lambda c, s: np.where((50 + s * (c["rsi14"] - 50) >= 55) & (50 + s * (c["rsi14"] - 50) <= 80), 10.0, 0.0),
                      lambda c, s, i: f"RSI {c['rsi14'][i]:.0f}: strong but not exhausted."),
        ]
        self.gates = []

    def rules(self, f):
        p = self.params
        up = (f.close > f[self.hi]).to_numpy().copy()
        dn = (f.close < f[self.lo]).to_numpy().copy()
        if p.get("filter_sma200"):
            up &= (f.close > f.sma200).to_numpy()
            dn &= (f.close < f.sma200).to_numpy()
        if p.get("long_only", True):
            dn[:] = False
        x = int(p["x"])
        return up, dn, (f.close < f[f"lo{x}"]).to_numpy(), (f.close > f[f"hi{x}"]).to_numpy()

    def exit_model(self) -> str:
        p = self.params
        return f"Backtest exit model: exit on a close beyond the prior {p['x']}-day channel, initial invalidation {p['stop_atr']} ATR away" + (f", {p['trail_atr']} ATR trailing stop." if p.get("trail_atr") else ".")


class Rsi2Reversion(DailyStrategy):
    key = "rsi2_reversion"
    title = "Daily exhaustion reversion"
    description = (
        "Looks for a sharp short-term exhaustion (RSI(2) extreme) against the prevailing 200-day trend and measures the bounce back "
        "to the 5-day average. Wins often but small; losers can be larger, so the invalidation is ATR-based."
    )

    def __init__(self, params: dict, asset_class: str = "forex"):
        super().__init__(params)
        self.asset_class = asset_class
        th = params["th"]
        self.components = [
            Component("Short-term exhaustion", 35, lambda c, s: np.where(s * (c["rsi2"] - 50) <= -(50 - th), 35.0, 0.0),
                      lambda c, s, i: f"RSI(2) at {c['rsi2'][i]:.0f}: stretched {'down' if s>0 else 'up'} in the short term."),
            Component("Long-term trend", 25, lambda c, s: np.where(sgn(s, c["close"], c["sma200"]), 25.0, 0.0),
                      lambda c, s, i: f"Price is {'above' if s>0 else 'below'} the 200-day average, so the stretch runs against the larger trend."),
            Component("Stretch from mean", 20, lambda c, s: np.where(s * (c["sma5"] - c["close"]) >= 0.75 * c["atr"], 20.0, 0.0),
                      lambda c, s, i: "Price is at least 0.75 ATR from its 5-day average."),
            Component("Three-day move", 10, lambda c, s: np.where(s * c["ret3"] < 0, 10.0, 0.0),
                      lambda c, s, i: f"Price has moved {'down' if s>0 else 'up'} over three sessions."),
            Component("Trend structure", 10, lambda c, s: np.where(sgn(s, c["sma50"], c["sma200"]), 10.0, 0.0),
                      lambda c, s, i: f"50-day average is {'above' if s>0 else 'below'} the 200-day."),
        ]
        self.gates = []

    def rules(self, f):
        th = self.params["th"]
        up = ((f.rsi2 < th) & (f.close > f.sma200)).to_numpy()
        dn = ((f.rsi2 > 100 - th) & (f.close < f.sma200)).to_numpy()
        return up, dn, (f.close > f.sma5).to_numpy(), (f.close < f.sma5).to_numpy()

    def exit_model(self) -> str:
        p = self.params
        return f"Backtest exit model: exit when price closes back through the 5-day average, invalidation {p['stop_atr']} ATR away, at most {p['max_hold']} sessions."


FAMILIES = {"donchian_trend": DonchianTrend, "rsi2_reversion": Rsi2Reversion}
