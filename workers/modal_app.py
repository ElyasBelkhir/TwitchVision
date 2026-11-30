"""
Modal Serverless FFmpeg + AI Worker for TwitchVision.
Deploy with: `modal deploy workers/modal_app.py`
"""
import asyncio
from datetime import datetime, timezone
from pathlib import Path

import modal

app = modal.App("twitchvision-worker")

worker_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "fonts-dejavu-core", "curl", "unzip", "git", "nodejs", "npm")
    .run_commands(
        "curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh",
        "curl -fsSL https://github.com/ViRb3/wgcf/releases/download/v2.2.26/wgcf_2.2.26_linux_amd64 -o /usr/local/bin/wgcf && chmod +x /usr/local/bin/wgcf",
        "curl -fsSL https://github.com/whyvl/wireproxy/releases/download/v1.0.9/wireproxy_linux_amd64.tar.gz | tar -xz -C /usr/local/bin wireproxy && chmod +x /usr/local/bin/wireproxy",
        "git clone --single-branch --depth=1 https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git /opt/bgutil-pot && cd /opt/bgutil-pot/server && npm ci && npx tsc",
    )
    .pip_install(
        "pydantic>=2.10",
        "pydantic-settings>=2.7",
        "sqlalchemy[asyncio]>=2.0",
        "asyncpg>=0.30",
        "aiosqlite>=0.20",
        "boto3>=1.35",
        "google-genai>=1.0",
        "groq>=0.15",
        "yt-dlp[default]>=2025.11",
        "bgutil-ytdlp-pot-provider>=1.2",
        "twitch-archiver>=4.4.4",
        "nltk>=3.9",
        "numpy>=1.26",
    )
    .add_local_python_source("core", "api")
)


async def _run_job_async(job_id: str) -> None:
    from sqlalchemy import select

    from api.db import AsyncSessionLocal
    from api.models_db import Clip, Job, JobStatus, SubscriptionTier, User, VodCache
    from api.services.credits import estimate_job_credits, refund_credits
    from api.services.storage import R2Storage
    from core.models import AIMode, PipelineProgress, PromptPreset, ScanMode, TranscriptSegment
    from core.pipeline import run_clipping_pipeline

    storage = R2Storage()

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Job).where(Job.id == job_id))
        job = res.scalar_one_or_none()
        if not job:
            return

        user_res = await db.execute(select(User).where(User.id == job.user_id))
        user = user_res.scalar_one_or_none()
        if not user:
            return

        job.status = JobStatus.RUNNING.value
        job.stage = "ingest"
        job.progress_percent = 5
        await db.commit()

        # Check cached transcript in R2
        cached_segments = None
        cache_res = await db.execute(select(VodCache).where(VodCache.vod_id == job.vod_id))
        vod_cache = cache_res.scalar_one_or_none()
        if vod_cache and vod_cache.transcript_r2_key and storage.enabled:
            raw_segs = storage.download_json(vod_cache.transcript_r2_key)
            if raw_segs:
                cached_segments = [TranscriptSegment(**s) for s in raw_segs]

        watermark = "TwitchVision.ai" if user.tier == SubscriptionTier.FREE.value else None

        def on_progress(p: PipelineProgress) -> None:
            # Best-effort synchronous progress log
            print(f"[job={job_id}] {p.stage} ({p.percent}%): {p.message}")

        try:
            meta, results, segments, _eval_report = run_clipping_pipeline(
                vod_url_or_id=job.vod_url,
                preset=PromptPreset(job.preset),
                custom_prompt=job.custom_prompt,
                ai_mode=AIMode(job.ai_mode),
                scan_mode=ScanMode(job.scan_mode),
                max_clips=job.max_clips,
                enable_captions=job.enable_captions,
                lookback_minutes=job.lookback_minutes,
                target_duration_range=getattr(job, "target_duration_range", "30-60"),
                watermark_text=watermark,
                cached_segments=cached_segments,
                progress_cb=on_progress,
            )

            # Cache transcript if newly generated
            if segments and storage.enabled and (not vod_cache or not vod_cache.transcript_r2_key):
                t_key = f"cache/{job.vod_id}/transcript.json"
                storage.upload_json([s.model_dump() for s in segments], t_key)
                if not vod_cache:
                    vod_cache = VodCache(
                        vod_id=job.vod_id,
                        title=meta.title,
                        channel=meta.channel,
                        duration_seconds=meta.duration_seconds,
                        transcript_r2_key=t_key,
                    )
                    db.add(vod_cache)
                else:
                    vod_cache.transcript_r2_key = t_key

            # Upload rendered MP4s & thumbnails to R2
            for item in results:
                mp4_path = Path(item.local_path)
                r2_key = f"clips/{user.id}/{job.id}/{mp4_path.name}"
                storage.upload_file(mp4_path, r2_key, content_type="video/mp4")

                thumb_r2_key = None
                if item.thumbnail_path:
                    tp = Path(item.thumbnail_path)
                    thumb_r2_key = f"clips/{user.id}/{job.id}/{tp.name}"
                    storage.upload_file(tp, thumb_r2_key, content_type="image/jpeg")

                db.add(
                    Clip(
                        job_id=job.id,
                        user_id=user.id,
                        vod_id=job.vod_id,
                        rank=item.clip.rank,
                        start_time=item.clip.start_time,
                        end_time=item.clip.end_time,
                        duration_seconds=item.duration_seconds,
                        overall_score=item.clip.overall_score,
                        confidence=item.clip.confidence,
                        intent_match_score=item.clip.intent_match_score,
                        visual_score=item.clip.visual_score,
                        audio_score=item.clip.audio_score,
                        virality_score=item.clip.virality_score,
                        hook_caption=item.clip.hook_caption,
                        proof_of_humor=item.clip.proof_of_humor,
                        hook_strength=item.clip.hook_strength,
                        transcription=item.clip.transcription,
                        r2_key=r2_key,
                        thumbnail_r2_key=thumb_r2_key,
                    )
                )

            actual_cost = estimate_job_credits(
                duration_seconds=meta.duration_seconds or job.vod_duration_seconds,
                scan_mode=ScanMode(job.scan_mode),
                ai_mode=AIMode(job.ai_mode),
                max_clips=len(results),
                has_cached_transcript=bool(cached_segments),
            )
            unused = max(0, job.credits_reserved - actual_cost)
            if unused > 0:
                await refund_credits(
                    session=db,
                    user_id=user.id,
                    job_id=job.id,
                    amount=unused,
                    full_refund=False,
                    description=f"Refunded {unused} unused credits ({len(results)}/{job.max_clips} clips rendered)",
                )

            job.status = JobStatus.COMPLETED.value
            job.stage = "complete"
            job.progress_percent = 100
            job.credits_charged = job.credits_reserved - unused
            job.completed_at = datetime.now(timezone.utc)
            await db.commit()

        except Exception as exc:
            job.status = JobStatus.FAILED.value
            job.stage = "failed"
            job.error_message = str(exc)
            await db.commit()
            await refund_credits(
                session=db,
                user_id=user.id,
                job_id=job.id,
                amount=job.credits_reserved,
                full_refund=True,
                description=f"Full refund after job failure: {str(exc)[:120]}",
            )


