"""Crypto momentum-breakout strategy. Crypto trades 24/7 with fat-tailed, trend-and-burst
behaviour, so we look for range expansion confirmed by volume rather than shallow pullbacks."""
from __future__ import annotations

import numpy as np

from .base import Component, Gate, Strategy, sgn


class CryptoBreakout(Strategy):
    key = "crypto_breakout"
    asset_class = "crypto"
    title = "Momentum breakout"
    description = (
        "Built for 24/7, high-volatility markets: aligned daily and 4h trend, then a close beyond the prior range "
        "with volatility expansion and volume surge. Skips exhausted moves (extreme RSI or extension) and uses wider ATR levels."
    )

    def __init__(self, params: dict):
        super().__init__(params)
        p = params
        n = int(p.get("channel", 24))
        hi_key, lo_key = f"don_hi{n}", f"don_lo{n}"

        def htf(c, s):
            full = sgn(s, c["h_close"], c["h_ema50"]) & sgn(s, c["h_ema21"], c["h_ema50"])
            return np.where(full, 20.0, np.where(sgn(s, c["h_close"], c["h_ema50"]), 8.0, 0.0))

        def mtf(c, s):
            return np.where(sgn(s, c["m_close"], c["m_ema21"]) & sgn(s, c["m_ema21"], c["m_ema50"]) & (s * c["m_macd_hist"] > 0), 20.0, 0.0)

        def brk(c, s):
            ref = np.where(s > 0, c[hi_key], c[lo_key])
            return np.where(sgn(s, c["close"], ref), 30.0, 0.0)

        def expansion(c, s):
            return np.where(c["atr_ratio"] >= p.get("atr_ratio_min", 1.05), 10.0, 0.0)

        def volume(c, s):
            rv = c["relvol"]
            return np.where(rv >= p.get("relvol_hi", 1.5), 15.0, np.where(rv >= 1.2, 8.0, 0.0))

        def rsi_pts(c, s):
            r = 50 + s * (c["rsi"] - 50)
            return np.where((r >= 55) & (r <= 80), 10.0, 0.0)

        def candle(c, s):
            cl = 0.5 + s * (c["clv"] - 0.5)
            return np.where((c["body"] >= 0.5) & (cl >= 0.7), 5.0, 0.0)

        self.components = [
            Component("Daily trend", 20, htf, lambda c, s, i: f"Daily trend {'up' if s>0 else 'down'}: price and 21 EMA {'above' if s>0 else 'below'} the 50 EMA."),
            Component("4h trend", 20, mtf, lambda c, s, i: f"4h trend aligned: price > 21 EMA > 50 EMA with positive MACD histogram." if s > 0 else "4h trend aligned: price < 21 EMA < 50 EMA with negative MACD histogram."),
            Component("Range breakout", 30, brk, lambda c, s, i: f"Closed {'above' if s>0 else 'below'} the prior {n}-bar {'high' if s>0 else 'low'} ({c[hi_key if s>0 else lo_key][i]:.6g})."),
            Component("Volatility expansion", 10, expansion, lambda c, s, i: f"ATR is {c['atr_ratio'][i]:.2f}x its 100-bar average: range is expanding."),
            Component("Volume surge", 15, volume, lambda c, s, i: f"Volume {c['relvol'][i]:.1f}x its 20-bar average confirms the move."),
            Component("RSI momentum", 10, rsi_pts, lambda c, s, i: f"RSI {c['rsi'][i]:.0f} shows strong but not exhausted momentum."),
            Component("Candle quality", 5, candle, lambda c, s, i: "Full-bodied candle closing near its extreme."),
        ]
        self.gates = [
            Gate("Daily trend", lambda c, s: sgn(s, c["h_close"], c["h_ema50"]), "Daily trend opposes this direction."),
            Gate("4h trend", lambda c, s: sgn(s, c["m_close"], c["m_ema50"]), "4h trend opposes this direction."),
            Gate("Not exhausted", lambda c, s: (50 + s * (c["rsi"] - 50)) <= p.get("rsi_max", 85), "RSI is at an extreme: move may be exhausted."),
            Gate("Not overextended", lambda c, s: s * (c["close"] - c["ema21"]) <= p.get("max_ext_atr", 3.0) * c["atr"], "Price is stretched too far from its 21 EMA."),
        ]
