from __future__ import annotations

import pandas as pd


class YahooProvider:
    """Free delayed market data via yfinance (hourly bars, up to ~730 days)."""

    name = "yahoo"

    def history(self, symbol: str, yahoo: str) -> pd.DataFrame:
        import yfinance as yf

        raw = yf.download(yahoo, interval="1h", period="730d", progress=False, auto_adjust=False, threads=False)
        if raw is None or raw.empty:
            raise RuntimeError(f"no data for {yahoo}")
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)
        df = raw.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["open", "close"])
        df.index = pd.DatetimeIndex(df.index)
        df.index = df.index.tz_localize("UTC") if df.index.tz is None else df.index.tz_convert("UTC")
        df = df[~df.index.duplicated()].sort_index()
        return df[(df["high"] >= df["low"])]


def daily_history(yahoo: str) -> pd.DataFrame:
    import yfinance as yf

    raw = yf.download(yahoo, interval="1d", period="max", progress=False, auto_adjust=True, threads=False)
    if raw is None or raw.empty:
        raise RuntimeError(f"no daily data for {yahoo}")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    df = raw.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    idx = pd.DatetimeIndex(df.index)
    df.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df = df[~df.index.duplicated()].sort_index()
    return df[(df.close > 0) & (df.high >= df.low)]
