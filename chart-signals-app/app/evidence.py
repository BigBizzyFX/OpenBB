"""Loads the honest backtest report and turns it into per-class evidence labels."""
from __future__ import annotations

import json
from functools import lru_cache

from .config import ROOT

REPORT = ROOT / "reports" / "backtest_report.json"

LABELS = {
    "positive_evidence": ("Positive out-of-sample evidence", 100),
    "weak_evidence": ("Weak out-of-sample evidence", 75),
    "no_evidence": ("No demonstrated edge in backtests", 55),
    "insufficient_data": ("Insufficient data", 55),
    "unknown": ("Not backtested", 55),
}


@lru_cache(maxsize=1)
def report() -> dict:
    if REPORT.exists():
        return json.loads(REPORT.read_text())
    return {"classes": {}}


def for_class(asset_class: str, intraday: bool = False) -> dict:
    """Evidence for the live strategy, or (intraday=True) for the hourly multi-factor strategy that
    chart photos use."""
    rep = report()
    pool = rep.get("intraday_strategies") if intraday and rep.get("intraday_strategies") else rep.get("classes", {})
    c = pool.get(asset_class)
    if not c:
        return {"verdict": "unknown", "label": LABELS["unknown"][0], "confidence_cap": LABELS["unknown"][1]}
    t = c["test_out_of_sample"]
    v = c["verdict"]
    return {
        "verdict": v,
        "label": LABELS[v][0],
        "confidence_cap": LABELS[v][1],
        "oos_trades": t.get("trades"),
        "oos_win_rate": t.get("win_rate"),
        "oos_avg_r": t.get("avg_r"),
        "oos_profit_factor": t.get("profit_factor"),
        "oos_avg_r_ci95": t.get("avg_r_ci95"),
        "engine": c.get("engine", "intraday"),
        "caveat": c.get("caveat"),
        "summary": (
            f"Out-of-sample backtest ({t.get('trades')} hypothetical trades, costs included): average {t.get('avg_r'):+.2f}R per trade, "
            f"win rate {t.get('win_rate', 0) * 100:.0f}%, 95% interval {t['avg_r_ci95'][0]:+.2f}R to {t['avg_r_ci95'][1]:+.2f}R. "
            "Historical and hypothetical; not a prediction."
            + (f" {c['caveat']}" if c.get("caveat") else "")
        ) if t.get("trades") else "No backtest available.",
    }
