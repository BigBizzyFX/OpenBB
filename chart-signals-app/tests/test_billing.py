import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import access, auth, billing
from app.billing import providers
from app.config import Settings
from app.main import app


@pytest.fixture()
def pub(monkeypatch, tmp_path):
    s = Settings(app_mode="public", db_path=tmp_path / "t.db", secret_key="k" * 32, billing_provider="mock",
                 stripe_secret_key="sk_test_x", stripe_webhook_secret="whsec_test", stripe_price_pro="price_pro", stripe_price_elite="price_elite")
    for mod in (access, auth, providers, __import__("app.db", fromlist=["x"]), __import__("app.routes_account", fromlist=["x"]), __import__("app.billing.plans", fromlist=["x"]), __import__("app.main", fromlist=["x"])):
        monkeypatch.setattr(mod, "get_settings", lambda s=s: s, raising=False)
    monkeypatch.setattr(access, "directory", auth.SqliteDirectory())
    monkeypatch.setattr(access, "usage", auth.SqliteUsage())
    auth._attempts.clear()
    return TestClient(app), s


def _signup(c, email="a@example.com"):
    r = c.post("/api/auth/signup", json={"email": email, "password": "correct horse battery", "accept_terms": True})
    assert r.status_code == 200, r.text


def test_password_hashing_and_tokens():
    h = auth.hash_password("hunter2hunter2")
    assert auth.verify_password("hunter2hunter2", h) and not auth.verify_password("wrong", h)
    tok = auth.make_token("u_1")
    assert auth.read_token(tok) == "u_1" and auth.read_token(tok[:-2] + "00") is None and auth.read_token(auth.make_token("u_1", ttl=-5)) is None


def test_signup_requires_terms_and_strong_password(pub):
    c, _ = pub
    assert c.post("/api/auth/signup", json={"email": "a@example.com", "password": "correct horse battery", "accept_terms": False}).status_code == 400
    assert c.post("/api/auth/signup", json={"email": "a@example.com", "password": "short", "accept_terms": True}).status_code == 400
    _signup(c)
    assert c.post("/api/auth/signup", json={"email": "a@example.com", "password": "correct horse battery", "accept_terms": True}).status_code == 409


def test_login_logout_and_session(pub):
    c, _ = pub
    _signup(c)
    assert c.get("/api/me").json()["authenticated"]
    c.post("/api/auth/logout")
    c.cookies.clear()
    assert not c.get("/api/me").json()["authenticated"]
    assert c.post("/api/auth/login", json={"email": "a@example.com", "password": "nope nope nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "a@example.com", "password": "correct horse battery"}).status_code == 200
    assert c.get("/api/me").json()["email"] == "a@example.com"


def test_mock_checkout_upgrades_tier_and_unlocks_markets(pub):
    c, _ = pub
    _signup(c)
    assert c.get("/api/me").json()["tier"] == "free"
    assert c.get("/api/signals/AAPL").status_code == 403
    r = c.post("/api/billing/checkout", json={"tier": "pro"})
    assert r.status_code == 200 and r.json()["url"].startswith("/?checkout")
    me = c.get("/api/me").json()
    assert me["tier"] == "pro" and "stock" in me["entitlements"]["asset_classes"]
    assert c.post("/api/billing/checkout", json={"tier": "free"}).status_code == 400
    c.post("/api/billing/portal")
    assert c.get("/api/me").json()["tier"] == "free"


def test_checkout_requires_login(pub):
    c, _ = pub
    assert c.post("/api/billing/checkout", json={"tier": "pro"}).status_code == 401


def test_stripe_checkout_request_shape(pub, monkeypatch):
    c, s = pub
    object.__setattr__(s, "billing_provider", "stripe")
    seen = {}

    def fake_post(url, data=None, headers=None, timeout=None):
        seen.update(url=url, data=data, headers=headers)
        return httpx.Response(200, json={"url": "https://checkout.stripe.com/c/pay/cs_test_1"})

    monkeypatch.setattr(providers.httpx, "post", fake_post)
    _signup(c)
    r = c.post("/api/billing/checkout", json={"tier": "elite"})
    assert r.json()["url"].startswith("https://checkout.stripe.com/")
    assert seen["url"].endswith("/checkout/sessions") and seen["headers"]["Authorization"] == "Bearer sk_test_x"
    d = seen["data"]
    assert d["mode"] == "subscription" and d["line_items[0][price]"] == "price_elite" and d["customer_email"] == "a@example.com"
    assert d["metadata[tier]"] == "elite" and d["client_reference_id"].startswith("u_")


def _event(eid, typ, obj):
    return {"id": eid, "type": typ, "data": {"object": obj}}


def _post_event(c, s, ev, ts=None):
    raw = json.dumps(ev).encode()
    t = str(int(ts or time.time()))
    sig = hmac.new(s.stripe_webhook_secret.encode(), t.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return c.post("/api/billing/webhook", content=raw, headers={"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"})


def test_webhook_rejects_bad_or_stale_signatures(pub):
    c, s = pub
    ev = _event("evt_1", "invoice.payment_failed", {"customer": "cus_x"})
    assert c.post("/api/billing/webhook", content=json.dumps(ev), headers={"stripe-signature": "t=1,v1=bad"}).status_code == 400
    assert _post_event(c, s, ev, ts=time.time() - 3600).status_code == 400
    assert _post_event(c, s, ev).status_code == 200


def test_webhook_subscription_lifecycle_is_idempotent(pub):
    c, s = pub
    _signup(c)
    uid = auth.read_token(c.cookies.get(auth.COOKIE))
    sub = {"id": "sub_1", "customer": "cus_1", "status": "active", "metadata": {"user_id": uid}, "current_period_end": 2000000000,
           "items": {"data": [{"price": {"id": "price_pro"}}]}}
    assert _post_event(c, s, _event("e1", "customer.subscription.created", sub)).json()["result"] == "subscription"
    assert c.get("/api/me").json()["tier"] == "pro"
    assert _post_event(c, s, _event("e1", "customer.subscription.created", sub)).json()["result"] == "duplicate"
    sub2 = {**sub, "items": {"data": [{"price": {"id": "price_elite"}}]}}
    _post_event(c, s, _event("e2", "customer.subscription.updated", sub2))
    assert c.get("/api/me").json()["tier"] == "elite"
    _post_event(c, s, _event("e3", "invoice.payment_failed", {"customer": "cus_1"}))
    assert c.get("/api/me").json()["tier"] == "elite"  # grace while Stripe retries
    _post_event(c, s, _event("e4", "customer.subscription.updated", {**sub2, "status": "unpaid"}))
    assert c.get("/api/me").json()["tier"] == "free"
    _post_event(c, s, _event("e5", "customer.subscription.updated", sub))
    _post_event(c, s, _event("e6", "customer.subscription.deleted", sub))
    assert c.get("/api/me").json()["tier"] == "free"


def test_billing_disabled_in_private_mode():
    c = TestClient(app)
    assert c.post("/api/auth/signup", json={"email": "a@example.com", "password": "correct horse battery", "accept_terms": True}).status_code == 404
    assert c.get("/api/billing/plans").json()["enabled"] is False
