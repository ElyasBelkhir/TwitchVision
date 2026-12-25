"""
Jobs Router:
- Atomic credit reservation + async job creation
- Job status & list endpoints
- SSE progress streaming
"""
import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import Clip, GuestSession, Job, JobStatus, SubscriptionTier, User, VodCache
from api.routers.auth import create_access_token, get_current_user, hash_client_ip
from api.services.credits import (
    InsufficientCreditsError,
    TierLimitExceededError,
    estimate_job_credits,
    refund_credits,
    reserve_credits,
    validate_tier_limits,
)
from api.services.storage import R2Storage
from core.config import get_settings, is_admin_email
from core.ingest import VodAccessError, extract_vod_id, fetch_vod_metadata, normalize_vod_url
from core.models import AIMode, ClipLengthRange, PromptPreset, ScanMode

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])


class CreateJobRequest(BaseModel):
    vod_url: str
    # Looked up from the VOD when omitted
    vod_duration_seconds: Optional[float] = Field(default=None, gt=0.0)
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


logger = logging.getLogger(__name__)


def _dispatch_worker(job_id: str) -> None:
    """Trigger Modal worker in production with 1 retry on transient spawn errors."""
    for attempt in range(2):
        try:
            import modal

            fn = modal.Function.from_name("twitchvision-worker", "process_vod_job")
            fn.spawn(job_id)
            return
        except Exception as exc:
            logger.warning("Modal dispatch failed for job %s (attempt %d/2): %s", job_id, attempt + 1, exc)
            if attempt == 0:
                time.sleep(1.0)


