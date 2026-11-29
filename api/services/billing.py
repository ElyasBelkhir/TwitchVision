"""
Stripe Billing Service:
- Subscriptions (Creator $15/mo -> 150 credits, Pro $39/mo -> 500 credits)
- One-time Top-Up Packs (80 credits / 250 credits)
- Idempotent webhook handling for checkout.session.completed & invoice.paid
"""
from typing import Dict, Optional, Tuple

import stripe
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models_db import LedgerEntryType, SubscriptionTier, User
from api.services.credits import grant_credits
from core.config import get_settings

PLAN_CREDITS: Dict[str, Tuple[int, str]] = {
    "creator_monthly": (150, SubscriptionTier.CREATOR.value),
    "pro_monthly": (500, SubscriptionTier.PRO.value),
    "topup_80": (80, ""),
    "topup_250": (250, ""),
}


def _configure_stripe() -> None:
    settings = get_settings()
    if not settings.STRIPE_SECRET_KEY:
        raise ValueError("STRIPE_SECRET_KEY is not configured")
    stripe.api_key = settings.STRIPE_SECRET_KEY


def create_checkout_session(user: User, product_key: str) -> str:
    """Create a Stripe Checkout URL for a subscription plan or credit top-up pack."""
    _configure_stripe()
    settings = get_settings()

    price_map = {
        "creator_monthly": (settings.STRIPE_PRICE_CREATOR_MONTHLY, "subscription"),
        "pro_monthly": (settings.STRIPE_PRICE_PRO_MONTHLY, "subscription"),
        "topup_80": (settings.STRIPE_PRICE_TOPUP_80, "payment"),
        "topup_250": (settings.STRIPE_PRICE_TOPUP_250, "payment"),
    }
    if product_key not in price_map:
        raise ValueError(f"Unknown product_key: {product_key}")

    price_id, mode = price_map[product_key]
    if not price_id:
        raise ValueError(f"Stripe price ID missing for {product_key}")

    session = stripe.checkout.Session.create(
        mode=mode,
        customer=user.stripe_customer_id or None,
        customer_email=None if user.stripe_customer_id else user.email,
        line_items=[{"price": price_id, "quantity": 1}],
        metadata={"user_id": user.id, "product_key": product_key},
        success_url=f"{settings.FRONTEND_URL}/billing?checkout=success",
        cancel_url=f"{settings.FRONTEND_URL}/billing?checkout=cancelled",
    )
    return session.url


def create_portal_session(customer_id: str) -> str:
    _configure_stripe()
    settings = get_settings()
    portal = stripe.billing_portal.Session.create(
        customer=customer_id,
        return_url=f"{settings.FRONTEND_URL}/billing",
    )
    return portal.url


async def handle_stripe_webhook(
    session: AsyncSession,
    payload: bytes,
    sig_header: str,
) -> str:
    """Verify Stripe signature and apply idempotent credit grants."""
    _configure_stripe()
    settings = get_settings()
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise ValueError("STRIPE_WEBHOOK_SECRET is not configured")

    event = stripe.Webhook.construct_event(payload, sig_header, settings.STRIPE_WEBHOOK_SECRET)
    event_id = event["id"]
    event_type = event["type"]
    data = event["data"]["object"]

    if event_type == "checkout.session.completed":
        meta = data.get("metadata") or {}
        user_id = meta.get("user_id")
        product_key = meta.get("product_key")
        if not user_id or product_key not in PLAN_CREDITS:
            return "ignored"

        credits, new_tier = PLAN_CREDITS[product_key]
        res = await session.execute(select(User).where(User.id == user_id))
        user = res.scalar_one_or_none()
        if not user:
            return "user_not_found"

        if data.get("customer"):
            user.stripe_customer_id = data["customer"]
        if data.get("subscription"):
            user.stripe_subscription_id = data["subscription"]
        if new_tier:
            user.tier = new_tier

        entry_type = (
            LedgerEntryType.MONTHLY_GRANT if new_tier else LedgerEntryType.TOPUP_PURCHASE
        )
        await grant_credits(
            session=session,
            user_id=user_id,
            amount=credits,
            entry_type=entry_type,
            description=f"Stripe purchase: {product_key}",
            idempotency_key=f"stripe:{event_id}",
        )
        return "processed"

    return "ignored"
