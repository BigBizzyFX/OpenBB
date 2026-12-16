"""Offline demo data: a regime-switching random walk with realistic-looking volatility
clustering. It exists only so the app runs with no network. Backtests on it are meaningless
and the UI labels it clearly."""
from __future__ import annotations

import zlib

import numpy as np
import pandas as pd

BASE_PRICE = {"EURUSD": 1.08, "GBPUSD": 1.27, "USDJPY": 150.0, "BTC": 60000.0, "ETH": 3000.0, "SPX": 5000.0, "NDX": 17500.0}


class SyntheticProvider:
    name = "synthetic"

    def __init__(self, days: int = 400):
        self.days = days

    def history(self, symbol: str, yahoo: str) -> pd.DataFrame:
        rng = np.random.default_rng(zlib.crc32(symbol.encode()))
        n = self.days * 24
        end = pd.Timestamp.now(tz="UTC").floor("h")
        idx = pd.date_range(end=end, periods=n, freq="h")
        crypto = yahoo.endswith("-USD")
        base_vol = 0.0035 if crypto else 0.0009
        regime = np.zeros(n)
        i = 0
        while i < n:
            length = int(rng.integers(80, 500))
            regime[i : i + length] = rng.normal(0, base_vol * 0.35)
            i += length
        vol = base_vol * np.exp(np.cumsum(rng.normal(0, 0.02, n)) * 0.3)
        vol = np.clip(vol, base_vol * 0.4, base_vol * 3)
        ret = regime + rng.normal(0, 1, n) * vol
        start = BASE_PRICE.get(symbol, float(rng.uniform(20, 400)))
        close = start * np.exp(np.cumsum(ret))
        open_ = np.concatenate([[start], close[:-1]])
        spread = np.abs(rng.normal(0, 1, n)) * vol * 0.6
        high = np.maximum(open_, close) * (1 + spread)
        low = np.minimum(open_, close) * (1 - spread)
        volume = (1000 * np.exp(rng.normal(0, 0.5, n)) * (1 + 40 * np.abs(ret) / vol.clip(1e-9))).round()
        return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume}, index=idx)
