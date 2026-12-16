"""Billing providers. Routes only talk to this interface; Stripe specifics live in StripeBilling."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Protocol
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from ..access import Tier
from ..config import get_settings
from ..db import get_db
from . import plans

ACTIVE = ("active", "trialing", "past_due")


class BillingProvider(Protocol):
    name: str

    def checkout_url(self, user: dict, tier: Tier) -> str: ...
    def portal_url(self, user: dict) -> str: ...


class StripeBilling:
    name = "stripe"
    API = "https://api.stripe.com/v1"

    def __init__(self):
        self.s = get_settings()
        if not self.s.stripe_secret_key:
            raise HTTPException(503, "Billing is not configured")

    def _post(self, path: str, data: dict) -> dict:
        r = httpx.post(f"{self.API}{path}", data=data, headers={"Authorization": f"Bearer {self.s.stripe_secret_key}"}, timeout=20)
        if r.status_code >= 400:
            raise HTTPException(502, "Payment provider error")
        return r.json()

    def checkout_url(self, user: dict, tier: Tier) -> str:
        price = plans.price_id(tier)
        if not price:
            raise HTTPException(400, "This plan is not available")
        base = self.s.public_base_url.rstrip("/")
        data = {
            "mode": "subscription",
            "line_items[0][price]": price,
            "line_items[0][quantity]": 1,
            "success_url": f"{base}/?checkout=success",
            "cancel_url": f"{base}/?checkout=cancelled",
            "client_reference_id": user["id"],
            "metadata[user_id]": user["id"],
            "metadata[tier]": tier.value,
            "subscription_data[metadata][user_id]": user["id"],
            "allow_promotion_codes": "true",
        }
        if user["stripe_customer_id"]:
            data["customer"] = user["stripe_customer_id"]
        else:
            data["customer_email"] = user["email"]
        return self._post("/checkout/sessions", data)["url"]

    def portal_url(self, user: dict) -> str:
        if not user["stripe_customer_id"]:
            raise HTTPException(400, "No billing account yet")
        return self._post("/billing_portal/sessions", {"customer": user["stripe_customer_id"], "return_url": self.s.public_base_url})["url"]


class MockBilling:
    """Development only: 'checkout' instantly activates the tier. Never enable in production."""

    name = "mock"

    def checkout_url(self, user: dict, tier: Tier) -> str:
        get_db().set_subscription(user["id"], tier.value, "active", "mock_sub", time.time() + 30 * 86400)
        return "/?checkout=success"

    def portal_url(self, user: dict) -> str:
        get_db().set_subscription(user["id"], Tier.FREE.value, "canceled")
        return "/?checkout=cancelled"


def get_billing() -> BillingProvider:
    mode = get_settings().billing_provider
    if mode == "stripe":
        return StripeBilling()
    if mode == "mock":
        return MockBilling()
    raise HTTPException(503, "Billing is not enabled on this instance")


# ---------------- webhooks ----------------

def verify_signature(raw: bytes, header: str, secret: str, tolerance: int = 300, now: float | None = None) -> bool:
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        t, v1 = parts["t"], [p.split("=", 1)[1] for p in header.split(",") if p.startswith("v1=")]
        if abs((now or time.time()) - int(t)) > tolerance:
            return False
        expected = hmac.new(secret.encode(), f"{t}.".encode() + raw, hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, sig) for sig in v1)
    except Exception:
        return False


def apply_event(event: dict) -> str:
    """Idempotently apply a Stripe event to local subscription state."""
    db = get_db()
    if db.seen_event(event["id"], event["type"]):
        return "duplicate"
    obj = event["data"]["object"]
    typ = event["type"]
    if typ == "checkout.session.completed":
        uid = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("user_id")
        if uid and obj.get("customer"):
            db.set_customer(uid, obj["customer"])
        tier = (obj.get("metadata") or {}).get("tier")
        if uid and tier in ("pro", "elite") and obj.get("payment_status") in ("paid", "no_payment_required"):
            db.set_subscription(uid, tier, "active", obj.get("subscription"))
        return "checkout"
    if typ in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
        uid = (obj.get("metadata") or {}).get("user_id")
        if not uid and obj.get("customer"):
            u = db.user_by_customer(obj["customer"])
            uid = u["id"] if u else None
        if not uid:
            return "unknown-user"
        if obj.get("customer"):
            db.set_customer(uid, obj["customer"])
        status = "canceled" if typ.endswith("deleted") else obj.get("status", "incomplete")
        item = ((obj.get("items") or {}).get("data") or [{}])[0]
        tier = plans.tier_for_price((item.get("price") or {}).get("id")) or Tier.FREE
        if status not in ACTIVE:
            tier = Tier.FREE
        db.set_subscription(uid, tier.value, status, obj.get("id"), obj.get("current_period_end"))
        return "subscription"
    if typ == "invoice.payment_failed":
        u = db.user_by_customer(obj.get("customer"))
        sub = db.subscription(u["id"]) if u else None
        if sub:
            db.set_subscription(u["id"], sub["tier"], "past_due")
        return "payment_failed"
    return "ignored"
