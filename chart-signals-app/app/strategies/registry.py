from __future__ import annotations

import json
from pathlib import Path

from .base import Strategy
from .breakout import CryptoBreakout
from .pullback import TrendPullback

PARAMS_FILE = Path(__file__).with_name("tuned_params.json")
DAILY_FILE = Path(__file__).with_name("daily_params.json")

DEFAULTS = {
    "forex": {"min_score": 70, "stop_atr": 1.5, "rr": 2.0, "short_penalty": 0, "min_room_r": 1.0, "max_hold": 48},
    "index": {"min_score": 70, "stop_atr": 1.5, "rr": 2.0, "short_penalty": 8, "min_room_r": 1.0, "max_hold": 48},
    "stock": {"min_score": 70, "stop_atr": 1.8, "rr": 2.0, "short_penalty": 8, "min_room_r": 1.0, "max_hold": 48},
    "crypto": {"min_score": 70, "stop_atr": 2.2, "rr": 2.5, "short_penalty": 0, "channel": 24, "max_hold": 72},
}


def load_params() -> dict:
    params = {k: dict(v) for k, v in DEFAULTS.items()}
    if PARAMS_FILE.exists():
        for k, v in json.loads(PARAMS_FILE.read_text()).items():
            if k in params:
                params[k].update(v)
    return params


def build_strategy(asset_class: str, params: dict | None = None) -> Strategy:
    params = params or load_params().get(asset_class) or DEFAULTS["index"]
    if asset_class == "crypto":
        return CryptoBreakout(params)
    return TrendPullback(params, asset_class if asset_class in DEFAULTS else "index")


def load_daily_params() -> dict:
    return json.loads(DAILY_FILE.read_text()) if DAILY_FILE.exists() else {}


def is_daily(asset_class: str) -> bool:
    return asset_class in load_daily_params()


def build_daily_strategy(asset_class: str):
    from .daily import FAMILIES

    p = dict(load_daily_params()[asset_class])
    fam = p.pop("family")
    return FAMILIES[fam](p, asset_class)


def build_primary(asset_class: str) -> Strategy:
    """The strategy that drives live signals for this asset class."""
    return build_daily_strategy(asset_class) if is_daily(asset_class) else build_strategy(asset_class)
