"""Email/password accounts with signed, HttpOnly session cookies. Used only in APP_MODE=public."""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import time

from fastapi import HTTPException, Request, Response

from .access import Tier, User
from .config import get_settings
from .db import get_db

log = logging.getLogger(__name__)
COOKIE = "sl_session"
SESSION_SECONDS = 14 * 24 * 3600
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_dev_key = secrets.token_bytes(32)
_attempts: dict[str, list[float]] = {}


def _key() -> bytes:
    k = get_settings().secret_key
    if k:
        return k.encode()
    if get_settings().app_mode == "public":
        log.warning("SECRET_KEY is not set: using a per-process key; sessions reset on restart. Set SECRET_KEY in production.")
    return _dev_key


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(h))
    except Exception:
        return False


def make_token(uid: str, ttl: int = SESSION_SECONDS) -> str:
    body = f"{uid}.{int(time.time()) + ttl}"
    sig = hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_token(tok: str | None) -> str | None:
    if not tok:
        return None
    try:
        uid, exp, sig = tok.rsplit(".", 2)
        good = hmac.new(_key(), f"{uid}.{exp}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, good) and int(exp) > time.time():
            return uid
    except Exception:
        pass
    return None


def tier_for_user(uid: str) -> Tier:
    sub = get_db().subscription(uid)
    if sub and sub["status"] in ("active", "trialing", "past_due"):
        try:
            return Tier(sub["tier"])
        except ValueError:
            return Tier.FREE
    return Tier.FREE


def set_session(resp: Response, uid: str) -> None:
    resp.set_cookie(COOKIE, make_token(uid), max_age=SESSION_SECONDS, httponly=True, samesite="lax", secure=get_settings().public_base_url.startswith("https"))


def _throttle(key: str, limit: int = 8, window: int = 600) -> None:
    now = time.time()
    hits = [t for t in _attempts.get(key, []) if now - t < window]
    if len(hits) >= limit:
        raise HTTPException(429, "Too many attempts. Try again later.")
    hits.append(now)
    _attempts[key] = hits


def signup(request: Request, email: str, password: str, accept_terms: bool) -> str:
    email = email.strip().lower()
    _throttle("signup:" + (request.client.host if request.client else "?"))
    if not accept_terms:
        raise HTTPException(400, "You must accept the terms and the disclaimer")
    if not EMAIL_RE.match(email) or len(password) < 10:
        raise HTTPException(400, "Enter a valid email and a password of at least 10 characters")
    db = get_db()
    if db.user_by_email(email):
        raise HTTPException(409, "An account with this email already exists")
    uid = "u_" + secrets.token_hex(8)
    db.create_user(uid, email, hash_password(password))
    return uid


def login(request: Request, email: str, password: str) -> str:
    email = email.strip().lower()
    _throttle("login:" + email + ":" + (request.client.host if request.client else "?"))
    u = get_db().user_by_email(email)
    if not u or not verify_password(password, u["pw_hash"]):
        raise HTTPException(401, "Invalid email or password")
    return u["id"]


class SqliteDirectory:
    """UserDirectory for public mode: signed-in users get their subscription tier; visitors are anonymous FREE."""

    def resolve(self, request: Request) -> User | None:
        uid = read_token(request.cookies.get(COOKIE))
        if uid and get_db().user(uid):
            return User(id=uid, tier=tier_for_user(uid))
        return User(id="anon:" + (request.client.host if request.client else "?"), tier=Tier.FREE)


class SqliteUsage:
    def count(self, user_id: str, key: str) -> int:
        return get_db().usage_count(user_id, key)

    def incr(self, user_id: str, key: str) -> int:
        return get_db().usage_incr(user_id, key)
