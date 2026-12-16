"""Strategy framework.

A strategy is a set of weighted *components*. Each component gives long and short points
for every bar (vectorised) plus a sentence template used to explain the result. Hard *gates*
zero out a side entirely (for example a daily trend that opposes the setup). Scores are
normalised to 0-100 so thresholds are comparable across strategies.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd


@dataclass
class Component:
    name: str
    max_pts: float
    pts: Callable[[dict, int], np.ndarray]  # (columns, sign) -> points per bar
    why: Callable[[dict, int, int], str]  # (columns, sign, row) -> sentence


@dataclass
class Gate:
    name: str
    ok: Callable[[dict, int], np.ndarray]
    block_msg: str


@dataclass
class ScoreResult:
    long_score: np.ndarray
    short_score: np.ndarray
    cols: dict
    strategy: "Strategy"
    contributions: dict = field(default_factory=dict)  # (sign) -> {name: array}

    def reasons(self, row: int, sign: int, limit: int = 8) -> list[dict]:
        out = []
        for comp in self.strategy.components:
            pts = self.contributions[sign][comp.name][row]
            if pts > 0:
                out.append({"factor": comp.name, "weight": round(float(pts) / self.strategy.max_total * 100, 1),
                            "text": comp.why(self.cols, sign, row)})
        out.sort(key=lambda r: -r["weight"])
        return out[:limit]

    def blockers(self, row: int, sign: int) -> list[str]:
        return [g.block_msg for g in self.strategy.gates if not bool(self.strategy._gate_cache[sign][g.name][row])]


class Strategy:
    key = "base"
    asset_class = "generic"
    title = ""
    description = ""
    components: list[Component] = []
    gates: list[Gate] = []

    def __init__(self, params: dict):
        self.params = params

    @property
    def max_total(self) -> float:
        return sum(c.max_pts for c in self.components)

    def score(self, f: pd.DataFrame) -> ScoreResult:
        cols = {c: f[c].to_numpy(dtype=float) for c in f.columns if c not in ("time", "close_time") and f[c].dtype != object}
        cols["hour"] = np.asarray(f.index.hour, dtype=float) if isinstance(f.index, pd.DatetimeIndex) else np.zeros(len(f))
        contribs, scores, self._gate_cache = {}, {}, {}
        for sign in (1, -1):
            total = np.zeros(len(f))
            contribs[sign] = {}
            for comp in self.components:
                p = np.nan_to_num(comp.pts(cols, sign), nan=0.0)
                contribs[sign][comp.name] = p
                total += p
            ok = np.ones(len(f), dtype=bool)
            self._gate_cache[sign] = {}
            for g in self.gates:
                gk = np.nan_to_num(g.ok(cols, sign).astype(float), nan=0.0) > 0
                self._gate_cache[sign][g.name] = gk
                ok &= gk
            score = total / self.max_total * 100
            if sign == -1:
                score = score - self.params.get("short_penalty", 0.0)
            scores[sign] = np.where(ok, np.clip(score, 0, 100), 0.0)
        return ScoreResult(scores[1], scores[-1], cols, self, contribs)


def sgn(sign: int, a, b):
    """sign-aware (a - b) > 0 : above for longs, below for shorts."""
    return sign * (a - b) > 0
