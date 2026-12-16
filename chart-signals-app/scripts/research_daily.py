"""Research harness for daily-timeframe strategies on 20+ years of data.
Train: before 2016-01-01. Test: 2016-01-01 onward (never used for selection)."""
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
import pandas as pd

from app import indicators as ta
from app.backtest import metrics, simulate_rules
from app.config import get_settings
from app.markets import COST_BPS, INSTRUMENTS

SPLIT = pd.Timestamp("2016-01-01", tz="UTC")
D = get_settings().cache_dir / "daily"


def load(sym):
    df = pd.read_csv(D / f"{sym}_1d.csv", index_col=0, parse_dates=True)
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df = df[(df.close > 0) & (df.high >= df.low)]
    return df


def prep(df):
    f = df.copy()
    f["atr"] = ta.atr(f, 14)
    f["sma5"], f["sma50"], f["sma200"] = (ta.sma(f.close, n) for n in (5, 50, 200))
    f["rsi2"] = ta.rsi(f.close, 2)
    f["rsi14"] = ta.rsi(f.close, 14)
    for n in (10, 20, 55, 126, 252):
        f[f"hi{n}"], f[f"lo{n}"] = ta.donchian(f, n)
    return f


def donchian(f, p):
    n, x = p["n"], p["x"]
    up = (f.close > f[f"hi{n}"]).to_numpy().copy()
    dn = (f.close < f[f"lo{n}"]).to_numpy().copy()
    if p["filt"]:
        up &= (f.close > f.sma200).to_numpy()
        dn &= (f.close < f.sma200).to_numpy()
    xl = (f.close < f[f"lo{x}"]).to_numpy()
    xs = (f.close > f[f"hi{x}"]).to_numpy()
    if p.get("long_only"):
        dn = np.zeros(len(f), bool)
    return up, dn, xl, xs


def rsi2(f, p):
    t = p["th"]
    up = ((f.rsi2 < t) & (f.close > f.sma200)).to_numpy()
    dn = ((f.rsi2 > 100 - t) & (f.close < f.sma200)).to_numpy()
    if p.get("long_only"):
        dn = np.zeros(len(f), bool)
    return up, dn, (f.close > f.sma5).to_numpy(), (f.close < f.sma5).to_numpy()


def pullback(f, p):
    up = ((f.close > f.sma50) & (f.sma50 > f.sma200) & (f.rsi14 < p["th"]) & (f.close < f.close.shift(3))).to_numpy()
    dn = ((f.close < f.sma50) & (f.sma50 < f.sma200) & (f.rsi14 > 100 - p["th"]) & (f.close > f.close.shift(3))).to_numpy()
    if p.get("long_only"):
        dn = np.zeros(len(f), bool)
    return up, dn, (f.rsi14 > 55).to_numpy(), (f.rsi14 < 45).to_numpy()


STRATS = {
    "donchian": (donchian, [dict(n=n, x=x, filt=fl, stop_atr=sa, trail_atr=tr, max_hold=250) for n, x, fl, sa, tr in itertools.product([20, 55, 126], [10, 20], [False, True], [2.5], [None, 4.0]) if x < n]),
    "rsi2_revert": (rsi2, [dict(th=th, stop_atr=sa, max_hold=mh) for th, sa, mh in itertools.product([5, 10, 15], [2.0, 3.5], [5, 10])]),
    "pullback": (pullback, [dict(th=th, stop_atr=sa, max_hold=mh) for th, sa, mh in itertools.product([35, 45], [2.0, 3.5], [10, 30])]),
}


def run(cls, strat, p, long_only):
    fn, _ = STRATS[strat]
    p = dict(p, long_only=long_only)
    tr, te = [], []
    for i in INSTRUMENTS:
        if i.asset_class != cls:
            continue
        f = prep(load(i.symbol))
        el, es, xl, xs = fn(f, p)
        cut = int(np.searchsorted(f.index, SPLIT))
        for lst, a, b in ((tr, 0, cut), (te, cut, len(f) - 1)):
            t = simulate_rules(f, el, es, xl, xs, p, COST_BPS[cls], a, b)
            t["symbol"] = i.symbol
            lst.append(t)
    return pd.concat(tr), pd.concat(te)


if __name__ == "__main__":
    cls = sys.argv[1]
    rows = []
    for strat, (_, grid) in STRATS.items():
        for lo in ([False, True] if cls != "forex" else [False]):
            for p in grid:
                tr, te = run(cls, strat, p, lo)
                a, b = metrics(tr.r.to_numpy()), metrics(te.r.to_numpy())
                if a["trades"] < 100:
                    continue
                rows.append((strat, lo, {k: v for k, v in p.items() if k not in ("long_only",)}, a["trades"], a["avg_r"], a["t_stat"], b["trades"], b["win_rate"], b["avg_r"], b["t_stat"]))
    df = pd.DataFrame(rows, columns="strat long_only params n_tr avg_tr t_tr n_te wr_te avg_te t_te".split())
    pd.set_option("display.width", 250, "display.max_colwidth", 90)
    for s, g in df.groupby("strat"):
        print("==", s, " configs", len(g), " mean train", round(g.avg_tr.mean(), 3), " mean test", round(g.avg_te.mean(), 3), " corr", round(g.avg_tr.corr(g.avg_te), 2))
        print(g.sort_values("t_tr", ascending=False).head(4).to_string())
