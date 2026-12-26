"""
Clips Router:
- List user's generated clips with presigned Cloudflare R2 URLs
- Serve a clip's MP4 to the web app, for the phone share menu
- Submit thumbs up/down feedback
- Trim & Re-Render clip with custom bounds, hook caption, and caption style (1 credit)
- Push clip directly to a Discord webhook
"""
import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import Clip, Job, User, VodCache
from api.routers.auth import get_current_user
from api.services.credits import InsufficientCreditsError, reserve_credits
from api.services.notifications import send_discord_clip_webhook
from api.services.storage import R2Storage
from core.config import is_admin_email
from core.ingest import download_youtube_media, extract_hls_segment, fetch_vod_metadata
from core.models import CaptionStyle

router = APIRouter(prefix="/v1/clips", tags=["clips"])
logger = logging.getLogger(__name__)

# The worker gives up after 5 minutes, so a re-render still "running" after this is lost
RERENDER_TIMEOUT = timedelta(minutes=8)


class FeedbackRequest(BaseModel):
    rating: int  # 1 or -1


class UpdateClipRequest(BaseModel):
    hook_caption: str = Field(min_length=1, max_length=240)


class CaptionWord(BaseModel):
    word: str = Field(min_length=1, max_length=60)
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)


class RerenderRequest(BaseModel):
    start_time: float = Field(ge=0.0)
    end_time: float = Field(gt=0.0)
    hook_caption: Optional[str] = Field(default=None, max_length=240)
    caption_style: CaptionStyle = CaptionStyle.BOLD_YELLOW
    show_hook_banner: bool = False
    layout_mode: str = "cam_game"
    # Corrected caption text. Left out, the captions stay as they are.
    captions: Optional[list[CaptionWord]] = Field(default=None, max_length=1500)


class DiscordPushRequest(BaseModel):
    webhook_url: str


def _file_name(channel: Optional[str], rank: int) -> str:
    prefix = re.sub(r"[^A-Za-z0-9_-]+", "_", channel or "").strip("_")
    return f"{prefix}_clip_{rank}.mp4" if prefix else f"clip_{rank}.mp4"


def _dispatch_rerender(clip_id: str, render_id: str, request: dict) -> None:
    import modal

    fn = modal.Function.from_name("twitchvision-worker", "rerender_clip_job")
    fn.spawn(
        clip_id,
        request["start_time"],
        request["end_time"],
        request["hook_caption"],
        request["caption_style"],
        request["show_hook_banner"],
        request["layout_mode"],
        captions=request["captions"],
        render_id=render_id,
    )


def _render_state(signals: Optional[dict]) -> Optional[dict]:
    """The re-render in progress or failed, if any, with what was asked so it can be retried."""
    render = (signals or {}).get("render")
    if not render:
        return None
    status, error = render["status"], render.get("error")
    age = datetime.now(timezone.utc) - datetime.fromisoformat(render["started_at"])
    if status == "rendering" and age > RERENDER_TIMEOUT:
        status, error = "failed", "This took too long."
    return {"status": status, "error": error, "request": render["request"]}


