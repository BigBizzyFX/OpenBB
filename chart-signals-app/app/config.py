"""Runtime settings. Everything is environment-driven so the same code runs as a
private single-owner app today and a multi-tenant public app later."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    # "private": one owner, optional shared access token, every feature unlocked.
    # "public": per-user tiers enforced through app.access (billing not built yet).
    app_mode: str = field(default_factory=lambda: os.getenv("APP_MODE", "private"))
    access_token: str | None = field(default_factory=lambda: os.getenv("APP_ACCESS_TOKEN") or None)
    data_source: str = field(default_factory=lambda: os.getenv("DATA_SOURCE", "auto"))  # auto|yahoo|synthetic|mt5
    mt5_bridge_url: str | None = field(default_factory=lambda: os.getenv("MT5_BRIDGE_URL") or None)
    mt5_bridge_key: str | None = field(default_factory=lambda: os.getenv("MT5_BRIDGE_KEY") or None)
    cache_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_CACHE_DIR", ROOT / "data_cache")))
    cache_ttl_seconds: int = field(default_factory=lambda: int(os.getenv("CACHE_TTL_SECONDS", "900")))
    secret_key: str | None = field(default_factory=lambda: os.getenv("SECRET_KEY") or None)
    db_path: Path = field(default_factory=lambda: Path(os.getenv("DB_PATH", ROOT / "data_cache" / "app.db")))
    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL", "http://localhost:8000"))
    # billing: none | mock (dev only, no real payments) | stripe
    billing_provider: str = field(default_factory=lambda: os.getenv("BILLING_PROVIDER", "none"))
    stripe_secret_key: str | None = field(default_factory=lambda: os.getenv("STRIPE_SECRET_KEY") or None)
    stripe_webhook_secret: str | None = field(default_factory=lambda: os.getenv("STRIPE_WEBHOOK_SECRET") or None)
    stripe_price_pro: str | None = field(default_factory=lambda: os.getenv("STRIPE_PRICE_PRO") or None)
    stripe_price_elite: str | None = field(default_factory=lambda: os.getenv("STRIPE_PRICE_ELITE") or None)
    scan_on_startup: bool = field(default_factory=lambda: os.getenv("SCAN_ON_STARTUP", "1") == "1")


def get_settings() -> Settings:
    return Settings()
