"""
Atomic Credit Ledger & Cost Estimator Service.
Prevents double-spending, race conditions, and unpaid API burn via:
- Cost estimation scaled by VOD duration, scan mode, AI tier, and clip count
- Atomic RESERVE -> COMMIT / REFUND_PARTIAL / REFUND_FULL transactions
"""
import math
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.models_db import CreditLedger, LedgerEntryType, SubscriptionTier, User
from core.config import is_admin_email
from core.models import AIMode, ScanMode

TIER_MAX_VOD_HOURS = {
    SubscriptionTier.GUEST.value: 24.0,
    SubscriptionTier.FREE.value: 2.0,
    SubscriptionTier.CREATOR.value: 6.0,
    SubscriptionTier.PRO.value: 12.0,
}

# A custom search transcribes the whole video, so time and cost grow with its length
GUEST_MAX_CUSTOM_SEARCH_HOURS = 4.0

TIER_MAX_CLIPS = {
    SubscriptionTier.GUEST.value: 3,
    SubscriptionTier.FREE.value: 3,
    SubscriptionTier.CREATOR.value: 5,
    SubscriptionTier.PRO.value: 10,
}


class InsufficientCreditsError(Exception):
    """Raised when user lacks enough credits for the requested job."""


class TierLimitExceededError(Exception):
    """Raised when VOD duration or clip count exceeds the user's tier limit."""


def estimate_job_credits(
    duration_seconds: float,
    scan_mode: ScanMode,
    ai_mode: AIMode,
    max_clips: int,
    has_cached_transcript: bool = False,
) -> int:
    """
    Calculate upfront credit reservation for a clipping job.
    """
    hours = max(1, min(12, math.ceil(duration_seconds / 3600.0)))

    if has_cached_transcript:
        scan_cost = 2
    elif scan_mode == ScanMode.DEEP_FREEFORM:
        scan_cost = 2 * hours
    else:
        scan_cost = 1 * hours

    pro_upgrade = 2 if ai_mode == AIMode.PRO else 0
    render_cost = 2 * max(1, max_clips)
    return scan_cost + pro_upgrade + render_cost


def validate_tier_limits(tier: str, duration_seconds: float, max_clips: int, ai_mode: AIMode) -> None:
    """Enforce per-tier VOD duration, clip count, and Pro AI access guardrails."""
    max_hours = TIER_MAX_VOD_HOURS.get(tier, 2.0)
    if duration_seconds > max_hours * 3600.0 + 60.0:
        raise TierLimitExceededError(
            f"Videos can be up to {max_hours:.0f} hours long. Pick a shorter time window to scan part of it."
        )

    max_allowed_clips = TIER_MAX_CLIPS.get(tier, 3)
    if max_clips > max_allowed_clips:
        raise TierLimitExceededError(
            f"Max {max_allowed_clips} clips per job on '{tier}' tier."
        )

    if ai_mode == AIMode.PRO and tier in (
        SubscriptionTier.GUEST.value,
        SubscriptionTier.FREE.value,
    ):
        raise TierLimitExceededError("Pro AI Judge requires Creator or Pro tier.")


async def _get_locked_user(session: AsyncSession, user_id: str) -> User:
    stmt = select(User).where(User.id == user_id)
    if session.bind and session.bind.dialect.name != "sqlite":
        stmt = stmt.with_for_update()
    res = await session.execute(stmt)
    user = res.scalar_one_or_none()
    if not user:
        raise ValueError(f"User {user_id} not found")
    return user


async def grant_credits(
    session: AsyncSession,
    user_id: str,
    amount: int,
    entry_type: LedgerEntryType,
    description: str,
    idempotency_key: Optional[str] = None,
) -> int:
    """Idempotently add credits to a user's balance."""
    if amount <= 0:
        raise ValueError("Grant amount must be positive")

    if idempotency_key:
        existing = await session.execute(
            select(CreditLedger).where(CreditLedger.idempotency_key == idempotency_key)
        )
        if existing.scalar_one_or_none():
            user = await _get_locked_user(session, user_id)
            return user.credit_balance

    user = await _get_locked_user(session, user_id)
    user.credit_balance += amount
    session.add(
        CreditLedger(
            user_id=user.id,
            entry_type=entry_type.value,
            delta=amount,
            balance_after=user.credit_balance,
            description=description,
            idempotency_key=idempotency_key,
        )
    )
    await session.commit()
    return user.credit_balance


async def reserve_credits(
    session: AsyncSession,
    user_id: str,
    amount: int,
    job_id: str,
    description: str = "Job credit reservation",
) -> int:
    """Atomically deduct `amount` credits before queuing a job (free for guests and admin emails)."""
    if amount <= 0:
        raise ValueError("Reservation amount must be positive")

    user = await _get_locked_user(session, user_id)
    if user.tier == SubscriptionTier.GUEST.value or is_admin_email(user.email):
        return user.credit_balance

    if user.credit_balance < amount:
        raise InsufficientCreditsError(
            f"Need {amount} credits, available balance is {user.credit_balance}."
        )

    user.credit_balance -= amount
    session.add(
        CreditLedger(
            user_id=user.id,
            job_id=job_id,
            entry_type=LedgerEntryType.RESERVE.value,
            delta=-amount,
            balance_after=user.credit_balance,
            description=description,
        )
    )
    await session.commit()
    return user.credit_balance


async def refund_credits(
    session: AsyncSession,
    user_id: str,
    job_id: str,
    amount: int,
    full_refund: bool = False,
    description: str = "Unused job credits refunded",
) -> int:
    """Refund unused or failed job credits back to the user's ledger."""
    if amount <= 0:
        user = await _get_locked_user(session, user_id)
        return user.credit_balance

    entry_type = LedgerEntryType.REFUND_FULL if full_refund else LedgerEntryType.REFUND_PARTIAL
    idem_key = f"{entry_type.value}:{job_id}"

    existing = await session.execute(
        select(CreditLedger).where(CreditLedger.idempotency_key == idem_key)
    )
    if existing.scalar_one_or_none():
        user = await _get_locked_user(session, user_id)
        return user.credit_balance

    user = await _get_locked_user(session, user_id)
    user.credit_balance += amount
    session.add(
        CreditLedger(
            user_id=user.id,
            job_id=job_id,
            entry_type=entry_type.value,
            delta=amount,
            balance_after=user.credit_balance,
            description=description,
            idempotency_key=idem_key,
        )
    )
    await session.commit()
    return user.credit_balance
