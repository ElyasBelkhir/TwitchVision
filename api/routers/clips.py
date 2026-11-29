"""
Clips Router:
- List user's generated clips with presigned Cloudflare R2 URLs
- Submit thumbs up/down feedback for continuous prompt/signal tuning
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import Clip, User
from api.routers.auth import get_current_user
from api.services.storage import R2Storage

router = APIRouter(prefix="/v1/clips", tags=["clips"])


class FeedbackRequest(BaseModel):
    rating: int  # 1 or -1


@router.get("")
async def list_clips(
    job_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Clip).where(Clip.user_id == user.id).order_by(Clip.created_at.desc())
    if job_id:
        stmt = stmt.where(Clip.job_id == job_id)
    res = await db.execute(stmt)
    clips = res.scalars().all()
    storage = R2Storage()

    return [
        {
            "id": c.id,
            "job_id": c.job_id,
            "vod_id": c.vod_id,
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
            "video_url": storage.presigned_url(c.r2_key),
            "thumbnail_url": storage.presigned_url(c.thumbnail_r2_key) if c.thumbnail_r2_key else None,
            "user_feedback": c.user_feedback,
        }
        for c in clips
    ]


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
