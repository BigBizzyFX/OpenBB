"""Billing seam. Intentionally unimplemented.

When monetisation is added, implement `BillingProvider` (e.g. a Stripe adapter) and:
  1. create the checkout/portal session endpoints,
  2. handle provider webhooks and persist subscription state,
  3. make `access.UserDirectory.resolve` return the user's tier from that state.
No other module imports a payment SDK.
"""
from __future__ import annotations

from typing import Protocol

from .access import Tier


class BillingProvider(Protocol):
    def create_checkout_url(self, user_id: str, tier: Tier, success_url: str, cancel_url: str) -> str: ...
    def create_portal_url(self, user_id: str, return_url: str) -> str: ...
    def tier_for(self, user_id: str) -> Tier: ...


class NotConfigured:
    def create_checkout_url(self, *a, **k) -> str:
        raise NotImplementedError("Billing is not enabled in this build")

    create_portal_url = create_checkout_url

    def tier_for(self, user_id: str) -> Tier:
        return Tier.FREE


billing: BillingProvider = NotConfigured()
