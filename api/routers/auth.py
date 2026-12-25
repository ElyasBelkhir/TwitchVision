"""
Authentication Router:
- JWT token creation & current-user dependency
- Email sign-in links, with an idempotent 10-credit Starter grant
- Twitch OAuth callback exchange
"""
import asyncio
import hashlib
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import (
    Clip,
    GuestSession,
    Job,
    LedgerEntryType,
    SignInLink,
    SubscriptionTier,
    User,
)
from api.services.credits import grant_credits
from api.services.email import send_sign_in_email
from core.config import get_settings, is_admin_email

router = APIRouter(prefix="/v1/auth", tags=["auth"])
security = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)

SIGN_IN_LINK_TTL = timedelta(minutes=15)
MAX_LINKS_PER_HOUR = 5


class LoginRequest(BaseModel):
    email: EmailStr


class VerifyLinkRequest(BaseModel):
    token: str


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
    return user


def hash_client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    raw_ip = (fwd.split(",")[0].strip() if fwd else "") or (
        request.client.host if request.client else "unknown"
    )
    return hashlib.sha256(raw_ip.encode("utf-8")).hexdigest()


async def require_account(user: User = Depends(get_current_user)) -> User:
    """Like get_current_user, but rejects guests."""
    if user.tier == SubscriptionTier.GUEST.value:
        raise HTTPException(status_code=403, detail="Sign in to use this feature.")
    return user


async def _move_guest_work(
    db: AsyncSession, creds: Optional[HTTPAuthorizationCredentials], user: User
) -> None:
    """On sign-in, hand the current guest's jobs and clips to the account."""
    if not creds:
        return
    try:
        guest = await get_current_user(creds, db)
    except HTTPException:
        return
    if guest.tier != SubscriptionTier.GUEST.value or guest.id == user.id:
        return
    await db.execute(update(Job).where(Job.user_id == guest.id).values(user_id=user.id))
    await db.execute(update(Clip).where(Clip.user_id == guest.id).values(user_id=user.id))
    await db.commit()


async def _get_or_create_user(
    db: AsyncSession,
    email: str,
    twitch_user_id: Optional[str] = None,
    twitch_login: Optional[str] = None,
) -> User:
    res = await db.execute(select(User).where(func.lower(User.email) == email.lower()).limit(1))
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


@router.post("/guest", response_model=AuthResponse)
async def start_guest_session(request: Request, db: AsyncSession = Depends(get_db)):
    """Create a guest so people can clip without signing up."""
    guest_id = str(uuid.uuid4())
    # ".invalid" is a reserved domain, so the email sign-in form can never match a guest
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


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@router.post("/login", status_code=202)
async def send_sign_in_link(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    """Email a one-time sign-in link. No account is created until the link is opened."""
    email = body.email.strip().lower()
    now = datetime.now(timezone.utc)
    recent = await db.scalar(
        select(func.count(SignInLink.token_hash)).where(
            SignInLink.email == email, SignInLink.created_at >= now - timedelta(hours=1)
        )
    )
    if recent >= MAX_LINKS_PER_HOUR:
        raise HTTPException(
            status_code=429, detail="Too many sign-in emails. Check your inbox or try again later."
        )

    token = secrets.token_urlsafe(32)
    db.add(
        SignInLink(token_hash=_hash_token(token), email=email, expires_at=now + SIGN_IN_LINK_TTL)
    )
    await db.commit()
    # In the fragment, so the token never reaches server logs
    link = f"{get_settings().FRONTEND_URL.rstrip('/')}/signin#token={token}"
    try:
        await asyncio.to_thread(send_sign_in_email, email, link)
    except Exception as err:
        logger.error("Could not send sign-in email: %s", err)
        raise HTTPException(
            status_code=503, detail="We can't send sign-in emails right now. Try again later."
        ) from err
    return {"sent": True}


@router.post("/login/verify", response_model=AuthResponse)
async def verify_sign_in_link(
    body: VerifyLinkRequest,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
):
    """Trade a sign-in link for a session (grants 10 starter credits on first sign-in)."""
    # One conditional UPDATE, so two requests can't both use the link
    email = await db.scalar(
        update(SignInLink)
        .where(
            SignInLink.token_hash == _hash_token(body.token),
            SignInLink.used.is_(False),
            SignInLink.expires_at > datetime.now(timezone.utc),
        )
        .values(used=True)
        .returning(SignInLink.email)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if not email:
        raise HTTPException(
            status_code=400, detail="This sign-in link has expired or was already used."
        )
    user = await _get_or_create_user(db, email=email)
    await _move_guest_work(db, creds, user)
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
        "email": "" if user.tier == SubscriptionTier.GUEST.value else user.email,
        "twitch_login": user.twitch_login,
        "tier": user.tier,
        "credit_balance": user.credit_balance,
    }
