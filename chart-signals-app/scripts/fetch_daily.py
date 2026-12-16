"""Cache long daily history (for strategy research and the daily-timeframe strategies)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pandas as pd
import yfinance as yf

from app.config import get_settings
from app.markets import INSTRUMENTS

d = get_settings().cache_dir / "daily"
d.mkdir(parents=True, exist_ok=True)
for i in INSTRUMENTS:
    raw = yf.download(i.yahoo, interval="1d", period="max", progress=False, auto_adjust=True, threads=False)
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = raw.columns.get_level_values(0)
    df = raw.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].dropna(subset=["close"])
    df.index = pd.DatetimeIndex(df.index).tz_localize("UTC") if df.index.tz is None else df.index
    df.to_csv(d / f"{i.symbol}_1d.csv")
    print(f"{i.symbol:6s} {len(df):6d} {df.index[0].date()} -> {df.index[-1].date()}")
