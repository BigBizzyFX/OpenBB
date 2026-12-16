import numpy as np
import pandas as pd

from app import disclaimer
from app.backtest import metrics, simulate
from app.data.synthetic import SyntheticProvider
from app.engine import analyze_instrument
from app.features import build_multitf
from app.markets import BY_SYMBOL, INSTRUMENTS
from app.strategies.registry import build_strategy


def _df(sym="EURUSD"):
    return SyntheticProvider(days=300).history(sym, BY_SYMBOL[sym].yahoo)


def test_features_have_no_lookahead():
    df = _df()
    full = build_multitf(df)
    cut = 6000
    part = build_multitf(df.iloc[:cut])
    cols = ["ema21", "rsi", "atr", "m_ema50", "h_ema50", "m_struct", "h_close", "room_up_atr"]
    a = full.iloc[: cut - 30][cols].to_numpy(dtype=float)
    b = part.iloc[: cut - 30][cols].to_numpy(dtype=float)
    assert np.allclose(a, b, equal_nan=True)


def test_every_asset_class_produces_a_payload_with_disclaimer():
    for ac in ("forex", "index", "stock", "crypto"):
        inst = next(i for i in INSTRUMENTS if i.asset_class == ac)
        out = analyze_instrument(inst, _df(inst.symbol), "synthetic")
        assert out["disclaimer"] == disclaimer.SHORT
        assert out["bias"] in ("bullish", "bearish", "neutral")
        assert out["strategy"]["key"] == ("crypto_breakout" if ac == "crypto" else "trend_pullback")


def test_signal_language_is_not_advisory():
    banned = ("you should", "buy now", "sell now", "we recommend", "go long", "go short")
    for inst in INSTRUMENTS[:6] + INSTRUMENTS[-6:]:
        out = analyze_instrument(inst, _df(inst.symbol), "synthetic")
        blob = str(out).lower()
        assert not any(b in blob for b in banned)


def test_active_signal_has_levels_ordered_correctly():
    for inst in INSTRUMENTS:
        out = analyze_instrument(inst, _df(inst.symbol) if inst.symbol in ("EURUSD", "BTC", "SPX", "AAPL") else _df("EURUSD"), "synthetic")
        lv = out.get("levels")
        if not lv:
            continue
        if out["bias"] == "bullish":
            assert lv["invalidation"] < lv["reference_price"] < lv["target_1"] < lv["target_2"]
        else:
            assert lv["invalidation"] > lv["reference_price"] > lv["target_1"] > lv["target_2"]
        assert out["reasons"] and out["confidence"] is not None


def test_backtest_is_conservative_on_ambiguous_bar():
    # a bar that spans both stop and target must resolve as a loss
    idx = pd.date_range("2024-01-01", periods=300, freq="h", tz="UTC")
    f = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.0, "atr": 1.0}, index=idx)
    f.loc[idx[150], ["high", "low"]] = [104.0, 96.0]
    ls = np.zeros(len(f))
    ls[149] = 90
    tr = simulate(f, ls, np.zeros(len(f)), {"min_score": 50, "stop_atr": 1.0, "rr": 2.0, "max_hold": 20}, 0.0)
    assert len(tr) == 1 and tr.iloc[0]["reason"] == "stop" and tr.iloc[0]["r"] <= -0.99


def test_metrics_basic():
    m = metrics(np.array([2.0, -1.0, -1.0, 2.0]))
    assert m["trades"] == 4 and m["win_rate"] == 0.5 and m["avg_r"] == 0.5 and m["profit_factor"] == 2.0


def test_crypto_and_forex_use_different_parameters():
    a, b = build_strategy("crypto"), build_strategy("forex")
    assert a.key != b.key and a.params != b.params
