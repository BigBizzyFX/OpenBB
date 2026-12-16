"""Walk-forward tuning and honest reporting.

Per asset class: a small, pre-declared grid is evaluated on the first 60% of each
instrument's history (train). The config with the best train t-statistic (min trade count)
is selected WITHOUT looking at the last 40% (test); test results are then reported as
out-of-sample. The number of configurations tried is recorded in the report.
"""
import itertools
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from app.backtest import metrics, simulate
from app.data.service import MarketData
from app.features import build_multitf
from app.markets import COST_BPS, INSTRUMENTS
from app.strategies.registry import DEFAULTS, PARAMS_FILE, build_strategy

SPLIT = 0.6
MIN_TRADES = {"forex": 300, "index": 150, "stock": 100, "crypto": 300}
STOPS = {"forex": [1.5, 2.5], "index": [1.5, 2.5], "stock": [1.5, 2.5], "crypto": [2.2, 3.5]}


def configs(cls):
    exits = [(2.0, None), (3.0, None), (6.0, 2.0), (6.0, 3.5)]
    for ms, sa, (rr, trail), hold, sp in itertools.product([65, 75, 85], STOPS[cls], exits, [48, 120], [0] if cls == "forex" else [0, 100]):
        p = dict(DEFAULTS[cls])
        p.update(min_score=ms, stop_atr=sa, rr=rr, trail_atr=trail, max_hold=hold, short_penalty=sp)
        yield p


def evaluate(cls, feats, p):
    st = build_strategy(cls, p)
    tr, te = [], []
    for sym, f in feats.items():
        sc = st.score(f)
        n = len(f)
        cut = int(n * SPLIT)
        a = simulate(f, sc.long_score, sc.short_score, p, COST_BPS[cls], 0, cut)
        b = simulate(f, sc.long_score, sc.short_score, p, COST_BPS[cls], cut, n - 1)
        a["symbol"], b["symbol"] = sym, sym
        tr.append(a)
        te.append(b)
    return pd.concat(tr), pd.concat(te)


def verdict(test_m):
    if test_m["trades"] < 100:
        return "insufficient_data"
    if test_m["avg_r"] > 0 and test_m["t_stat"] >= 2.0:
        return "positive_evidence"
    if test_m["avg_r"] > 0 and test_m["t_stat"] >= 0.5:
        return "weak_evidence"
    return "no_evidence"


def main():
    md = MarketData()
    report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "split": SPLIT,
              "cost_bps_round_trip": COST_BPS, "classes": {}}
    tuned = {}
    for cls in ["forex", "index", "stock", "crypto"]:
        feats, spans = {}, {}
        for i in INSTRUMENTS:
            if i.asset_class == cls:
                df, src = md.get(i)
                feats[i.symbol] = build_multitf(df)
                spans[i.symbol] = [str(df.index[0].date()), str(df.index[-1].date())]
        best, tried = None, 0
        for p in configs(cls):
            tried += 1
            tr, _ = evaluate(cls, feats, p)
            m = metrics(tr["r"].to_numpy())
            if m["trades"] < MIN_TRADES[cls]:
                continue
            if best is None or m["t_stat"] > best[0]["t_stat"]:
                best = (m, p)
        m_train, p = best
        tr, te = evaluate(cls, feats, p)
        m_test = metrics(te["r"].to_numpy())
        full = pd.concat([tr, te])
        per_inst = {s: metrics(g["r"].to_numpy()) for s, g in te.groupby("symbol")}
        bins = [p["min_score"], p["min_score"] + 10, p["min_score"] + 20, 101]
        calib = []
        both = pd.concat([tr, te])
        for lo, hi in zip(bins[:-1], bins[1:]):
            g = both[(both.score >= lo) & (both.score < hi)]
            if len(g):
                calib.append({"score_range": [lo, min(hi, 100)], "trades": len(g), "win_rate": round(float((g.r > 0).mean()), 3), "avg_r": round(float(g.r.mean()), 3)})
        by_side = {("long" if s > 0 else "short"): metrics(g["r"].to_numpy()) for s, g in te.groupby("side")}
        report["classes"][cls] = {
            "params": {k: v for k, v in p.items()}, "configs_tried": tried, "instruments": len(feats), "data_spans": spans,
            "train": m_train, "test_out_of_sample": m_test, "test_by_side": by_side, "test_by_instrument": per_inst,
            "score_calibration_all_data": calib, "verdict": verdict(m_test),
        }
        tuned[cls] = {k: v for k, v in p.items() if v is not None}
        print(cls, "tried", tried, "train", m_train["avg_r"], m_train["t_stat"], "| TEST", m_test, verdict(m_test))
    PARAMS_FILE.write_text(json.dumps(tuned, indent=2))
    out = Path(__file__).resolve().parent.parent / "reports" / "backtest_report.json"
    out.write_text(json.dumps(report, indent=2))
    print("wrote", out)


if __name__ == "__main__":
    main()
