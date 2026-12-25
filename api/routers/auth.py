"""
Authentication Router:
There is no sign-in. Each browser gets a guest session on its first run, and the
token it stores is what gives access to its clips.
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import GuestSession, SubscriptionTier, User
from core.config import get_settings

router = APIRouter(prefix="/v1/auth", tags=["auth"])
security = HTTPBearer(auto_error=False)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    tier: str
    credit_balance: int


def create_access_token(user_id: str, expires_minutes: Optional[int] = None) -> str:
    settings = get_settings()
    exp = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.JWT_EXPIRE_MINUTES
    )
    return jwt.encode(
        {"sub": user_id, "exp": exp},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


async def get_current_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not creds:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    settings = get_settings()
    try:
        payload = jwt.decode(
            creds.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        user_id = payload.get("sub")
    except jwt.PyJWTError as err:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token"
        ) from err

    res = await db.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    # Accounts made with the old email sign-in were never verified, so their sessions end here
    if user.tier != SubscriptionTier.GUEST.value:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="This session has ended"
        )
    return user


def hash_client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    raw_ip = (fwd.split(",")[0].strip() if fwd else "") or (
        request.client.host if request.client else "unknown"
    )
    return hashlib.sha256(raw_ip.encode("utf-8")).hexdigest()


@router.post("/guest", response_model=AuthResponse)
async def start_guest_session(request: Request, db: AsyncSession = Depends(get_db)):
    """Start a guest session for a new browser."""
    guest_id = str(uuid.uuid4())
    # The column is required; ".invalid" is a reserved domain, so this is never a real address
    user = User(
        id=guest_id,
        email=f"{guest_id}@guest.invalid",
        tier=SubscriptionTier.GUEST.value,
        credit_balance=0,
    )
    db.add(user)
    db.add(GuestSession(ip_hash=hash_client_ip(request), cookie_id=guest_id))
    await db.commit()
    return AuthResponse(
        access_token=create_access_token(
            user.id, expires_minutes=get_settings().GUEST_TOKEN_EXPIRE_MINUTES
        ),
        user_id=user.id,
        email="",
        tier=user.tier,
        credit_balance=0,
    )


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)):
    return {
        "user_id": user.id,
        "email": "" if user.tier == SubscriptionTier.GUEST.value else user.email,
        "twitch_login": user.twitch_login,
        "tier": user.tier,
        "credit_balance": user.credit_balance,
    }
