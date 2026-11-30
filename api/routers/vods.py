"""
VOD Preview & Credit Estimator Router (0-credit free chat hype scan).
"""
import tempfile
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import User, VodCache
from api.routers.auth import get_current_user
from api.services.credits import estimate_job_credits
from core.hype import analyze_chat_hype, detect_youtube_heatmap_moments
from core.ingest import (
    VodAccessError,
    download_chat_only,
    extract_vod_id,
    fetch_vod_metadata,
    fetch_youtube_heatmap,
    is_youtube_url,
)
from core.models import AIMode, HypeMoment, ScanMode

router = APIRouter(prefix="/v1/vods", tags=["vods"])


class PreviewRequest(BaseModel):
    vod_url: str
    scan_mode: ScanMode = ScanMode.PRESET_HYPE
    ai_mode: AIMode = AIMode.STANDARD
    max_clips: int = Field(default=3, ge=1, le=10)
    lookback_minutes: int | None = Field(default=None, ge=5, le=180)


class PreviewResponse(BaseModel):
    vod_id: str
    title: str
    channel: str
    duration_seconds: float
    is_live: bool = False
    has_cached_transcript: bool
    estimated_credits: int
    hype_moments: List[HypeMoment]


@router.post("/preview", response_model=PreviewResponse)
async def preview_vod(
    body: PreviewRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Free chat-only hype scan + upfront credit cost estimate before spending credits.
    """
    try:
        vod_id = extract_vod_id(body.vod_url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    res = await db.execute(select(VodCache).where(VodCache.vod_id == vod_id))
    cached = res.scalar_one_or_none()

    if cached and cached.hype_summary_json is not None:
        moments = [HypeMoment(**m) for m in cached.hype_summary_json]
        est = estimate_job_credits(
            duration_seconds=cached.duration_seconds,
            scan_mode=body.scan_mode,
            ai_mode=body.ai_mode,
            max_clips=body.max_clips,
            has_cached_transcript=bool(cached.transcript_r2_key),
        )
        return PreviewResponse(
            vod_id=vod_id,
            title=cached.title,
            channel=cached.channel,
            duration_seconds=cached.duration_seconds,
            has_cached_transcript=bool(cached.transcript_r2_key),
            estimated_credits=est,
            hype_moments=moments[:20],
        )

    try:
        meta = fetch_vod_metadata(body.vod_url)
        if is_youtube_url(body.vod_url) or meta.vod_id.startswith("yt_"):
            heatmap = fetch_youtube_heatmap(meta.url)
            moments = detect_youtube_heatmap_moments(heatmap, meta.duration_seconds)
            effective_lookback = None
        else:
            effective_lookback = body.lookback_minutes or (30 if meta.is_live else None)
            start_offset = (
                max(0.0, meta.duration_seconds - effective_lookback * 60.0)
                if effective_lookback and meta.duration_seconds > 0
                else 0.0
            )
            with tempfile.TemporaryDirectory(prefix="tv_prev_") as tmp:
                chat_path = download_chat_only(
                    vod_id,
                    Path(tmp),
                    vod_duration=meta.duration_seconds,
                    start_offset_sec=start_offset,
                )
                _, moments = analyze_chat_hype(chat_path, meta.duration_seconds)
                if start_offset > 0:
                    moments = [m for m in moments if m.peak_time >= start_offset]
    except VodAccessError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to inspect VOD: {e}") from e

    top_moments = moments[:20]
    if not meta.is_live:
        cache_row = VodCache(
            vod_id=vod_id,
            title=meta.title,
            channel=meta.channel,
            duration_seconds=meta.duration_seconds,
            hype_summary_json=[m.model_dump() for m in top_moments],
        )
        await db.merge(cache_row)
        await db.commit()

    est_duration = (
        min(meta.duration_seconds, effective_lookback * 60.0)
        if effective_lookback
        else meta.duration_seconds
    )
    est = estimate_job_credits(
        duration_seconds=est_duration,
        scan_mode=body.scan_mode,
        ai_mode=body.ai_mode,
        max_clips=body.max_clips,
        has_cached_transcript=False,
    )
    return PreviewResponse(
        vod_id=vod_id,
        title=meta.title,
        channel=meta.channel,
        duration_seconds=meta.duration_seconds,
        is_live=meta.is_live,
        has_cached_transcript=False,
        estimated_credits=est,
        hype_moments=top_moments,
    )
