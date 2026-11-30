"""
Authentication Router:
- JWT token creation & current-user dependency
- Email/dev signup with idempotent 10-credit Starter grant
- Twitch OAuth callback exchange
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import LedgerEntryType, SubscriptionTier, User
from api.services.credits import grant_credits
from core.config import get_settings, is_admin_email

router = APIRouter(prefix="/v1/auth", tags=["auth"])
security = HTTPBearer(auto_error=False)


class DevLoginRequest(BaseModel):
    email: EmailStr


class TwitchCallbackRequest(BaseModel):
    code: str
    redirect_uri: Optional[str] = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    tier: str
    credit_balance: int


def create_access_token(user_id: str) -> str:
    settings = get_settings()
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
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
    return user


async def _get_or_create_user(
    db: AsyncSession,
    email: str,
    twitch_user_id: Optional[str] = None,
    twitch_login: Optional[str] = None,
) -> User:
    res = await db.execute(select(User).where(User.email == email))
    user = res.scalar_one_or_none()
    if not user:
        admin = is_admin_email(email)
        user = User(
            email=email,
            twitch_user_id=twitch_user_id,
            twitch_login=twitch_login,
            tier=SubscriptionTier.PRO.value if admin else SubscriptionTier.FREE.value,
            credit_balance=0,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        await grant_credits(
            session=db,
            user_id=user.id,
            amount=999999 if admin else 10,
            entry_type=LedgerEntryType.STARTER_GRANT,
            description="Admin unlimited credits" if admin else "Free Starter pack (10 credits)",
            idempotency_key=f"starter:{user.id}",
        )
        await db.refresh(user)
    elif is_admin_email(user.email) and (user.tier != SubscriptionTier.PRO.value or user.credit_balance < 999999):
        user.tier = SubscriptionTier.PRO.value
        user.credit_balance = max(user.credit_balance, 999999)
        await db.commit()
        await db.refresh(user)
    return user


@router.post("/login", response_model=AuthResponse)
async def login_or_register(body: DevLoginRequest, db: AsyncSession = Depends(get_db)):
    """Sign in or register by email (grants 10 starter credits on first signup)."""
    user = await _get_or_create_user(db, email=body.email)
    return AuthResponse(
        access_token=create_access_token(user.id),
        user_id=user.id,
        email=user.email,
        tier=user.tier,
        credit_balance=user.credit_balance,
    )


@router.post("/twitch/callback", response_model=AuthResponse)
async def twitch_oauth_callback(body: TwitchCallbackRequest, db: AsyncSession = Depends(get_db)):
    """Exchange Twitch OAuth authorization code for a TwitchVision JWT."""
    settings = get_settings()
    if not settings.TWITCH_CLIENT_ID or not settings.TWITCH_CLIENT_SECRET:
        raise HTTPException(status_code=501, detail="Twitch OAuth is not configured")

    async with httpx.AsyncClient(timeout=15) as client:
        tok_resp = await client.post(
            "https://id.twitch.tv/oauth2/token",
            data={
                "client_id": settings.TWITCH_CLIENT_ID,
                "client_secret": settings.TWITCH_CLIENT_SECRET,
                "code": body.code,
                "grant_type": "authorization_code",
                "redirect_uri": body.redirect_uri or settings.TWITCH_REDIRECT_URI,
            },
        )
        if tok_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Twitch OAuth token exchange failed")
        access_token = tok_resp.json()["access_token"]

        user_resp = await client.get(
            "https://api.twitch.tv/helix/users",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Client-Id": settings.TWITCH_CLIENT_ID,
            },
        )
        if user_resp.status_code != 200 or not user_resp.json().get("data"):
            raise HTTPException(status_code=400, detail="Failed to fetch Twitch profile")
        profile = user_resp.json()["data"][0]

    email = profile.get("email") or f"{profile['login']}@users.twitch.local"
    user = await _get_or_create_user(
        db,
        email=email,
        twitch_user_id=profile["id"],
        twitch_login=profile["login"],
    )
    return AuthResponse(
        access_token=create_access_token(user.id),
        user_id=user.id,
        email=user.email,
        tier=user.tier,
        credit_balance=user.credit_balance,
    )


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)):
    return {
        "user_id": user.id,
        "email": user.email,
        "twitch_login": user.twitch_login,
        "tier": user.tier,
        "credit_balance": user.credit_balance,
    }
