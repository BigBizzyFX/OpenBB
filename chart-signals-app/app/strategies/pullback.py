"""Trend-pullback strategy for forex, indices and stocks: trade with the higher-timeframe
trend after a controlled retracement to value, once price shows a resumption trigger."""
from __future__ import annotations

import numpy as np

from .base import Component, Gate, Strategy, sgn


def _rs(c, s):  # RSI mirrored so one set of thresholds serves both sides
    return 50 + s * (c["rsi"] - 50)


def _clv(c, s):
    return 0.5 + s * (c["clv"] - 0.5)


class TrendPullback(Strategy):
    key = "trend_pullback"
    title = "Trend pullback"
    description = (
        "Higher-timeframe trend filter (daily + 4h), then waits for a pullback into the 21 EMA value zone with "
        "RSI reset and a resumption candle. Levels are ATR-based and checked against nearby swing support/resistance."
    )

    def __init__(self, params: dict, asset_class: str = "forex"):
        super().__init__(params)
        self.asset_class = asset_class
        p = params
        vol_w = p.get("volume_weight", 0.0 if asset_class == "forex" else 5.0)
        sess_w = 5.0 if asset_class == "forex" else 0.0

        def htf(c, s):
            full = sgn(s, c["h_close"], c["h_ema50"]) & sgn(s, c["h_ema21"], c["h_ema50"]) & (s * c["h_ema50_slope"] > 0)
            return np.where(full, 25.0, np.where(sgn(s, c["h_close"], c["h_ema50"]), 10.0, 0.0))

        def mtf(c, s):
            return np.where(sgn(s, c["m_ema21"], c["m_ema50"]) & sgn(s, c["m_close"], c["m_ema50"]), 20.0, 0.0)

        def mtf_mom(c, s):
            return np.where(s * c["m_macd_hist"] > 0, 5.0, 0.0)

        def structure(c, s):
            return np.where(s * c["h_struct"] > 0, 5.0, 0.0) + np.where(s * c["m_struct"] > 0, 5.0, 0.0)

        def pullback(c, s):
            extreme = np.where(s > 0, c["min_low5"], c["max_high5"])
            touched = s * (c["ema21"] - extreme) + p.get("touch_atr", 0.25) * c["atr"] >= 0
            held = sgn(s, c["close"], c["ema21"])
            in_zone = sgn(s, c["close"], c["ema50"]) & ~held
            return np.where(touched & held, 20.0, np.where(in_zone, 10.0, 0.0))

        def rsi_pts(c, s):
            r = _rs(c, s)
            return np.where((r >= p.get("rsi_lo", 40)) & (r <= p.get("rsi_hi", 60)), 10.0, np.where((r > 60) & (r <= 70), 4.0, 0.0))

        def trigger(c, s):
            ref = np.where(s > 0, c["prev_high"], c["prev_low"])
            brk = sgn(s, c["close"], ref)
            cl = _clv(c, s)
            return np.where(brk & (cl > 0.6), 15.0, np.where(cl > 0.7, 8.0, 0.0))

        def turn(c, s):
            return np.where(s * (c["macd_hist"] - c["macd_hist_prev"]) > 0, 5.0, 0.0)

        def adx(c, s):
            return np.where(c["m_adx"] >= p.get("adx_min", 20), 5.0, 0.0)

        def vol(c, s):
            return np.where(c["relvol"] >= 1.2, vol_w, 0.0)

        def sess(c, s):
            return np.where((c["hour"] >= 7) & (c["hour"] <= 20), sess_w, 0.0)

        self.components = [
            Component("Daily trend", 25, htf, lambda c, s, i: f"Daily trend is {'up' if s>0 else 'down'}: price {'above' if s>0 else 'below'} the 50 EMA with the 21 EMA {'above' if s>0 else 'below'} it and a {'rising' if s>0 else 'falling'} slope."),
            Component("4h trend", 20, mtf, lambda c, s, i: f"4h structure agrees: 21 EMA {'above' if s>0 else 'below'} 50 EMA and price on the same side."),
            Component("4h momentum", 5, mtf_mom, lambda c, s, i: f"4h MACD histogram is {'positive' if s>0 else 'negative'}."),
            Component("Swing structure", 10, structure, lambda c, s, i: f"Swing structure shows {'higher highs / higher lows' if s>0 else 'lower highs / lower lows'} on the higher timeframes."),
            Component("Pullback to value", 20, pullback, lambda c, s, i: f"Price retraced into the 21 EMA zone (within {p.get('touch_atr',0.25)} ATR) and {'reclaimed' if s>0 else 'rejected'} it."),
            Component("RSI reset", 10, rsi_pts, lambda c, s, i: f"RSI {c['rsi'][i]:.0f} cooled off without breaking trend ({'bullish' if s>0 else 'bearish'} reset zone)."),
            Component("Resumption candle", 15, trigger, lambda c, s, i: f"Candle closed {'near its high' if s>0 else 'near its low'} and {'above the prior high' if s>0 else 'below the prior low'}, showing the move resuming."),
            Component("Momentum turn", 5, turn, lambda c, s, i: "MACD histogram is turning in the setup direction."),
            Component("Trend strength", 5, adx, lambda c, s, i: f"4h ADX {c['m_adx'][i]:.0f} indicates a trending market."),
            Component("Volume", max(vol_w, 0.0001), vol, lambda c, s, i: f"Relative volume {c['relvol'][i]:.1f}x supports participation."),
            Component("Session", max(sess_w, 0.0001), sess, lambda c, s, i: "London/New York hours: deeper liquidity."),
        ]
        stop = p["stop_atr"]
        min_room = p.get("min_room_r", 1.0)
        self.gates = [
            Gate("Daily trend", lambda c, s: sgn(s, c["h_close"], c["h_ema50"]), "Daily trend opposes this direction."),
            Gate("4h trend", lambda c, s: sgn(s, c["m_close"], c["m_ema50"]), "4h trend opposes this direction."),
            Gate("Room to run", lambda c, s: np.where(s > 0, c["room_up_atr"], c["room_dn_atr"]) / stop >= min_room, "Nearest swing level is too close to leave a workable reward."),
            Gate("Not overextended", lambda c, s: s * (c["close"] - c["ema21"]) <= p.get("max_ext_atr", 2.5) * c["atr"], "Price is stretched too far from its 21 EMA."),
        ]
