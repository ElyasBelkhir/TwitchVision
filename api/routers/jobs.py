"""
Jobs Router:
- Atomic credit reservation + async job creation
- Job status & list endpoints
- SSE progress streaming
"""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import Job, JobStatus, User, VodCache
from api.routers.auth import get_current_user
from api.services.credits import (
    InsufficientCreditsError,
    TierLimitExceededError,
    estimate_job_credits,
    refund_credits,
    reserve_credits,
    validate_tier_limits,
)
from core.config import is_admin_email
from core.ingest import VodAccessError, extract_vod_id, normalize_vod_url
from core.models import AIMode, ClipLengthRange, PromptPreset, ScanMode

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])


class CreateJobRequest(BaseModel):
    vod_url: str
    vod_duration_seconds: float = Field(default=3600.0, gt=0.0)
    preset: PromptPreset = PromptPreset.FUNNIEST
    custom_prompt: str = ""
    ai_mode: AIMode = AIMode.STANDARD
    scan_mode: ScanMode = ScanMode.PRESET_HYPE
    max_clips: int = Field(default=3, ge=1, le=10)
    enable_captions: bool = True
    lookback_minutes: Optional[int] = Field(default=None, ge=5, le=180)
    target_duration_range: ClipLengthRange = ClipLengthRange.BALANCED


class JobResponse(BaseModel):
    id: str
    vod_id: str
    vod_url: str
    status: str
    stage: str
    progress_percent: int
    credits_reserved: int
    credits_charged: int
    error_message: Optional[str] = None


def _dispatch_worker(job_id: str) -> None:
    """Trigger Modal worker in production, or log for local dev runner."""
    try:
        import modal

        fn = modal.Function.from_name("twitchvision-worker", "process_vod_job")
        fn.spawn(job_id)
    except Exception:
        # Modal not deployed in local dev/test; local worker or test harness handles execution
        pass


