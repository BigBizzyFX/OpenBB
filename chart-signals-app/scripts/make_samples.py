"""Generate the sample chart images used by the Chart Lab demo buttons.

Windows are picked from cached real hourly data (run scripts/fetch_data.py first) where the photo
pipeline finds a qualifying setup, so the demo shows a populated result. Falls back to synthetic data."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from chartgen import make_ohlc, render  # noqa: E402

from app.data.service import MarketData  # noqa: E402
from app.engine import analyze_series  # noqa: E402
from app.markets import BY_SYMBOL  # noqa: E402

out = ROOT / "app" / "static" / "samples"
out.mkdir(parents=True, exist_ok=True)
N = 100


def via_photo(w, ac, theme, kind, title, ema):
    from app.vision.chart_reader import load_image, read_chart

    o, h, l, c = (w[k].to_numpy() for k in ("open", "high", "low", "close"))
    png, _ = render((o, h, l, c), theme=theme, kind=kind, title=title, ema=ema)
    return analyze_series(read_chart(load_image(png)).to_frame(), ac)


def find_window(symbol, ac, want, style, rule="4h"):
    md = MarketData()
    df, _ = md.get(BY_SYMBOL[symbol])
    df = df.resample(rule).agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["open"])
    for end in range(len(df), N + 200, -7):
        w = df.iloc[end - N : end]
        w2 = w.copy()
        w2["volume"] = float("nan")
        res = analyze_series(w2, ac)
        if res["bias"] == want and (res.get("confidence") or 0) >= 50:
            photo = via_photo(w, ac, *style)
            if photo["bias"] == want:
                return w, photo
    return None, None


specs = [
    ("btc_dark.png", "BTC", "crypto", "bearish", "dark", "candles", "BTCUSD  4H", True),
    ("eurusd_light.png", "EURUSD", "forex", "bullish", "light", "candles", "EURUSD  4H", False),
    ("spx_line.png", "SPX", "index", "bullish", "dark", "line", "SPX  4H", False),
]
for name, sym, ac, want, theme, kind, title, ema in specs:
    try:
        w, res = find_window(sym, ac, want, (theme, kind, title, ema))
    except Exception as e:
        w = None
    if w is None:
        o, h, l, c = make_ohlc(N, 100.0, 0.002, 0.006, seed=7)
        print("fallback synthetic for", name)
    else:
        o, h, l, c = (w[k].to_numpy() for k in ("open", "high", "low", "close"))
        print(name, "window", w.index[0], "->", w.index[-1], res["label"], res["confidence"])
    png, _ = render((o, h, l, c), theme=theme, kind=kind, title=title, ema=ema)
    (out / name).write_bytes(png)
