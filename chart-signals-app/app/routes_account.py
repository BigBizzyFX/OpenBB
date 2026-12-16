"""Account and billing routes. Active only when APP_MODE=public (private mode has one owner)."""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from . import auth
from .access import Tier
from .billing import apply_event, get_billing, verify_signature
from .billing.plans import catalogue
from .config import get_settings
from .db import get_db

router = APIRouter(prefix="/api")


def _public():
    if get_settings().app_mode != "public":
        raise HTTPException(404, "Accounts are disabled in private mode")


class Creds(BaseModel):
    email: str
    password: str
    accept_terms: bool = False


class Plan(BaseModel):
    tier: str


def _me(request: Request) -> dict:
    uid = auth.read_token(request.cookies.get(auth.COOKIE))
    u = get_db().user(uid) if uid else None
    if not u:
        raise HTTPException(401, "Sign in required")
    return dict(u)


@router.post("/auth/signup")
def signup(c: Creds, request: Request, response: Response):
    _public()
    uid = auth.signup(request, c.email, c.password, c.accept_terms)
    auth.set_session(response, uid)
    return {"ok": True}


@router.post("/auth/login")
def login(c: Creds, request: Request, response: Response):
    _public()
    uid = auth.login(request, c.email, c.password)
    auth.set_session(response, uid)
    return {"ok": True}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@router.get("/billing/plans")
def plans():
    s = get_settings()
    return {"plans": catalogue(), "mode": s.app_mode, "provider": s.billing_provider, "enabled": s.app_mode == "public" and s.billing_provider != "none"}


@router.post("/billing/checkout")
def checkout(p: Plan, request: Request):
    _public()
    user = _me(request)
    try:
        tier = Tier(p.tier)
    except ValueError:
        raise HTTPException(400, "Unknown plan")
    if tier not in (Tier.PRO, Tier.ELITE):
        raise HTTPException(400, "Plan is not purchasable")
    return {"url": get_billing().checkout_url(user, tier)}


@router.post("/billing/portal")
def portal(request: Request):
    _public()
    return {"url": get_billing().portal_url(_me(request))}


@router.post("/billing/webhook")
async def webhook(request: Request):
    s = get_settings()
    if not s.stripe_webhook_secret:
        raise HTTPException(503, "Webhook secret not configured")
    raw = await request.body()
    if not verify_signature(raw, request.headers.get("stripe-signature", ""), s.stripe_webhook_secret):
        raise HTTPException(400, "Invalid signature")
    return {"received": True, "result": apply_event(json.loads(raw))}