@router.post("", response_model=JobResponse, status_code=201)
async def create_job(
    body: CreateJobRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        vod_id = extract_vod_id(body.vod_url)
        vod_url = normalize_vod_url(vod_id)
    except VodAccessError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    est_duration = (
        min(body.vod_duration_seconds, body.lookback_minutes * 60.0)
        if body.lookback_minutes
        else body.vod_duration_seconds
    )

    try:
        validate_tier_limits(
            tier=user.tier,
            duration_seconds=est_duration,
            max_clips=body.max_clips,
            ai_mode=body.ai_mode,
        )
    except TierLimitExceededError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e

    # Idempotency: return existing active (non-stale) job for identical user + VOD + settings
    dup_res = await db.execute(
        select(Job)
        .where(
            Job.user_id == user.id,
            Job.vod_id == vod_id,
            Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value]),
            Job.preset == body.preset.value,
            Job.ai_mode == body.ai_mode.value,
            Job.scan_mode == body.scan_mode.value,
            Job.target_duration_range == body.target_duration_range.value,
            Job.max_clips == body.max_clips,
            Job.enable_captions == body.enable_captions,
            Job.custom_prompt == body.custom_prompt,
            Job.lookback_minutes == body.lookback_minutes,
        )
        .order_by(Job.created_at.desc())
        .limit(1)
    )
    existing_job = dup_res.scalar_one_or_none()
    if existing_job is not None:
        await _expire_stale_jobs([existing_job], db)
        if existing_job.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
            return JobResponse(
                id=existing_job.id,
                vod_id=existing_job.vod_id,
                vod_url=existing_job.vod_url,
                status=existing_job.status,
                stage=existing_job.stage,
                progress_percent=existing_job.progress_percent,
                credits_reserved=existing_job.credits_reserved,
                credits_charged=existing_job.credits_charged,
                error_message=existing_job.error_message,
            )

    cache_res = await db.execute(select(VodCache).where(VodCache.vod_id == vod_id))
    cached = cache_res.scalar_one_or_none()
    has_cached_transcript = bool(cached and cached.transcript_r2_key and not body.lookback_minutes)

    est_credits = (
        0
        if is_admin_email(user.email)
        else estimate_job_credits(
            duration_seconds=est_duration,
            scan_mode=body.scan_mode,
            ai_mode=body.ai_mode,
            max_clips=body.max_clips,
            has_cached_transcript=has_cached_transcript,
        )
    )

    job = Job(
        user_id=user.id,
        vod_id=vod_id,
        vod_url=vod_url,
        vod_duration_seconds=body.vod_duration_seconds,
        preset=body.preset.value,
        custom_prompt=body.custom_prompt,
        ai_mode=body.ai_mode.value,
        scan_mode=body.scan_mode.value,
        max_clips=body.max_clips,
        enable_captions=body.enable_captions,
        lookback_minutes=body.lookback_minutes,
        target_duration_range=body.target_duration_range.value,
        status=JobStatus.QUEUED.value,
        stage="queued",
        progress_percent=0,
        credits_reserved=est_credits,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    if est_credits > 0:
        try:
            await reserve_credits(
                session=db,
                user_id=user.id,
                amount=est_credits,
                job_id=job.id,
                description=f"Reserve {est_credits} credits for VOD {vod_id}",
            )
        except InsufficientCreditsError as e:
            await db.delete(job)
            await db.commit()
            raise HTTPException(status_code=402, detail=str(e)) from e

    background_tasks.add_task(_dispatch_worker, job.id)
    return JobResponse(
        id=job.id,
        vod_id=job.vod_id,
        vod_url=job.vod_url,
        status=job.status,
        stage=job.stage,
        progress_percent=job.progress_percent,
        credits_reserved=job.credits_reserved,
        credits_charged=job.credits_charged,
        error_message=job.error_message,
    )


STALE_JOB_TIMEOUT = timedelta(minutes=30)


async def _expire_stale_jobs(jobs: list[Job], db: AsyncSession) -> None:
    """Auto-fail and refund jobs left running >30m (e.g. if Modal worker was interrupted by deploy)."""
    now = datetime.now(timezone.utc)
    dirty = False
    for j in jobs:
        if j.status not in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
            continue
        created = j.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if now - created > STALE_JOB_TIMEOUT:
            j.status = JobStatus.FAILED.value
            j.stage = "failed"
            j.error_message = "Job timed out or worker interrupted; unused credits refunded."
            if j.credits_reserved > 0 and j.credits_charged == 0:
                await refund_credits(db, j.user_id, j.id, j.credits_reserved, full_refund=True)
            dirty = True
    if dirty:
        await db.commit()


@router.get("")
async def list_jobs(
    limit: int = 10,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return user's recent jobs."""
    res = await db.execute(
        select(Job)
        .where(Job.user_id == user.id)
        .order_by(Job.created_at.desc())
        .limit(min(25, max(1, limit)))
    )
    jobs = list(res.scalars().all())
    await _expire_stale_jobs(jobs, db)
    return [
        {
            "id": j.id,
            "vod_id": j.vod_id,
            "vod_url": j.vod_url,
            "preset": j.preset,
            "status": j.status,
            "stage": j.stage,
            "progress_percent": j.progress_percent,
            "credits_reserved": j.credits_reserved,
            "credits_charged": j.credits_charged,
            "created_at": j.created_at.isoformat(),
        }
        for j in jobs
    ]


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Job).where(Job.id == job_id, Job.user_id == user.id))
    job = res.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    await _expire_stale_jobs([job], db)
    return JobResponse(
        id=job.id,
        vod_id=job.vod_id,
        vod_url=job.vod_url,
        status=job.status,
        stage=job.stage,
        progress_percent=job.progress_percent,
        credits_reserved=job.credits_reserved,
        credits_charged=job.credits_charged,
        error_message=job.error_message,
    )


@router.get("/{job_id}/events")
async def stream_job_events(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Server-Sent Events stream polling DB status until job completes or fails."""
    res = await db.execute(select(Job).where(Job.id == job_id, Job.user_id == user.id))
    if not res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Job not found")

    async def event_gen():
        for _ in range(120):
            r = await db.execute(select(Job).where(Job.id == job_id))
            j = r.scalar_one_or_none()
            if not j:
                break
            payload = json.dumps({
                "status": j.status,
                "stage": j.stage,
                "progress_percent": j.progress_percent,
                "error_message": j.error_message,
            })
            yield f"data: {payload}\n\n"
            if j.status in (JobStatus.COMPLETED.value, JobStatus.FAILED.value):
                break
            await asyncio.sleep(2.0)

    return StreamingResponse(event_gen(), media_type="text/event-stream")