async def _enforce_guest_limits(user: User, db: AsyncSession) -> None:
    """Optional caps on guest runs; both are off (0) by default. Failed runs don't count."""
    settings = get_settings()
    if not (settings.GUEST_DAILY_RUN_LIMIT or settings.GUEST_TOTAL_DAILY_RUN_LIMIT):
        return
    recent_guest_runs = (
        select(func.count(Job.id))
        .join(User, Job.user_id == User.id)
        .where(
            User.tier == SubscriptionTier.GUEST.value,
            Job.status != JobStatus.FAILED.value,
            Job.created_at >= datetime.now(timezone.utc) - timedelta(hours=24),
        )
    )
    if settings.GUEST_TOTAL_DAILY_RUN_LIMIT:
        total = await db.scalar(recent_guest_runs)
        if total >= settings.GUEST_TOTAL_DAILY_RUN_LIMIT:
            raise HTTPException(
                status_code=429, detail="Free runs are used up for today. Try again tomorrow."
            )
    if settings.GUEST_DAILY_RUN_LIMIT:
        my_ip = select(GuestSession.ip_hash).where(GuestSession.cookie_id == user.id)
        same_visitor = select(GuestSession.cookie_id).where(GuestSession.ip_hash.in_(my_ip))
        mine = await db.scalar(recent_guest_runs.where(User.id.in_(same_visitor)))
        if mine >= settings.GUEST_DAILY_RUN_LIMIT:
            raise HTTPException(
                status_code=429,
                detail="You've used today's free runs. Try again tomorrow, or sign in for more.",
            )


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

    is_guest = user.tier == SubscriptionTier.GUEST.value
    # Guests aren't charged, so never trust their stated duration for the length limit
    if body.vod_duration_seconds is None or is_guest:
        try:
            meta = await asyncio.to_thread(fetch_vod_metadata, vod_url)
            body.vod_duration_seconds = float(meta.duration_seconds or 3600.0)
            if meta.is_live and body.lookback_minutes is None:
                body.lookback_minutes = 30
        except VodAccessError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        except Exception as e:
            logger.warning("Metadata lookup failed for %s: %s", vod_url, e)
            raise HTTPException(
                status_code=502,
                detail="We couldn't open that video. Check the link and try again.",
            ) from e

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

    if is_guest:
        await _enforce_guest_limits(user, db)

    cache_res = await db.execute(select(VodCache).where(VodCache.vod_id == vod_id))
    cached = cache_res.scalar_one_or_none()
    has_cached_transcript = bool(cached and cached.transcript_r2_key and not body.lookback_minutes)

    est_credits = (
        0
        if is_guest or is_admin_email(user.email)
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


class CreateGuestJobRequest(BaseModel):
    vod_url: str
    guest_cookie_id: Optional[str] = None


def _decode_guest_session_id(guest_token: Optional[str]) -> Optional[str]:
    if not guest_token:
        return None
    settings = get_settings()
    try:
        payload = jwt.decode(guest_token, settings.JWT_SECRET_KEY, algorithms=["HS256"])
        sub = str(payload.get("sub") or "")
        if sub.startswith("guest:"):
            return sub.split("guest:", 1)[1]
    except Exception:
        return None
    return None


@router.post("/guest")
async def create_guest_job(
    body: CreateGuestJobRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Run a free guest preview analysis (1 per IP/cookie per 24h, max 4h VOD)."""
    try:
        vod_id = extract_vod_id(body.vod_url)
        vod_url = normalize_vod_url(vod_id)
    except VodAccessError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    ip_hash = hash_client_ip(request)
    cookie_id = (body.guest_cookie_id or "").strip() or str(uuid.uuid4())
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

    recent_res = await db.execute(
        select(GuestSession)
        .where(
            or_(GuestSession.ip_hash == ip_hash, GuestSession.cookie_id == cookie_id),
            GuestSession.created_at >= cutoff,
        )
        .limit(1)
    )
    if recent_res.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=429,
            detail="Free guest preview limit reached (1 per 24 hours). Sign in to get 10 free credits.",
        )

    duration_seconds = 3600.0
    is_live = False
    try:
        meta = await asyncio.to_thread(fetch_vod_metadata, vod_url)
        duration_seconds = float(meta.duration_seconds or 3600.0)
        is_live = bool(meta.is_live)
    except Exception:
        pass

    if not is_live and duration_seconds > 14400.0:
        raise HTTPException(
            status_code=403,
            detail="Guest preview supports VODs up to 4 hours. Sign in to clip longer VODs.",
        )

    gs = GuestSession(ip_hash=ip_hash, cookie_id=cookie_id)
    db.add(gs)
    await db.flush()

    job = Job(
        user_id=None,
        guest_session_id=gs.id,
        vod_id=vod_id,
        vod_url=vod_url,
        vod_duration_seconds=duration_seconds,
        preset=PromptPreset.FUNNIEST.value,
        custom_prompt="",
        ai_mode=AIMode.STANDARD.value,
        scan_mode=ScanMode.PRESET_HYPE.value,
        max_clips=6,
        enable_captions=True,
        lookback_minutes=30 if is_live else None,
        target_duration_range="30-60",
        status=JobStatus.QUEUED.value,
        stage="queued",
        progress_percent=0,
        credits_reserved=0,
    )
    db.add(job)
    await db.flush()
    gs.job_id = job.id
    await db.commit()
    await db.refresh(job)

    background_tasks.add_task(_dispatch_worker, job.id)
    guest_token = create_access_token(f"guest:{gs.id}")
    return {
        "job_id": job.id,
        "vod_id": job.vod_id,
        "vod_url": job.vod_url,
        "status": job.status,
        "guest_token": guest_token,
        "guest_cookie_id": cookie_id,
    }


@router.get("/guest/{job_id}")
async def get_guest_job_result(
    job_id: str,
    request: Request,
    x_guest_token: Optional[str] = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Fetch guest job progress & gated clips (top 3 unlocked; 4+ locked until sign-in)."""
    res = await db.execute(select(Job).where(Job.id == job_id))
    job = res.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    is_owner = False
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        tok = auth_header.split(" ", 1)[1].strip()
        try:
            payload = jwt.decode(tok, get_settings().JWT_SECRET_KEY, algorithms=["HS256"])
            uid = payload.get("sub")
            if uid and job.user_id == uid:
                is_owner = True
        except Exception:
            pass

    gs_id = _decode_guest_session_id(x_guest_token)
    if not is_owner and (not gs_id or job.guest_session_id != gs_id):
        raise HTTPException(status_code=403, detail="Invalid or missing guest access token")

    await _expire_stale_jobs([job], db)

    cache_res = await db.execute(select(VodCache).where(VodCache.vod_id == job.vod_id))
    vod_cache = cache_res.scalar_one_or_none()
    hype_moments = (vod_cache.hype_summary_json or []) if vod_cache else []

    clips_res = await db.execute(
        select(Clip).where(Clip.job_id == job.id).order_by(Clip.rank.asc())
    )
    clip_rows = clips_res.scalars().all()
    storage = R2Storage()

    clips_out = []
    for idx, c in enumerate(clip_rows):
        locked = (not is_owner) and idx >= 3
        clips_out.append(
            {
                "id": c.id,
                "rank": c.rank,
                "start_time": c.start_time,
                "end_time": c.end_time,
                "duration_seconds": c.duration_seconds,
                "overall_score": c.overall_score,
                "hook_caption": c.hook_caption,
                "reason": getattr(c, "reason", "") or c.proof_of_humor or "Chat & audio hype spike",
                "signals": getattr(c, "signals_json", None) or {},
                "locked": locked,
                "video_url": None if locked else storage.presigned_url(c.r2_key),
                "thumbnail_url": (
                    None
                    if locked or not c.thumbnail_r2_key
                    else storage.presigned_url(c.thumbnail_r2_key)
                ),
            }
        )

    return {
        "id": job.id,
        "vod_id": job.vod_id,
        "vod_url": job.vod_url,
        "vod_title": (vod_cache.title if vod_cache and vod_cache.title else f"VOD {job.vod_id}"),
        "channel": (vod_cache.channel if vod_cache and vod_cache.channel else "Twitch"),
        "duration_seconds": job.vod_duration_seconds,
        "status": job.status,
        "stage": job.stage,
        "progress_percent": job.progress_percent,
        "error_message": job.error_message,
        "is_owner": is_owner,
        "hype_moments": hype_moments,
        "clips": clips_out,
    }


@router.post("/guest/{job_id}/claim")
async def claim_guest_job(
    job_id: str,
    x_guest_token: Optional[str] = Header(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Attach a completed or running guest job to the signed-in user without re-running."""
    res = await db.execute(select(Job).where(Job.id == job_id))
    job = res.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.user_id == user.id:
        return {"claimed": True, "job_id": job.id}

    gs_id = _decode_guest_session_id(x_guest_token)
    if job.user_id is not None or not gs_id or job.guest_session_id != gs_id:
        raise HTTPException(status_code=403, detail="Cannot claim this job")

    job.user_id = user.id
    clips_res = await db.execute(select(Clip).where(Clip.job_id == job.id))
    for c in clips_res.scalars().all():
        c.user_id = user.id
    await db.commit()
    return {"claimed": True, "job_id": job.id}


STALE_QUEUED_TIMEOUT = timedelta(minutes=5)
STALE_JOB_TIMEOUT = timedelta(minutes=30)


async def _expire_stale_jobs(jobs: list[Job], db: AsyncSession) -> None:
    """Auto-fail and refund jobs stuck in queued (>5m) or running (>30m)."""
    now = datetime.now(timezone.utc)
    dirty = False
    for j in jobs:
        if j.status not in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
            continue
        created = j.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        timeout = (
            STALE_QUEUED_TIMEOUT
            if (j.status == JobStatus.QUEUED.value and j.progress_percent == 0)
            else STALE_JOB_TIMEOUT
        )
        if now - created > timeout:
            j.status = JobStatus.FAILED.value
            j.stage = "failed"
            j.error_message = "Job timed out or worker interrupted; unused credits refunded."
            if j.user_id and j.credits_reserved > 0 and j.credits_charged == 0:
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
            "error_message": j.error_message,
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


@router.post("/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Force-stop a queued or running job and refund reserved credits."""
    res = await db.execute(select(Job).where(Job.id == job_id, Job.user_id == user.id))
    job = res.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    if job.status in (JobStatus.QUEUED.value, JobStatus.RUNNING.value):
        job.status = JobStatus.FAILED.value
        job.stage = "failed"
        job.error_message = "Cancelled by user."
        if job.credits_reserved > 0 and job.credits_charged == 0:
            await refund_credits(
                db,
                user.id,
                job.id,
                job.credits_reserved,
                full_refund=True,
                description="Full refund after user force-stop",
            )
        await db.commit()
        await db.refresh(job)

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
