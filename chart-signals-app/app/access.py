"""Access control and entitlements: the seam where monetisation plugs in later.

Today the app runs in `private` mode: one owner, every feature unlocked, optionally guarded by a
shared access token. To go public, switch APP_MODE=public and implement `UserDirectory` (look up a user
and their tier from your auth/billing system). Nothing else in the codebase needs to know about Stripe or
any other payment provider: routes only ask `require_feature(...)` / `check_quota(...)`.

Deliberately NOT built yet: checkout, webhooks, subscription state. See app/billing.py for the interface.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from fastapi import Depends, HTTPException, Request

from .config import get_settings


class Tier(str, Enum):
    FREE = "free"
    PRO = "pro"
    ELITE = "elite"
    OWNER = "owner"  # private-mode super user


@dataclass(frozen=True)
class Entitlements:
    asset_classes: tuple[str, ...]
    max_symbols_per_class: int | None  # None = unlimited
    chart_uploads_per_day: int | None
    full_reasoning: bool
    backtest_detail: bool
    delayed_minutes: int  # signal delay shown to this tier


ALL = ("forex", "index", "stock", "crypto")
ENTITLEMENTS: dict[Tier, Entitlements] = {
    Tier.FREE: Entitlements(("forex", "crypto"), 4, 3, False, False, 60),
    Tier.PRO: Entitlements(ALL, None, 30, True, True, 0),
    Tier.ELITE: Entitlements(ALL, None, None, True, True, 0),
    Tier.OWNER: Entitlements(ALL, None, None, True, True, 0),
}


@dataclass(frozen=True)
class User:
    id: str
    tier: Tier

    @property
    def ent(self) -> Entitlements:
        return ENTITLEMENTS[self.tier]


class UserDirectory(Protocol):
    def resolve(self, request: Request) -> User | None:
        """Return the authenticated user, or None for anonymous visitors."""


class UsageStore(Protocol):
    def count(self, user_id: str, key: str) -> int: ...
    def incr(self, user_id: str, key: str) -> int: ...


class InMemoryUsage:
    """Swap for Redis/Postgres in public mode."""

    def __init__(self):
        from collections import defaultdict
        from datetime import date

        self._d = defaultdict(int)
        self._today = date.today

    def count(self, user_id: str, key: str) -> int:
        return self._d[(user_id, key, self._today())]

    def incr(self, user_id: str, key: str) -> int:
        self._d[(user_id, key, self._today())] += 1
        return self._d[(user_id, key, self._today())]


class AnonymousFree:
    """Placeholder directory for public mode before real auth exists: everyone is FREE."""

    def resolve(self, request: Request) -> User | None:
        return User(id=request.client.host if request.client else "anon", tier=Tier.FREE)


usage: UsageStore = InMemoryUsage()
directory: UserDirectory = AnonymousFree()


def _token_ok(request: Request) -> bool:
    token = get_settings().access_token
    if not token:
        return True
    supplied = request.headers.get("x-access-token") or request.cookies.get("access_token") or ""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        supplied = auth[7:]
    return hmac.compare_digest(supplied, token)


def current_user(request: Request) -> User:
    s = get_settings()
    if s.app_mode == "private":
        if not _token_ok(request):
            raise HTTPException(401, "Access token required")
        return User(id="owner", tier=Tier.OWNER)
    user = directory.resolve(request)
    if user is None:
        raise HTTPException(401, "Sign in required")
    return user


def check_quota(user: User, key: str, limit: int | None) -> None:
    if limit is None:
        return
    if usage.count(user.id, key) >= limit:
        raise HTTPException(402, f"Daily limit of {limit} reached for your plan")
    usage.incr(user.id, key)


def require_class(user: User, asset_class: str) -> None:
    if asset_class not in user.ent.asset_classes:
        raise HTTPException(403, f"{asset_class} is not included in your plan")


UserDep = Depends(current_user)
