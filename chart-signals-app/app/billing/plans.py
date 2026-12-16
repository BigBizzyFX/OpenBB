"""Plan catalogue. Display prices are placeholders for the pricing page only; Stripe's Price objects
are the source of truth for what a customer is charged."""
from __future__ import annotations

from ..access import ENTITLEMENTS, Tier
from ..config import get_settings

PLANS = [
    {"tier": Tier.FREE, "name": "Free", "price_display": "$0", "blurb": "Explore forex and crypto signals with limited coverage."},
    {"tier": Tier.PRO, "name": "Pro", "price_display": "$19 / month", "blurb": "All markets, full reasoning, backtest detail, more chart uploads."},
    {"tier": Tier.ELITE, "name": "Elite", "price_display": "$49 / month", "blurb": "Everything in Pro with unlimited chart uploads."},
]


def price_id(tier: Tier) -> str | None:
    s = get_settings()
    return {Tier.PRO: s.stripe_price_pro, Tier.ELITE: s.stripe_price_elite}.get(tier)


def tier_for_price(pid: str | None) -> Tier | None:
    for t in (Tier.PRO, Tier.ELITE):
        if pid and pid == price_id(t):
            return t
    return None


def catalogue() -> list[dict]:
    out = []
    for p in PLANS:
        e = ENTITLEMENTS[p["tier"]]
        out.append({
            "tier": p["tier"].value, "name": p["name"], "price": p["price_display"], "blurb": p["blurb"],
            "features": [
                "Markets: " + ", ".join(e.asset_classes),
                "Symbols per class: " + ("unlimited" if e.max_symbols_per_class is None else str(e.max_symbols_per_class)),
                "Chart uploads per day: " + ("unlimited" if e.chart_uploads_per_day is None else str(e.chart_uploads_per_day)),
                "Full signal reasoning" if e.full_reasoning else "Summary reasoning",
                "Detailed backtest report" if e.backtest_detail else "Backtest summary",
            ],
            "purchasable": p["tier"] in (Tier.PRO, Tier.ELITE),
        })
    return out