async def _own_clip(
    clip_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Clip:
    res = await db.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    clip = res.scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip


@router.get("")
async def list_clips(
    job_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Clip, Job.preset, Job.custom_prompt, VodCache.channel, VodCache.title)
        .outerjoin(Job, Clip.job_id == Job.id)
        .outerjoin(VodCache, Clip.vod_id == VodCache.vod_id)
        .where(Clip.user_id == user.id)
        .order_by(Clip.created_at.desc())
    )
    if job_id:
        stmt = stmt.where(Clip.job_id == job_id)
    res = await db.execute(stmt)
    rows = res.all()
    storage = R2Storage()

    return [
        {
            "search": custom_prompt or "",
            "scores": {
                "visual": c.visual_score,
                "audio": c.audio_score,
                "shareability": c.virality_score,
            },
            "peak": (c.signals_json or {}).get("peak"),
            "captions": ((c.signals_json or {}).get("captions") or {}).get("words"),
            "layout_mode": (c.signals_json or {}).get("layout") or "cam_game",
            "version": (c.signals_json or {}).get("version"),
            "render": _render_state(c.signals_json),
            "link_expires_seconds": storage.ttl,
            "id": c.id,
            "job_id": c.job_id,
            "vod_id": c.vod_id,
            "streamer": channel or "",
            "vod_title": title or "",
            "preset": preset or "",
            "rank": c.rank,
            "start_time": c.start_time,
            "end_time": c.end_time,
            "duration_seconds": c.duration_seconds,
            "overall_score": c.overall_score,
            "confidence": c.confidence,
            "intent_match_score": c.intent_match_score,
            "hook_caption": c.hook_caption,
            "proof_of_humor": c.proof_of_humor,
            "transcription": c.transcription,
            "caption_style": getattr(c, "caption_style", "bold_yellow"),
            "video_url": storage.presigned_url(c.r2_key),
            "download_url": storage.presigned_url(
                c.r2_key, download_name=_file_name(channel, c.rank)
            ),
            "thumbnail_url": storage.presigned_url(c.thumbnail_r2_key) if c.thumbnail_r2_key else None,
            "user_feedback": c.user_feedback,
        }
        for c, preset, custom_prompt, channel, title in rows
    ]


@router.get("/{clip_id}/file")
def get_clip_file(clip: Clip = Depends(_own_clip)):
    """The clip's MP4. The share menu needs the file itself, which a page can't read from R2."""
    try:
        chunks, size = R2Storage().stream(clip.r2_key)
    except Exception as e:
        raise HTTPException(status_code=502, detail="Could not load the clip file") from e
    return StreamingResponse(
        chunks, media_type="video/mp4", headers={"Content-Length": str(size)}
    )


