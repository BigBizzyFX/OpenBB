"""Trading-style profiles. One engine, five personalities."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Mode:
    key: str
    label: str
    htf: str  # trend / bias timeframe
    ltf: str  # entry timeframe
    desc: str
    pivot_k: int  # fractal width on the entry timeframe
    min_stop_atr: float  # floor on stop distance, in entry-TF ATR
    max_stop_atr: float  # ceiling: wider than this and the trade is not worth taking
    stop_buf_atr: float  # cushion beyond the invalidation point
    tp_r: tuple[float, float, float]  # default R multiples for TP1/TP2/TP3
    max_hold: int  # bars on the entry timeframe before a time stop
    setup_ttl: int  # bars a SETUP may wait for its trigger
    fresh_bars: int  # bars a signal is shown as NOW before it becomes ACTIVE
    min_score: int  # lowest score worth publishing
    level_min_step_atr: float  # round-number tiers tighter than this x ATR are ignored
    round_min_tier: int  # lowest round-number tier a level-strategy will trade
    sweep_lookback: int
    retest_window: int
    max_spread_risk: float  # reject if spread is more than this share of the stop
    htf_min: int = 80  # bars of history needed on the bias timeframe
    ltf_min: int = 120


MODES: dict[str, Mode] = {
    "scalp": Mode(
        "scalp", "Scalp", "15m", "5m", "15m trend / 5m entry",
        pivot_k=2, min_stop_atr=1.3, max_stop_atr=3.5, stop_buf_atr=0.25,
        tp_r=(1.0, 2.0, 3.2), max_hold=120, setup_ttl=5, fresh_bars=3, min_score=67,
        level_min_step_atr=1.2, round_min_tier=1, sweep_lookback=40, retest_window=24,
        max_spread_risk=0.18,
    ),
    "day": Mode(
        "day", "Day trade", "1h", "15m", "1h trend / 15m entry",
        pivot_k=3, min_stop_atr=1.3, max_stop_atr=4.0, stop_buf_atr=0.3,
        tp_r=(1.2, 2.2, 3.6), max_hold=192, setup_ttl=6, fresh_bars=3, min_score=67,
        level_min_step_atr=1.2, round_min_tier=1, sweep_lookback=50, retest_window=30,
        max_spread_risk=0.14,
    ),
    "intraday": Mode(
        "intraday", "Intraday", "4h", "1h", "4h trend / 1h entry",
        pivot_k=3, min_stop_atr=1.4, max_stop_atr=4.0, stop_buf_atr=0.3,
        tp_r=(1.3, 2.4, 4.0), max_hold=144, setup_ttl=6, fresh_bars=3, min_score=67,
        level_min_step_atr=1.2, round_min_tier=2, sweep_lookback=60, retest_window=36,
        max_spread_risk=0.12,
    ),
    "swing": Mode(
        "swing", "Swing", "1d", "4h", "1d trend / 4h entry",
        pivot_k=3, min_stop_atr=1.5, max_stop_atr=4.5, stop_buf_atr=0.35,
        tp_r=(1.5, 3.0, 5.0), max_hold=240, setup_ttl=6, fresh_bars=3, min_score=67,
        level_min_step_atr=1.2, round_min_tier=2, sweep_lookback=60, retest_window=40,
        max_spread_risk=0.10,
    ),
    "leap": Mode(
        "leap", "Leap", "1w", "1d", "1w trend / 1d entry",
        pivot_k=3, min_stop_atr=1.6, max_stop_atr=5.5, stop_buf_atr=0.4,
        tp_r=(2.0, 4.0, 7.0), max_hold=400, setup_ttl=5, fresh_bars=2, min_score=67,
        level_min_step_atr=1.0, round_min_tier=3, sweep_lookback=60, retest_window=40,
        max_spread_risk=0.08, htf_min=60, ltf_min=120,
    ),
}
MODE_ORDER = ("scalp", "day", "intraday", "swing", "leap")
TIMEFRAMES = ("5m", "15m", "1h", "4h", "1d", "1w")
