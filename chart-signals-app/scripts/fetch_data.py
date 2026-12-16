"""Download and cache hourly history for every catalogue instrument."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.data.service import MarketData
from app.markets import INSTRUMENTS

if __name__ == "__main__":
    md = MarketData()
    for inst in INSTRUMENTS:
        try:
            df, src = md.get(inst)
            print(f"{inst.symbol:6s} {inst.asset_class:6s} {src:12s} {len(df):6d} bars {df.index[0].date()} -> {df.index[-1].date()}")
        except Exception as e:
            print(inst.symbol, "FAILED", e)
