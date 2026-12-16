from __future__ import annotations

from typing import Protocol

import pandas as pd


class DataProvider(Protocol):
    name: str

    def history(self, symbol: str, yahoo: str) -> pd.DataFrame:
        """Return hourly OHLCV with a UTC DatetimeIndex (bar open time) and columns
        open, high, low, close, volume. Raise on failure."""
        ...
