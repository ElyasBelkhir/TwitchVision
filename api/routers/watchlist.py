"""
Live Auto-Clipper Watchlist & Twitch EventSub Router (v2.3).
"""
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import ChannelWatch, Job, JobStatus, User
from api.routers.auth import get_current_user, require_account
from api.routers.jobs import _dispatch_worker
from core.config import get_settings
from core.ingest import extract_channel_login
from core.models import AIMode, PromptPreset
from workers.live_watcher import verify_eventsub_signature

router = APIRouter(tags=["watchlist"])


class WatchCreateRequest(BaseModel):
    channel: str
    preset: PromptPreset = PromptPreset.FUNNIEST
    ai_mode: AIMode = AIMode.STANDARD
    max_clips_per_stream: int = Field(default=3, ge=1, le=10)
    cooldown_minutes: int = Field(default=10, ge=5, le=60)
    discord_webhook_url: Optional[str] = None


@router.get("/v1/watchlist")
async def list_watchlist(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(ChannelWatch)
        .where(ChannelWatch.user_id == user.id)
        .order_by(ChannelWatch.created_at.desc())
    )
    items = res.scalars().all()
    return [
        {
            "id": w.id,
            "channel_login": w.channel_login,
            "preset": w.preset,
            "ai_mode": w.ai_mode,
            "max_clips_per_stream": w.max_clips_per_stream,
            "cooldown_minutes": w.cooldown_minutes,
            "discord_webhook_url": w.discord_webhook_url,
            "enabled": w.enabled,
            "created_at": w.created_at.isoformat(),
        }
        for w in items
    ]


@router.post("/v1/watchlist", status_code=201)
async def add_watch_channel(
    body: WatchCreateRequest,
    user: User = Depends(require_account),
    db: AsyncSession = Depends(get_db),
):
    login = extract_channel_login(body.channel) or body.channel.strip().lower().lstrip("@")
    if not login or "/" in login:
        raise HTTPException(status_code=400, detail="Invalid Twitch channel name or URL")

    watch = ChannelWatch(
        user_id=user.id,
        channel_login=login,
        preset=body.preset.value,
        ai_mode=body.ai_mode.value,
        max_clips_per_stream=body.max_clips_per_stream,
        cooldown_minutes=body.cooldown_minutes,
        discord_webhook_url=body.discord_webhook_url,
        enabled=True,
    )
    db.add(watch)
    await db.commit()
    await db.refresh(watch)
    return {"id": watch.id, "channel_login": watch.channel_login, "enabled": watch.enabled}


@router.delete("/v1/watchlist/{watch_id}")
async def remove_watch_channel(
    watch_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(ChannelWatch).where(ChannelWatch.id == watch_id, ChannelWatch.user_id == user.id)
    )
    watch = res.scalar_one_or_none()
    if not watch:
        raise HTTPException(status_code=404, detail="Watch entry not found")
    await db.delete(watch)
    await db.commit()
    return {"deleted": watch_id}


@router.post("/v1/webhooks/twitch-eventsub")
async def twitch_eventsub_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    message_id: str = Header(default="", alias="Twitch-Eventsub-Message-Id"),
    timestamp: str = Header(default="", alias="Twitch-Eventsub-Message-Timestamp"),
    signature: str = Header(default="", alias="Twitch-Eventsub-Message-Signature"),
    message_type: str = Header(default="", alias="Twitch-Eventsub-Message-Type"),
):
    """Handle Twitch EventSub verification challenges and `stream.online` triggers."""
    body = await request.body()
    settings = get_settings()
    if settings.TWITCH_EVENTSUB_SECRET:
        if not verify_eventsub_signature(
            settings.TWITCH_EVENTSUB_SECRET, message_id, timestamp, body, signature
        ):
            raise HTTPException(status_code=403, detail="Invalid EventSub signature")

    payload = await request.json()
    if message_type == "webhook_callback_verification":
        return Response(content=payload.get("challenge", ""), media_type="text/plain")

    sub_type = (payload.get("subscription") or {}).get("type")
    if sub_type == "stream.online":
        channel_login = ((payload.get("event") or {}).get("broadcaster_user_login") or "").lower()
        if channel_login:
            res = await db.execute(
                select(ChannelWatch).where(
                    ChannelWatch.channel_login == channel_login,
                    ChannelWatch.enabled.is_(True),
                )
            )
            watches = res.scalars().all()
            for w in watches:
                job = Job(
                    user_id=w.user_id,
                    vod_id=f"live_{channel_login}",
                    vod_url=f"https://www.twitch.tv/{channel_login}",
                    vod_duration_seconds=1800.0,
                    preset=w.preset,
                    ai_mode=w.ai_mode,
                    scan_mode="preset_hype",
                    max_clips=w.max_clips_per_stream,
                    lookback_minutes=30,
                    status=JobStatus.QUEUED.value,
                    stage="queued",
                    progress_percent=0,
                )
                db.add(job)
                await db.flush()
                background_tasks.add_task(_dispatch_worker, job.id)
            await db.commit()
    return {"status": "ok"}