@router.post("/{clip_id}/feedback")
async def submit_feedback(
    clip_id: str,
    body: FeedbackRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.rating not in (-1, 1):
        raise HTTPException(status_code=400, detail="rating must be 1 or -1")
    res = await db.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    clip = res.scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    clip.user_feedback = body.rating
    await db.commit()
    return {"clip_id": clip.id, "user_feedback": clip.user_feedback}


@router.patch("/{clip_id}")
async def update_clip(
    clip_id: str,
    body: UpdateClipRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update a clip's editable metadata (e.g. hook title) without re-rendering."""
    res = await db.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    clip = res.scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    clip.hook_caption = body.hook_caption.strip()
    await db.commit()
    return {"id": clip.id, "hook_caption": clip.hook_caption}


@router.post("/{clip_id}/rerender")
async def rerender_clip(
    clip_id: str,
    body: RerenderRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Trim & re-render an existing clip with updated bounds, layout, or caption style (1 credit)."""
    if body.end_time - body.start_time < 5.0 or body.end_time - body.start_time > 60.0:
        raise HTTPException(status_code=400, detail="Clip duration must be between 5s and 60s")
    if body.layout_mode not in ("cam_game", "game_only", "cam_only"):
        raise HTTPException(status_code=400, detail="Invalid layout_mode")

    res = await db.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    clip = res.scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    current = _render_state(clip.signals_json)
    if current and current["status"] == "rendering":
        raise HTTPException(status_code=409, detail="This clip is already being re-made.")

    if not is_admin_email(user.email):
        try:
            await reserve_credits(
                session=db,
                user_id=user.id,
                amount=1,
                job_id=clip.job_id,
                description=f"Trim & re-render clip {clip.id}",
            )
        except InsufficientCreditsError as e:
            raise HTTPException(status_code=402, detail=str(e)) from e

    new_caption = body.hook_caption if body.hook_caption is not None else clip.hook_caption
    request = {
        **body.model_dump(mode="json"),
        "hook_caption": new_caption,
    }
    render = {
        "id": uuid.uuid4().hex,
        "status": "rendering",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "request": request,
    }
    # The video, its times and its style only change once the new file exists
    clip.hook_caption = new_caption
    clip.signals_json = {**(clip.signals_json or {}), "render": render}
    await db.commit()

    try:
        await asyncio.to_thread(_dispatch_rerender, clip.id, render["id"], request)
    except Exception as exc:
        logger.warning("Could not start a re-render for clip %s: %s", clip.id, exc)
        failed = {**render, "status": "failed", "error": "The re-render couldn't start."}
        clip.signals_json = {**clip.signals_json, "render": failed}
        await db.commit()
        raise HTTPException(status_code=502, detail="The re-render couldn't start. Try again.") from exc

    return {"status": "rendering", "clip_id": clip.id}


@router.post("/{clip_id}/discord")
async def push_clip_to_discord(
    clip_id: str,
    body: DiscordPushRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Send a clip embed directly to a Discord webhook URL."""
    if not body.webhook_url.startswith("https://discord.com/api/webhooks/") and not body.webhook_url.startswith("https://discordapp.com/api/webhooks/"):
        raise HTTPException(status_code=400, detail="Invalid Discord webhook URL")

    res = await db.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    clip = res.scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    storage = R2Storage()
    video_url = storage.presigned_url(clip.r2_key)
    thumb_url = storage.presigned_url(clip.thumbnail_r2_key) if clip.thumbnail_r2_key else None
    ok = await send_discord_clip_webhook(
        webhook_url=body.webhook_url,
        hook_caption=clip.hook_caption or f"Clip #{clip.rank}",
        score=clip.overall_score,
        proof=clip.proof_of_humor,
        video_url=video_url,
        thumbnail_url=thumb_url,
    )
    if not ok:
        raise HTTPException(status_code=502, detail="Discord webhook delivery failed")
    return {"status": "sent", "clip_id": clip.id}


@router.post("/{clip_id}/context")
async def get_clip_context_preview(
    clip_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Generate or return a cached 360p +/-15s context preview MP4 so users can watch
    surrounding footage before trimming.
    """
    import tempfile
    from pathlib import Path

    res = await db.execute(select(Clip).where(Clip.id == clip_id, Clip.user_id == user.id))
    clip = res.scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    job_res = await db.execute(select(Job).where(Job.id == clip.job_id))
    job = job_res.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Parent job not found")

    ctx_start = max(0.0, clip.start_time - 15.0)
    ctx_end = clip.end_time + 15.0
    ctx_dur = max(10.0, min(90.0, ctx_end - ctx_start))
    # The times are in the name, so a trimmed clip doesn't get footage cached for its old cut
    ctx_key = f"clips/{user.id}/{job.id}/ctx_{clip.id}_{ctx_start:.0f}_{ctx_end:.0f}.mp4"
    storage = R2Storage()

    # Check if already cached in R2
    if storage.enabled and storage._client:
        try:
            storage._client.head_object(Bucket=storage.bucket, Key=ctx_key)
            return {
                "context_url": storage.presigned_url(ctx_key),
                "context_start": ctx_start,
                "context_end": ctx_start + ctx_dur,
            }
        except Exception:
            pass

    try:
        meta = fetch_vod_metadata(job.vod_url)
        low_url = meta.hls_low_url or meta.hls_high_url
        if not low_url:
            raise RuntimeError("No stream URL available")
        with tempfile.TemporaryDirectory(prefix="tv_ctx_") as tmp:
            tmp_dir = Path(tmp)
            src_url = (
                str(download_youtube_media(meta.url, tmp_dir))
                if (meta.source == "youtube" or meta.vod_id.startswith("yt_"))
                else low_url
            )
            out_path = tmp_dir / f"ctx_{clip.id}.mp4"
            extract_hls_segment(src_url, out_path, ctx_start, ctx_dur, reencode_low_res=True)
            storage.upload_file(out_path, ctx_key, content_type="video/mp4")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to load context footage: {e}") from e

    return {
        "context_url": storage.presigned_url(ctx_key),
        "context_start": ctx_start,
        "context_end": ctx_start + ctx_dur,
    }
