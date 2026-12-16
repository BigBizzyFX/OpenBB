"""Adapter for a user-hosted MT5 bridge (for example a small FastAPI service on a VPS that
wraps the `MetaTrader5` Python package).

Expected contract (read-only, data only; never expose order placement):

    GET {MT5_BRIDGE_URL}/history?symbol=EURUSD&timeframe=H1&count=12000
    Header: X-API-Key: <MT5_BRIDGE_KEY>
    -> [{"time": 1700000000, "open": ..., "high": ..., "low": ..., "close": ..., "volume": ...}, ...]
       (time = bar open, UTC epoch seconds, ascending)
"""
from __future__ import annotations

import httpx
import pandas as pd


class MT5BridgeProvider:
    name = "mt5"

    def __init__(self, url: str, key: str | None = None, suffix: str = ""):
        self.url, self.key, self.suffix = url.rstrip("/"), key, suffix

    def history(self, symbol: str, yahoo: str) -> pd.DataFrame:
        headers = {"X-API-Key": self.key} if self.key else {}
        r = httpx.get(f"{self.url}/history", params={"symbol": symbol + self.suffix, "timeframe": "H1", "count": 12000}, headers=headers, timeout=20)
        r.raise_for_status()
        df = pd.DataFrame(r.json())
        if df.empty:
            raise RuntimeError(f"empty MT5 history for {symbol}")
        df.index = pd.to_datetime(df.pop("time"), unit="s", utc=True)
        if "volume" not in df:
            df["volume"] = 0.0
        return df[["open", "high", "low", "close", "volume"]].sort_index()
