"""Signal engine: runs the per-asset-class strategy on a feature table and produces an
explainable, non-advisory signal payload."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import disclaimer, evidence
from .features import build_multitf, build_single
from .markets import Instrument
from .backtest import simulate_rules
from .markets import COST_BPS
from .strategies.daily import prep_daily
from .strategies.registry import build_daily_strategy, build_strategy, is_daily, load_params

TF_LABEL = {"h": "1D", "m": "4H", "l": "1H"}


def _trend(close, e21, e50) -> str:
    if np.isnan(e50) or np.isnan(e21):
        return "n/a"
    if close > e50 and e21 > e50:
        return "up"
    if close < e50 and e21 < e50:
        return "down"
    return "mixed"


def band(conf: float, verdict: str) -> str:
    """'High' is reserved for asset classes with positive out-of-sample evidence."""
    if conf >= 75 and verdict == "positive_evidence":
        return "High"
    return "Moderate" if conf >= 60 else "Low"


def _fmt(x: float) -> float:
    if x is None or not np.isfinite(x):
        return None
    mag = abs(x)
    return round(float(x), 2 if mag >= 100 else 4 if mag >= 1 else 6)


def evaluate_features(f: pd.DataFrame, asset_class: str, *, single_tf: bool = False, params: dict | None = None) -> dict:
    """Evaluate the most recent completed bar of `f`."""
    strategy = build_strategy(asset_class, params)
    sc = strategy.score(f)
    i = len(f) - 1
    ls, ss = float(sc.long_score[i]), float(sc.short_score[i])
    p = strategy.params
    min_score = p["min_score"]
    sign = 1 if ls >= ss else -1
    best = max(ls, ss)
    row = f.iloc[i]
    ev = evidence.for_class(asset_class, intraday=single_tf)
    active = best >= min_score
    price = float(row["close"])
    atr = float(row["atr"]) if np.isfinite(row["atr"]) else float("nan")

    trends = {
        "1D": _trend(row["h_close"], row["h_ema21"], row["h_ema50"]),
        "4H": _trend(row["m_close"], row["m_ema21"], row["m_ema50"]),
        "1H": _trend(row["close"], row["ema21"], row["ema50"]),
    }
    if single_tf:
        trends = {"Chart": trends["1H"]}
    want = "up" if sign > 0 else "down"
    aligned = sum(1 for v in trends.values() if v == want)

    out = {
        "bias": "neutral",
        "label": "No qualifying setup",
        "strategy": {"key": strategy.key, "title": strategy.title, "description": strategy.description},
        "score_bullish": round(ls, 1),
        "score_bearish": round(ss, 1),
        "threshold": min_score,
        "price": _fmt(price),
        "atr": _fmt(atr),
        "timeframes": trends,
        "confluence": {"aligned": aligned if active else 0, "of": len(trends)},
        "evidence": ev,
        "disclaimer": disclaimer.SHORT,
        "disclaimer_long": disclaimer.LONG,
    }
    if not active:
        lean = "bullish" if ls >= ss else "bearish"
        blockers = sc.blockers(i, sign)
        reasons = []
        if best <= 0 and p.get("short_penalty", 0) >= 100 and ls <= 0:
            reasons.append("Bearish setups are switched off for this asset class (backtests showed no usable edge on the short side).")
        elif blockers:
            reasons.append("Not qualifying: " + " ".join(blockers[:3]))
        else:
            reasons.append(f"Conditions are only partially aligned (quality {best:.0f} vs {min_score} needed).")
        out.update(lean=lean, confidence=None, confidence_band=None, quality=int(round(best)), reasons=[{"factor": "Status", "weight": 0, "text": t} for t in reasons])
        return out

    stop_atr, rr = p["stop_atr"], p["rr"]
    risk = stop_atr * atr
    t1 = price + sign * 2 * risk
    t2 = price + sign * max(3.0, min(rr, 6.0)) * risk
    conf = int(round(min(best, ev["confidence_cap"])))
    exit_model = (
        f"Backtest exit model: initial invalidation {stop_atr} ATR away, then a {p['trail_atr']} ATR trailing stop." if p.get("trail_atr")
        else f"Backtest exit model: invalidation {stop_atr} ATR away, fixed target at {rr}R."
    )
    out.update(
        bias="bullish" if sign > 0 else "bearish",
        label="Bullish setup" if sign > 0 else "Bearish setup",
        confidence=conf,
        confidence_band=band(conf, ev["verdict"]),
        raw_quality=int(round(best)),
        reasons=sc.reasons(i, sign),
        levels={
            "reference_price": _fmt(price),
            "invalidation": _fmt(price - sign * risk),
            "target_1": _fmt(t1),
            "target_2": _fmt(t2),
            "risk_reward_t1": 2.0,
            "risk_reward_t2": round(max(3.0, min(rr, 6.0)), 1),
            "risk_distance": _fmt(risk),
            "nearest_resistance": _fmt(float(row["res_level"])) if np.isfinite(row["res_level"]) else None,
            "nearest_support": _fmt(float(row["sup_level"])) if np.isfinite(row["sup_level"]) else None,
            "exit_model": exit_model,
        },
    )
    return out


def _daily_trend(row) -> str:
    c, s50, s200 = row["close"], row["sma50"], row["sma200"]
    if np.isnan(s50) or np.isnan(s200):
        return "n/a"
    return "up" if c > s50 > s200 else "down" if c < s50 < s200 else "mixed"


def _weekly_trend(daily: pd.DataFrame) -> str:
    w = daily["close"].resample("W").last().dropna()
    if len(w) < 35:
        return "n/a"
    e10, e30 = w.ewm(span=10, adjust=False).mean().iloc[-1], w.ewm(span=30, adjust=False).mean().iloc[-1]
    return "up" if w.iloc[-1] > e10 > e30 else "down" if w.iloc[-1] < e10 < e30 else "mixed"


def evaluate_daily(daily: pd.DataFrame, asset_class: str, hourly_trend: str | None = None) -> tuple[dict, pd.DataFrame]:
    """Live reading for the daily-timeframe strategies. A setup is 'active' when a backtest position
    opened by the strategy's own entry rule would still be open on the last completed daily bar."""
    st = build_daily_strategy(asset_class)
    p = st.params
    today = pd.Timestamp.now(tz="UTC").normalize()
    daily = daily[daily.index < today]
    f = prep_daily(daily)
    n = len(f)
    el, es, xl, xs = st.rules(f)
    sc = st.score(f)
    ev = evidence.for_class(asset_class)
    last = f.iloc[-1]
    start = max(0, n - 400)
    trades = simulate_rules(f, el, es, xl, xs, p, 0.0, start, n - 1)
    active = None
    if len(trades) and trades.iloc[-1]["reason"] == "open":
        t = trades.iloc[-1]
        sig_i = f.index.get_loc(t["time"])
        active = (int(t["side"]), sig_i, "ongoing")
    elif el[-1] or es[-1]:
        active = (1 if el[-1] else -1, n - 1, "new")

    trends = {"1W": _weekly_trend(f), "1D": _daily_trend(last)}
    if hourly_trend:
        trends["4H"] = hourly_trend
    price = float(last["close"])
    atr = float(last["atr"])
    out = {
        "bias": "neutral", "label": "No qualifying setup",
        "strategy": {"key": st.key, "title": st.title, "description": st.description, "timeframe": "1D"},
        "price": _fmt(price), "atr": _fmt(atr), "timeframes": trends, "evidence": ev,
        "threshold": None, "disclaimer": disclaimer.SHORT, "disclaimer_long": disclaimer.LONG,
        "bar_time": str(f.index[-1].date()),
    }
    if active is None:
        hi_key = getattr(st, "hi", None)
        if hi_key:
            gap = (float(last[hi_key]) - price) / atr
            msg = f"No breakout: price is {gap:.1f} ATR below the prior {p['n']}-day high ({float(last[hi_key]):.6g})." if gap > 0 else "Price is at its channel high but the entry conditions are not all met."
        else:
            msg = f"No exhaustion signal: RSI(2) is {float(last['rsi2']):.0f} (needs <= {p['th']}" + ("" if p.get("long_only") else f" or >= {100 - p['th']}") + ") with the 200-day trend filter."
        out.update(lean=None, confidence=None, confidence_band=None, quality=0, confluence={"aligned": 0, "of": len(trends)},
                   reasons=[{"factor": "Status", "weight": 0, "text": msg}])
        return out, f

    sign, i, state = active
    quality = float((sc.long_score if sign > 0 else sc.short_score)[i])
    conf = int(round(min(quality, ev["confidence_cap"])))
    entry_price = float(f["open"].iloc[i + 1]) if i + 1 < n else price
    risk = p["stop_atr"] * float(f["atr"].iloc[i])
    stop, extreme = entry_price - sign * risk, entry_price
    for j in range(i + 1, n):
        if p.get("trail_atr"):
            stop = max(stop, extreme - p["trail_atr"] * float(f["atr"].iloc[i])) if sign > 0 else min(stop, extreme + p["trail_atr"] * float(f["atr"].iloc[i]))
        extreme = max(extreme, float(f["high"].iloc[j])) if sign > 0 else min(extreme, float(f["low"].iloc[j]))
    target = float(last["sma5"]) if st.key == "rsi2_reversion" else None
    want = "up" if sign > 0 else "down"
    aligned = sum(1 for v in trends.values() if v == want)
    out.update(
        bias="bullish" if sign > 0 else "bearish", label="Bullish setup" if sign > 0 else "Bearish setup",
        confidence=conf, confidence_band=band(conf, ev["verdict"]), raw_quality=int(round(quality)),
        confluence={"aligned": aligned, "of": len(trends)},
        setup_state={"state": state, "since": str(f.index[i].date()), "sessions": int(n - 1 - i)},
        reasons=sc.reasons(i, sign),
        levels={
            "reference_price": _fmt(price), "invalidation": _fmt(stop), "target_1": _fmt(target), "target_2": None,
            "risk_reward_t1": None, "risk_reward_t2": None, "risk_distance": _fmt(abs(price - stop)),
            "nearest_resistance": None, "nearest_support": None, "exit_model": st.exit_model(),
            "note": "Trend-following exits are rule-based (no fixed target)." if target is None else "Reference target is the 5-day average.",
        },
    )
    return out, f


