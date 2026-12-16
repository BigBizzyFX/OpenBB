"""Event-driven backtester over the same feature/score pipeline the live engine uses.

Conventions (deliberately conservative):
* signal is evaluated on the close of bar i, entry at the *open* of bar i+1;
* stop and target are ATR multiples taken from bar i; if both lie inside one bar the stop is assumed hit first;
* gaps through the stop fill at the open; round-trip cost (bps) is charged in R terms;
* one position per instrument at a time; positions time out at `max_hold` bars at the close.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .features import build_multitf
from .markets import COST_BPS
from .strategies.base import Strategy


@dataclass
class Trades:
    df: pd.DataFrame

    @property
    def r(self) -> np.ndarray:
        return self.df["r"].to_numpy() if len(self.df) else np.array([])


def simulate(f: pd.DataFrame, long_score, short_score, params: dict, cost_bps: float, start: int = 0, end: int | None = None) -> pd.DataFrame:
    n = len(f)
    end = n - 1 if end is None else min(end, n - 1)
    o, h, l, c = (f[k].to_numpy() for k in ("open", "high", "low", "close"))
    atr = f["atr"].to_numpy()
    stop_atr, rr, hold = params["stop_atr"], params["rr"], int(params.get("max_hold", 48))
    min_score = params["min_score"]
    be_r = params.get("be_at_r")
    trail = params.get("trail_atr")
    best = np.where(long_score >= short_score, long_score, short_score)
    side = np.where(long_score >= short_score, 1, -1)
    rows = []
    i = max(start, 100)
    while i < end:
        if not (best[i] >= min_score and np.isfinite(atr[i]) and atr[i] > 0):
            i += 1
            continue
        s = int(side[i])
        entry = o[i + 1]
        risk = stop_atr * atr[i]
        sl = entry - s * risk
        tp = entry + s * rr * risk
        exit_px, exit_j, reason = c[min(i + hold, end)], min(i + hold, end), "time"
        stop = sl
        extreme = entry
        for j in range(i + 1, min(i + hold, end) + 1):
            if trail:
                stop = max(stop, extreme - trail * atr[i]) if s > 0 else min(stop, extreme + trail * atr[i])
            if s > 0:
                if l[j] <= stop:
                    exit_px, exit_j, reason = min(stop, o[j]) if j > i + 1 else stop, j, "stop" if stop == sl else "trail"
                    break
                if h[j] >= tp:
                    exit_px, exit_j, reason = tp, j, "target"
                    break
                extreme = max(extreme, h[j])
                if be_r and h[j] >= entry + be_r * risk:
                    stop = max(stop, entry)
            else:
                if h[j] >= stop:
                    exit_px, exit_j, reason = max(stop, o[j]) if j > i + 1 else stop, j, "stop" if stop == sl else "trail"
                    break
                if l[j] <= tp:
                    exit_px, exit_j, reason = tp, j, "target"
                    break
                extreme = min(extreme, l[j])
                if be_r and l[j] <= entry - be_r * risk:
                    stop = min(stop, entry)
        r = s * (exit_px - entry) / risk - cost_bps / 1e4 * entry / risk
        rows.append((f.index[i], s, float(best[i]), float(r), exit_j - i, reason))
        i = exit_j + 1
    return pd.DataFrame(rows, columns=["time", "side", "score", "r", "bars", "reason"])


def metrics(r: np.ndarray, seed: int = 7) -> dict:
    n = len(r)
    if n == 0:
        return {"trades": 0}
    wins, losses = r[r > 0], r[r <= 0]
    pf = float(wins.sum() / -losses.sum()) if losses.sum() < 0 else float("inf")
    eq = np.cumsum(r)
    dd = float((np.maximum.accumulate(np.concatenate([[0], eq])) - np.concatenate([[0], eq])).max())
    rng = np.random.default_rng(seed)
    boots = rng.choice(r, size=(2000, n), replace=True).mean(axis=1) if n > 1 else np.array([r.mean()])
    sd = float(r.std(ddof=1)) if n > 1 else 0.0
    return {
        "trades": n,
        "win_rate": round(float((r > 0).mean()), 4),
        "avg_r": round(float(r.mean()), 4),
        "profit_factor": round(pf, 3) if math.isfinite(pf) else None,
        "total_r": round(float(r.sum()), 2),
        "max_drawdown_r": round(dd, 2),
        "t_stat": round(float(r.mean() / (sd / math.sqrt(n))), 2) if sd > 0 else 0.0,
        "avg_r_ci95": [round(float(np.percentile(boots, 2.5)), 3), round(float(np.percentile(boots, 97.5)), 3)],
    }


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    return build_multitf(df)


def run(f: pd.DataFrame, strategy: Strategy, asset_class: str, start_frac: float = 0.0, end_frac: float = 1.0) -> pd.DataFrame:
    sc = strategy.score(f)
    n = len(f)
    return simulate(f, sc.long_score, sc.short_score, strategy.params, COST_BPS[asset_class], int(n * start_frac), int(n * end_frac) - 1)
