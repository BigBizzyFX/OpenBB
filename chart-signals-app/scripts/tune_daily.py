"""Evaluate daily-timeframe candidate families for forex, indices and stocks on 20+ years of data and
publish an honest merged report.

Train: before 2016-01-01 (selection). Test: 2016-01-01 onward (never used for selection). All candidate
families and grids are declared below, and the number tried is stored in the report.

Caveat recorded in the report: the stock universe is today's mega-cap leaders, so long-only results
carry survivorship/hindsight bias and are NOT evidence of a forward edge."""
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import numpy as np
import pandas as pd

from app.backtest import metrics, simulate_rules
from app.config import get_settings
from app.markets import COST_BPS, INSTRUMENTS
from app.strategies.daily import FAMILIES, prep_daily
from app.strategies.registry import DEFAULTS

SPLIT = pd.Timestamp("2016-01-01", tz="UTC")
D = get_settings().cache_dir / "daily"
MIN_TRADES = {"forex": 400, "index": 400, "stock": 300}
CAVEATS = {
    "stock": "Universe is today's largest US companies, chosen with hindsight; long-only results are inflated by survivorship bias and the 2016-2026 bull market.",
    "index": "Long-only results benefit from the long-run equity drift and the 2016-2026 bull market.",
    "forex": "Forex has no long-run drift; this is the fairest test in the set.",
}


def grid(cls):
    g = []
    for lo in ([True, False] if cls != "forex" else [False]):
        for n, x, tr in itertools.product([20, 55], [10, 20], [None, 4.0]):
            if x < n:
                g.append(("donchian_trend", dict(n=n, x=x, stop_atr=2.5, trail_atr=tr, max_hold=250, long_only=lo)))
        for th, sa, mh in itertools.product([5, 10], [2.0, 3.5], [5, 10]):
            if cls == "forex" or lo:
                g.append(("rsi2_reversion", dict(th=th, stop_atr=sa, max_hold=mh, long_only=lo)))
    return g


def load(sym):
    df = pd.read_csv(D / f"{sym}_1d.csv", index_col=0, parse_dates=True)
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    return df[(df.close > 0) & (df.high >= df.low)]


def evaluate(cls, feats, fam, p):
    st = FAMILIES[fam](p, cls)
    tr, te = [], []
    for sym, f in feats.items():
        el, es, xl, xs = st.rules(f)
        if p.get("long_only") and fam == "rsi2_reversion":
            es = np.zeros(len(f), bool)
        sc = st.score(f)
        cut = int(np.searchsorted(f.index, SPLIT))
        for lst, a, b in ((tr, 0, cut), (te, cut, len(f) - 1)):
            t = simulate_rules(f, el, es, xl, xs, p, COST_BPS[cls], a, b)
            q = np.where(t.side > 0, sc.long_score[f.index.get_indexer(t.time)], sc.short_score[f.index.get_indexer(t.time)]) if len(t) else []
            t["score"] = q
            t["symbol"] = sym
            lst.append(t)
    return pd.concat(tr), pd.concat(te)


def random_entry_control(cls, feats, fam, p, seeds=10):
    """Same exits and test period, entries on random bars at the same frequency. Separates the strategy's
    entry timing from market drift and survivorship."""
    st = FAMILIES[fam](p, cls)
    out = []
    for seed in range(seeds):
        rng = np.random.default_rng(seed)
        rs = []
        for sym, f in feats.items():
            el, es, xl, xs = st.rules(f)
            cut = int(np.searchsorted(f.index, SPLIT))
            rel = rng.random(len(f)) < el[cut:].mean()
            rs.append(simulate_rules(f, rel, np.zeros(len(f), bool), xl, xs, p, COST_BPS[cls], cut, len(f) - 1))
        out.append(pd.concat(rs)["r"].mean())
    return round(float(np.mean(out)), 4)


def verdict(m):
    if m["trades"] < 100:
        return "insufficient_data"
    if m["avg_r"] > 0 and m["t_stat"] >= 2.0:
        return "positive_evidence"
    if m["avg_r"] > 0 and m["t_stat"] >= 0.5:
        return "weak_evidence"
    return "no_evidence"


def main():
    base = json.loads((ROOT / "reports" / "intraday_report.json").read_text())
    report = {**base, "classes": {}, "intraday_strategies": base["classes"], "daily_split_date": str(SPLIT.date())}
    daily_params = {}
    for cls in ("forex", "index", "stock"):
        feats = {i.symbol: prep_daily(load(i.symbol)) for i in INSTRUMENTS if i.asset_class == cls}
        best, tried = None, 0
        for fam, p in grid(cls):
            tried += 1
            tr, _ = evaluate(cls, feats, fam, p)
            m = metrics(tr["r"].to_numpy())
            if m["trades"] < MIN_TRADES[cls]:
                continue
            if best is None or m["t_stat"] > best[0]["t_stat"]:
                best = (m, fam, p)
        m_train, fam, p = best
        tr, te = evaluate(cls, feats, fam, p)
        m_test = metrics(te["r"].to_numpy())
        both = pd.concat([tr, te])
        calib = []
        for lo, hi in ((0, 60), (60, 75), (75, 90), (90, 101)):
            g = both[(both.score >= lo) & (both.score < hi)]
            if len(g) >= 20:
                calib.append({"score_range": [lo, min(hi, 100)], "trades": len(g), "win_rate": round(float((g.r > 0).mean()), 3), "avg_r": round(float(g.r.mean()), 3)})
        control = random_entry_control(cls, feats, fam, p) if p.get("long_only") else None
        raw_verdict = verdict(m_test)
        final_verdict = raw_verdict
        if control is not None and raw_verdict == "positive_evidence" and control >= 0.4 * m_test["avg_r"]:
            final_verdict = "weak_evidence"
        by_side = {("long" if s > 0 else "short"): metrics(g["r"].to_numpy()) for s, g in te.groupby("side")}
        spans = {s: [str(f.index[0].date()), str(f.index[-1].date())] for s, f in feats.items()}
        report["classes"][cls] = {
            "engine": "daily", "family": fam, "params": p, "configs_tried": tried, "instruments": len(feats), "data_spans": spans,
            "train": m_train, "test_out_of_sample": m_test, "test_by_side": by_side,
            "test_by_instrument": {s: metrics(g["r"].to_numpy()) for s, g in te.groupby("symbol")},
            "score_calibration_all_data": calib, "verdict": final_verdict, "raw_verdict": raw_verdict, "random_entry_control_avg_r": control,
            "caveat": CAVEATS[cls] + (f" Control: random entries with the same exits averaged {control:+.2f}R over the same period, so most of the result is market drift, not entry timing." if control is not None else ""),
        }
        daily_params[cls] = {"family": fam, **p}
        print(cls, fam, p, "\n  train", m_train["avg_r"], m_train["t_stat"], "TEST", m_test["avg_r"], m_test["t_stat"], raw_verdict, "->", final_verdict, "control", control)
    report["classes"]["crypto"] = {**base["classes"]["crypto"], "engine": "intraday", "family": "crypto_breakout", "caveat": "Two years of data in a single crypto cycle: treat as indicative only."}
    (ROOT / "app" / "strategies" / "daily_params.json").write_text(json.dumps(daily_params, indent=2))
    (ROOT / "reports" / "backtest_report.json").write_text(json.dumps(report, indent=2))
    print("wrote report")


if __name__ == "__main__":
    main()