def analyze_instrument(inst: Instrument, df: pd.DataFrame, source: str, daily: pd.DataFrame | None = None, daily_source: str | None = None) -> dict:
    if is_daily(inst.asset_class) and daily is not None:
        return _analyze_daily_instrument(inst, df, source, daily, daily_source or source)
    f = build_multitf(df)
    out = evaluate_features(f, inst.asset_class)
    tail = f.tail(72)
    out.update(
        symbol=inst.symbol, name=inst.name, asset_class=inst.asset_class, data_source=source,
        as_of=str(f.index[-1] + pd.Timedelta(hours=1)),
        spark=[_fmt(v) for v in tail["close"].tolist()],
        synthetic=(source == "synthetic"),
    )
    return out


def analyze_series(df: pd.DataFrame, asset_class: str) -> dict:
    """Single-timeframe analysis (chart photos)."""
    f = build_single(df)
    out = evaluate_features(f, asset_class, single_tf=True)
    cap = 75
    if out["confidence"] is not None and out["confidence"] > cap:
        out["confidence"] = cap
        out["confidence_band"] = band(cap, out["evidence"]["verdict"])
    out["single_timeframe"] = True
    return out


def _analyze_daily_instrument(inst, hourly, source, daily, daily_source) -> dict:
    try:
        f1 = build_multitf(hourly)
        r = f1.iloc[-1]
        h_trend = _trend(r["m_close"], r["m_ema21"], r["m_ema50"])
    except Exception:
        h_trend = None
    out, f = evaluate_daily(daily, inst.asset_class, h_trend)
    tail = f.tail(90)
    out.update(
        symbol=inst.symbol, name=inst.name, asset_class=inst.asset_class, data_source=daily_source,
        as_of=out["bar_time"], spark=[_fmt(v) for v in tail["close"].tolist()], synthetic=(source == "synthetic"),
    )
    return out
