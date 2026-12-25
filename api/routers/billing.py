"""
Billing Router:
- Stripe Checkout & Customer Portal
- Credit ledger history
- Stripe webhook listener
"""
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import CreditLedger, User
from api.routers.auth import get_current_user, require_account
from api.services.billing import (
    create_checkout_session,
    create_portal_session,
    handle_stripe_webhook,
)

router = APIRouter(tags=["billing"])


class CheckoutRequest(BaseModel):
    product_key: str  # creator_monthly | pro_monthly | topup_80 | topup_250


@router.post("/v1/billing/checkout")
async def start_checkout(body: CheckoutRequest, user: User = Depends(require_account)):
    try:
        url = create_checkout_session(user, body.product_key)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"checkout_url": url}


@router.post("/v1/billing/portal")
async def open_portal(user: User = Depends(get_current_user)):
    if not user.stripe_customer_id:
        raise HTTPException(status_code=400, detail="No Stripe customer linked to account")
    return {"portal_url": create_portal_session(user.stripe_customer_id)}


@router.get("/v1/billing/ledger")
async def get_ledger(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(CreditLedger)
        .where(CreditLedger.user_id == user.id)
        .order_by(CreditLedger.created_at.desc())
        .limit(50)
    )
    entries = res.scalars().all()
    return {
        "credit_balance": user.credit_balance,
        "tier": user.tier,
        "entries": [
            {
                "id": e.id,
                "entry_type": e.entry_type,
                "delta": e.delta,
                "balance_after": e.balance_after,
                "description": e.description,
                "created_at": e.created_at.isoformat(),
            }
            for e in entries
        ],
    }


@router.post("/v1/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str = Header(alias="Stripe-Signature"),
    db: AsyncSession = Depends(get_db),
):
    payload = await request.body()
    try:
        result = await handle_stripe_webhook(db, payload, stripe_signature)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Webhook error: {e}") from e
    return {"status": result}
