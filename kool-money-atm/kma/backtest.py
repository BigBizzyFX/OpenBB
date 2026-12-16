"""Walk-forward backtester.

For every closed entry-timeframe bar the engine sees only data up to that bar (plus the
bias-timeframe bars that had closed by then). A 'now' signal is entered at the next bar's
open, managed with the same scale-out rules as the live journal (kma.simulate), and charged
the assumed spread. One position per (symbol, mode) at a time.

    python -m kma.backtest --source yahoo --modes scalp,day --category forex --report out.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from . import instruments as I
from .data import fetch_yahoo, synth
from .engine import analyze
from .frame import TF_SECONDS, Bars, Frame
from .modes import MODE_ORDER, MODES
from .simulate import Trade

CACHE = os.path.expanduser("~/.cache/kma")


def _cache_path(sym: str, tf: str) -> str:
    return os.path.join(CACHE, f"{sym}_{tf}_{time.strftime('%Y%m%d')}.npz")


def load_bars(inst: I.Instrument, tf: str, source: str) -> Bars | None:
    if source == "demo":
        return synth(inst, time.time()).get(tf)
    os.makedirs(CACHE, exist_ok=True)
    path = _cache_path(inst.symbol, tf)
    if os.path.exists(path):
        z = np.load(path)
        return Bars(tf, z["t"], z["o"], z["h"], z["l"], z["c"], z["v"])
    for attempt in range(3):
        try:
            b = fetch_yahoo(inst, tf, long=True)
            np.savez(path, t=b.t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v)
            return b
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return None


def htf_index(fh_t: np.ndarray, htf_sec: int, close_time: int) -> int:
    """Last bias-TF bar fully closed at `close_time`."""
    return int(np.searchsorted(fh_t + htf_sec, close_time, side="right")) - 1


def run_one(args) -> list[dict]:
    sym, mode_key, source, cfg = args
    inst = I.get(sym)
    mode = MODES[mode_key]
    bl, bh = load_bars(inst, mode.ltf, source), load_bars(inst, mode.htf, source)
    if bl is None or bh is None or bl.n < mode.ltf_min + 50 or bh.n < mode.htf_min + 5:
        return []
    fx = inst.category == "forex"
    fl = Frame(bl, mode.pivot_k, fx_rollover=fx)
    fh = Frame(bh, 3, fx_rollover=fx)
    tl, th = TF_SECONDS[mode.ltf], TF_SECONDS[mode.htf]
    strategies = cfg.get("strategies")
    min_score = cfg.get("min_score", mode.min_score)
    trades: list[dict] = []
    cooldown_until = -1
    n = fl.n
    f0, f1 = cfg.get("frac", (0.0, 1.0))
    i = max(mode.ltf_min, int(n * f0))
    end = min(n - 2, int(n * f1)) if f1 < 1 else n - 2
    last_t = fl.t[0]
    while i < end:
        # skip over data gaps (weekends) quickly
        close_ts = int(fl.t[i]) + tl
        if i < cooldown_until:
            i += 1
            continue
        j = htf_index(fh.t, th, close_ts)
        sig = analyze(inst, mode, fl, fh, i, j, close_ts, strategies=strategies, cfg=cfg)
        if sig is None or sig["status"] != "now" or sig["score"] < min_score:
            i += 1
            continue
        if fl.t[i + 1] - fl.t[i] > 8 * tl and tl < 86400:
            i += 1
            continue  # gap: do not trade into the weekend
        d = sig["dir"]
        entry = float(fl.o[i + 1])
        risk0 = sig["risk_dist"]
        if d * (entry - sig["stop"]) < 0.5 * risk0 or d * (sig["tp1"] - entry) < 0.3 * risk0:
            i += 1
            continue
        tr = Trade(d, entry, sig["stop"], sig["tp1"], sig["tp2"], sig["tp3"], spread=sig["spread"], atr=sig["atr"], trail_k=sig["trail_k"])
        k = i + 1
        while k < n and not tr.on_bar(float(fl.h[k]), float(fl.l[k]), float(fl.c[k]), mode.max_hold, o=float(fl.o[k])):
            k += 1
        if not tr.closed:
            break  # still open at the end of data: do not count
        trades.append(
            {
                "symbol": sym, "category": inst.category, "mode": mode_key, "strategy": sig["strategy"],
                "dir": d, "score": sig["score"], "grade": sig["grade"], "t_in": int(fl.t[i + 1]),
                "t_out": int(fl.t[min(k, n - 1)]), "r": tr.net_r, "outcome": tr.outcome, "bars": tr.bars,
                "mfe": tr.mfe, "mae": tr.mae, "counter": sig["counter_trend"], "rr": sig["rr"],
                "prime": sig["breakdown"].get("prime", 0), "htf": sig["htf_trend"],
                "cost_r": tr.spread / tr.risk if tr.risk else 0.0, "bd": sig["breakdown"],
                "risk_atr": sig["risk_dist"] / sig["atr"], "adx": sig["adx"], "rsi": sig["rsi"],
                "hour": (int(fl.t[i]) // 3600) % 24, "dow": (int(fl.t[i]) // 86400 + 3) % 7,
                "kinds": sorted({r["kind"] for r in sig["reasons"]}), "tags": [r["tag"] for r in sig["reasons"]],
                "i_frac": i / n,
            }
        )
        cooldown_until = k + 2
        i = k + 1
    return trades


def stats(rows: list[dict]) -> dict:
    n = len(rows)
    if n == 0:
        return {"n": 0}
    r = np.array([x["r"] for x in rows])
    wins, losses = r[r > 0.02], r[r < -0.02]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min()) if n else 0.0
    gp, gl = float(wins.sum()), float(-losses.sum())
    return {
        "n": n,
        "win_rate": round(float((r > 0.02).mean()), 3),
        "avg_r": round(float(r.mean()), 3),
        "total_r": round(float(r.sum()), 1),
        "pf": round(gp / gl, 2) if gl > 0 else float("inf"),
        "avg_win": round(float(wins.mean()), 2) if len(wins) else 0.0,
        "avg_loss": round(float(losses.mean()), 2) if len(losses) else 0.0,
        "max_dd_r": round(dd, 1),
        "tp1_rate": round(float(np.mean([x["outcome"] in ("tp1", "tp2", "tp3", "be") for x in rows])), 3),
    }


def group(rows, key):
    out = {}
    for x in rows:
        out.setdefault(key(x), []).append(x)
    return {k: stats(v) for k, v in sorted(out.items(), key=lambda kv: str(kv[0]))}


def report(rows: list[dict]) -> dict:
    def sbin(x):
        s = x["score"]
        return "85+" if s >= 85 else "75-84" if s >= 75 else "70-74" if s >= 70 else "64-69"

    return {
        "overall": stats(rows),
        "by_mode": group(rows, lambda x: x["mode"]),
        "by_category": group(rows, lambda x: x["category"]),
        "by_strategy": group(rows, lambda x: x["strategy"]),
        "by_score": group(rows, sbin),
        "by_counter_trend": group(rows, lambda x: "counter" if x["counter"] else "with-bias"),
        "by_direction": group(rows, lambda x: "BUY" if x["dir"] == 1 else "SELL"),
    }


def print_report(rep: dict):
    def line(name, s):
        if not s.get("n"):
            print(f"  {name:<18} n=0")
            return
        print(f"  {name:<18} n={s['n']:<5} win={s['win_rate']*100:>4.0f}%  avgR={s['avg_r']:>6.3f}  PF={s['pf']:<5}  totR={s['total_r']:>7}  maxDD={s['max_dd_r']:>6}  tp1={s['tp1_rate']*100:>3.0f}%")

    print("OVERALL")
    line("all", rep["overall"])
    for sec in ("by_mode", "by_category", "by_strategy", "by_score", "by_counter_trend", "by_direction"):
        print(sec.upper().replace("_", " "))
        for k, v in rep[sec].items():
            line(str(k), v)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", default="yahoo", choices=["yahoo", "demo"])
    ap.add_argument("--modes", default=",".join(MODE_ORDER))
    ap.add_argument("--category", default="all")
    ap.add_argument("--symbols", default="")
    ap.add_argument("--strategies", default="")
    ap.add_argument("--min-score", type=int, default=0)
    ap.add_argument("--no-prime", action="store_true")
    ap.add_argument("--no-gates", action="store_true", help="also trade the (category, mode) combinations switched off by default")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2)))
    ap.add_argument("--frac", default="0,1", help="evaluate only this fraction of each history, e.g. 0.6,1 for the hold-out")
    ap.add_argument("--report", default="")
    ap.add_argument("--trades", default="")
    a = ap.parse_args(argv)
    syms = [s for s in a.symbols.split(",") if s] or [i.symbol for i in I.UNIVERSE if a.category in ("all", i.category)]
    cfg = {"no_prime": a.no_prime, "no_gates": a.no_gates, "frac": tuple(float(x) for x in a.frac.split(","))}
    if a.strategies:
        cfg["strategies"] = a.strategies.split(",")
    if a.min_score:
        cfg["min_score"] = a.min_score
    jobs = [(s, m, a.source, cfg) for s in syms for m in a.modes.split(",")]
    t0 = time.time()
    rows: list[dict] = []
    if a.workers > 1:
        from concurrent.futures import as_completed

        with ProcessPoolExecutor(a.workers) as ex:
            futs = [ex.submit(run_one, j) for j in jobs]
            for k, f in enumerate(as_completed(futs), 1):
                rows += f.result()
                if k % 20 == 0 or k == len(jobs):
                    print(f"  {k}/{len(jobs)} jobs, {len(rows)} trades, {time.time()-t0:.0f}s", file=sys.stderr, flush=True)
    else:
        for j in jobs:
            rows += run_one(j)
    rep = report(rows)
    print(f"{len(jobs)} jobs, {len(rows)} trades, {time.time()-t0:.0f}s")
    print_report(rep)
    if a.report:
        json.dump(rep, open(a.report, "w"), indent=1)
    if a.trades:
        json.dump(rows, open(a.trades, "w"))
    return rep


if __name__ == "__main__":
    main()