@app.function(
    image=worker_image,
    cpu=4,
    memory=4096,
    timeout=900,
    secrets=[modal.Secret.from_name("twitchvision-secrets")],
)
def process_vod_job(job_id: str) -> None:
    """Modal entrypoint executed asynchronously per VOD job."""
    asyncio.run(_run_job_async(job_id))


async def _run_rerender_async(
    clip_id: str,
    start_time: float,
    end_time: float,
    hook_caption: str,
    caption_style: str,
    show_hook_banner: bool,
) -> None:
    import tempfile

    from sqlalchemy import select

    from api.db import AsyncSessionLocal
    from api.models_db import Clip, Job, SubscriptionTier, User
    from api.services.storage import R2Storage
    from core.ingest import download_youtube_media, extract_hls_segment, fetch_vod_metadata
    from core.models import CaptionStyle, RankedClip
    from core.render import render_vertical_clip

    storage = R2Storage()
    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Clip).where(Clip.id == clip_id))
        clip_row = res.scalar_one_or_none()
        if not clip_row:
            return
        job_res = await db.execute(select(Job).where(Job.id == clip_row.job_id))
        job = job_res.scalar_one_or_none()
        user_res = await db.execute(select(User).where(User.id == clip_row.user_id))
        user = user_res.scalar_one_or_none()
        if not job or not user:
            return

        meta = fetch_vod_metadata(job.vod_url)
        high_url = meta.hls_high_url or meta.hls_low_url
        if not high_url:
            return

        watermark = "TwitchVision.ai" if user.tier == SubscriptionTier.FREE.value else None
        dur = max(5.0, end_time - start_time)
        with tempfile.TemporaryDirectory(prefix="tv_rerender_") as tmp:
            tmp_dir = Path(tmp)
            src_url = (
                str(download_youtube_media(meta.url, tmp_dir))
                if (meta.source == "youtube" or meta.vod_id.startswith("yt_"))
                else high_url
            )
            hq_seg = tmp_dir / "hq.mp4"
            extract_hls_segment(src_url, hq_seg, start_time, dur, reencode_low_res=False)

            ranked = RankedClip(
                candidate_id=0,
                rank=clip_row.rank,
                start_time=start_time,
                end_time=end_time,
                overall_score=clip_row.overall_score,
                confidence=clip_row.confidence,
                hook_caption=hook_caption,
            )
            out_mp4 = tmp_dir / f"rerender_{clip_row.id}.mp4"
            style = CaptionStyle(caption_style)
            mp4_path, thumb_path = render_vertical_clip(
                source_video_path=hq_seg,
                output_path=out_mp4,
                clip=ranked,
                start_offset_in_source=0.0,
                watermark_text=watermark,
                enable_captions=style != CaptionStyle.NONE,
                caption_style=style,
                show_hook_banner=show_hook_banner,
            )
            r2_key = f"clips/{user.id}/{job.id}/{mp4_path.name}"
            storage.upload_file(mp4_path, r2_key, content_type="video/mp4")
            clip_row.r2_key = r2_key
            if thumb_path:
                t_key = f"clips/{user.id}/{job.id}/{thumb_path.name}"
                storage.upload_file(thumb_path, t_key, content_type="image/jpeg")
                clip_row.thumbnail_r2_key = t_key
            await db.commit()


@app.function(
    image=worker_image,
    cpu=4,
    memory=4096,
    timeout=300,
    secrets=[modal.Secret.from_name("twitchvision-secrets")],
)
def rerender_clip_job(
    clip_id: str,
    start_time: float,
    end_time: float,
    hook_caption: str,
    caption_style: str,
    show_hook_banner: bool,
) -> None:
    """Modal entrypoint to trim & re-render an existing clip."""
    asyncio.run(
        _run_rerender_async(
            clip_id, start_time, end_time, hook_caption, caption_style, show_hook_banner
        )
    )
