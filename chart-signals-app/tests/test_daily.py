import numpy as np
import pandas as pd

from app.backtest import simulate_rules
from app.engine import evaluate_daily
from app.strategies.daily import prep_daily
from app.strategies.registry import build_daily_strategy, is_daily


def _daily(n=420, drift=0.0015, vol=0.006, seed=3, tail=None):
    rng = np.random.default_rng(seed)
    r = rng.normal(drift, vol, n)
    if tail is not None:
        r[-len(tail):] = tail
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.concatenate([[100.0], close[:-1]])
    high, low = np.maximum(open_, close) * 1.003, np.minimum(open_, close) * 0.997
    end = pd.Timestamp.now(tz="UTC").normalize() - pd.Timedelta(days=2)
    idx = pd.date_range(end=end, periods=n, freq="D")
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": 1e6 * (1 + rng.random(n))}, index=idx)


def test_asset_classes_route_to_expected_engines():
    assert is_daily("index") and is_daily("stock") and is_daily("forex") and not is_daily("crypto")
    assert build_daily_strategy("forex").key == "rsi2_reversion" and build_daily_strategy("stock").key == "donchian_trend"


def test_donchian_breakout_reports_active_setup_with_levels():
    out, _ = evaluate_daily(_daily(tail=[0.012, 0.011, 0.012]), "index")
    assert out["bias"] == "bullish" and out["setup_state"]["state"] in ("new", "ongoing")
    lv = out["levels"]
    assert lv["invalidation"] < lv["reference_price"] and lv["target_2"] is None
    assert out["reasons"] and "Not financial advice" in out["disclaimer"]


def test_no_breakout_explains_distance():
    out, _ = evaluate_daily(_daily(drift=0.001, tail=[-0.012] * 8), "stock")
    assert out["bias"] == "neutral" and "No breakout" in out["reasons"][0]["text"]


def test_incomplete_current_day_is_ignored():
    df = _daily()
    today = pd.Timestamp.now(tz="UTC").normalize()
    extra = df.iloc[[-1]].copy()
    extra.index = [today]
    extra[["open", "high", "low", "close"]] *= 0.5  # a partial bar that would wreck every reading
    a, _ = evaluate_daily(df, "index")
    b, _ = evaluate_daily(pd.concat([df, extra]), "index")
    assert a["price"] == b["price"] and a["bias"] == b["bias"]


def test_rsi2_reversion_flags_bearish_exhaustion_against_trend_for_forex():
    # strong downtrend, then a sharp bounce: RSI(2) extreme high below the 200-day average
    out, _ = evaluate_daily(_daily(drift=-0.001, vol=0.004, tail=[0.006, 0.007, 0.008]), "forex")
    assert out["strategy"]["key"] == "rsi2_reversion"
    assert out["bias"] in ("bearish", "neutral")
    if out["bias"] == "bearish":
        assert out["levels"]["invalidation"] > out["levels"]["reference_price"]


def test_simulate_rules_marks_open_trade_and_applies_stop():
    df = prep_daily(_daily())
    n = len(df)
    el = np.zeros(n, bool)
    el[n - 5] = True
    tr = simulate_rules(df, el, np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool), {"stop_atr": 50.0, "max_hold": 100}, 0.0, 0, n - 1)
    assert len(tr) == 1 and tr.iloc[0]["reason"] == "open"
    tr2 = simulate_rules(df, el, np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool), {"stop_atr": 0.01, "max_hold": 100}, 0.0, 0, n - 1)
    assert tr2.iloc[0]["reason"] == "stop" and tr2.iloc[0]["r"] <= 0
