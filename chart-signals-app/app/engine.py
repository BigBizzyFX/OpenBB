"""Signal engine: runs the per-asset-class strategy on a feature table and produces an
explainable, non-advisory signal payload."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import disclaimer, evidence
from .features import build_multitf, build_single
from .markets import Instrument
from .strategies.registry import build_strategy, load_params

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
    ev = evidence.for_class(asset_class)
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


def analyze_instrument(inst: Instrument, df: pd.DataFrame, source: str) -> dict:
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
