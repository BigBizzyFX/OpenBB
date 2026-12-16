"""Trade-management model shared by the backtester and the live journal ("runner" plan).

    * one position, one initial stop
    * TP1 / TP2 / TP3 are milestones, not exits: reaching TP1 moves the stop to breakeven
    * the stop also trails `trail_k` x ATR (entry timeframe, frozen at signal time) behind the
      best close and never loosens; the trade ends when the stop is hit or the time stop expires
    * if a bar touches both the stop and a milestone, the stop is assumed to have been hit first;
      stop moves apply from the next bar; gaps through the stop fill at the open
    * realised R is reported net of the assumed spread

Why a runner: on 8,000+ walk-forward trades the same entries lose money with fixed 1R-3R
targets and make a small positive expectancy when winners are left to run (see docs/SYSTEM.md).
The price is a low win rate (about 25-30%), which the app states plainly.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Trade:
    dir: int
    entry: float
    stop: float
    tp1: float
    tp2: float
    tp3: float
    spread: float = 0.0
    atr: float = 0.0
    trail_k: float = 3.0
    stage: int = 0  # milestones reached
    cur_stop: float = 0.0
    best: float = 0.0  # best close since entry
    realized: float = 0.0  # R, gross of spread
    remaining: float = 1.0
    closed: bool = False
    outcome: str | None = None
    bars: int = 0
    mfe: float = 0.0
    mae: float = 0.0
    hits: list = field(default_factory=list)

    def __post_init__(self):
        self.cur_stop = self.stop
        self.best = self.entry
        self.risk = abs(self.entry - self.stop)

    @property
    def targets(self):
        return (self.tp1, self.tp2, self.tp3)

    def r_of(self, price: float) -> float:
        return self.dir * (price - self.entry) / self.risk

    @property
    def net_r(self) -> float:
        return self.realized - (self.spread / self.risk if self.risk else 0.0)

    def open_r(self, price: float) -> float:
        return self.r_of(price) if not self.closed else self.realized

    def _finish(self, price: float, expired: bool = False):
        self.realized = self.r_of(price)
        self.remaining = 0.0
        self.closed = True
        if expired:
            self.outcome = "expired"
        elif self.stage == 0:
            self.outcome = "sl"
        else:
            self.outcome = "be" if self.realized < 0.15 else f"tp{self.stage}"

    def on_bar(self, h: float, l: float, c: float, max_hold: int | None = None, o: float | None = None) -> bool:
        d = self.dir
        self.bars += 1
        self.mfe = max(self.mfe, self.r_of(h if d == 1 else l))
        self.mae = min(self.mae, self.r_of(l if d == 1 else h))
        if (l <= self.cur_stop) if d == 1 else (h >= self.cur_stop):
            fill = self.cur_stop
            if o is not None and ((o < fill) if d == 1 else (o > fill)):
                fill = o  # gapped through the stop
            self._finish(fill)
            return True
        while self.stage < 3:
            nxt = self.targets[self.stage]
            if (h >= nxt) if d == 1 else (l <= nxt):
                self.stage += 1
                self.hits.append(self.stage)
                if self.stage == 1:
                    self.cur_stop = d * max(d * self.cur_stop, d * self.entry)
            else:
                break
        self.best = max(self.best, c) if d == 1 else min(self.best, c)
        if self.atr > 0:
            trail = self.best - d * self.trail_k * self.atr
            self.cur_stop = d * max(d * self.cur_stop, d * trail)
        if max_hold is not None and self.bars >= max_hold:
            self._finish(c, expired=True)
            return True
        return False
