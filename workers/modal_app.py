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


FULL_TRANSCRIPT_NAME = "transcript_full.json"


def _run_call(coro) -> None:
    """
    Run one worker call on its own event loop. Modal reuses warm containers, and a pooled database
    connection only works on the loop that opened it, so the pool is emptied before the loop ends.
    """

    async def _main() -> None:
        from api.db import engine

        try:
            await coro
        finally:
            await engine.dispose()

    asyncio.run(_main())


async def _run_job_async(job_id: str) -> None:
    from sqlalchemy import select

    from api.db import AsyncSessionLocal
    from api.models_db import WATERMARKED_TIERS, Clip, Job, JobStatus, User, VodCache
    from api.services.chat import chat_key, unpack
    from api.services.credits import estimate_job_credits, refund_credits
    from api.services.storage import R2Storage
    from core.captions import caption_block
    from core.models import AIMode, PipelineProgress, PromptPreset, ScanMode, TranscriptSegment
    from core.pipeline import run_clipping_pipeline

    storage = R2Storage()

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Job).where(Job.id == job_id))
        job = res.scalar_one_or_none()
        if not job:
            return

        user = None
        if job.user_id:
            user_res = await db.execute(select(User).where(User.id == job.user_id))
            user = user_res.scalar_one_or_none()
            if not user:
                return
        elif not job.guest_session_id:
            return

        job.status = JobStatus.RUNNING.value
        job.stage = "ingest"
        job.progress_percent = 5
        await db.commit()

        # Check cached transcript in R2
        cached_segments = None
        cache_res = await db.execute(select(VodCache).where(VodCache.vod_id == job.vod_id))
        vod_cache = cache_res.scalar_one_or_none()
        # Older cache files could hold only a few short windows, which broke later searches
        had_cache = bool(
            vod_cache
            and vod_cache.transcript_r2_key
            and vod_cache.transcript_r2_key.endswith(FULL_TRANSCRIPT_NAME)
        )
        if had_cache and storage.enabled:
            raw_segs = storage.download_json(vod_cache.transcript_r2_key)
            if raw_segs:
                cached_segments = [TranscriptSegment(**s) for s in raw_segs]

        # Chat the visitor's browser read for this video, if it sent any
        browser_chat = None
        if user and storage.enabled:
            try:
                stored = storage.download_bytes(chat_key(user.id))
                browser_chat = unpack(stored, job.vod_id) if stored else None
            except Exception as exc:
                print(f"[job={job_id}] No chat from the browser: {type(exc).__name__}")

        job_cfg = {
            "id": job.id,
            "user_id": user.id if user else None,
            "guest_session_id": job.guest_session_id,
            "vod_id": job.vod_id,
            "vod_url": job.vod_url,
            "vod_duration_seconds": job.vod_duration_seconds,
            "preset": job.preset,
            "custom_prompt": job.custom_prompt,
            "ai_mode": job.ai_mode,
            "scan_mode": job.scan_mode,
            "max_clips": job.max_clips,
            "enable_captions": job.enable_captions,
            "lookback_minutes": job.lookback_minutes,
            "target_duration_range": getattr(job, "target_duration_range", "30-60"),
            "credits_reserved": job.credits_reserved,
            "watermark": (
                "TwitchVision.ai"
                if (not user or user.tier in WATERMARKED_TIERS)
                else None
            ),
        }

    loop = asyncio.get_running_loop()

    async def _persist_progress(stage: str, percent: int) -> None:
        try:
            from sqlalchemy import update

            async with AsyncSessionLocal() as pdb:
                await pdb.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(stage=stage, progress_percent=percent)
                )
                await pdb.commit()
        except Exception:
            pass

    def on_progress(p: PipelineProgress) -> None:
        print(f"[job={job_id}] {p.stage} ({p.percent}%): {p.message}")
        try:
            asyncio.run_coroutine_threadsafe(_persist_progress(p.stage, p.percent), loop)
        except Exception:
            pass

    try:
        meta, results, segments, _eval_report = await asyncio.to_thread(
            run_clipping_pipeline,
            vod_url_or_id=job_cfg["vod_url"],
            preset=PromptPreset(job_cfg["preset"]),
            custom_prompt=job_cfg["custom_prompt"],
            ai_mode=AIMode(job_cfg["ai_mode"]),
            scan_mode=ScanMode(job_cfg["scan_mode"]),
            max_clips=job_cfg["max_clips"],
            enable_captions=job_cfg["enable_captions"],
            lookback_minutes=job_cfg["lookback_minutes"],
            target_duration_range=job_cfg["target_duration_range"],
            watermark_text=job_cfg["watermark"],
            cached_segments=cached_segments,
            browser_chat=browser_chat,
            progress_cb=on_progress,
        )

        # Upload transcript cache + rendered MP4s & thumbnails to R2 before opening DB session
        t_key = None
        if segments and storage.enabled and not had_cache and _eval_report.transcript_covers_video:
            t_key = f"cache/{job_cfg['vod_id']}/{FULL_TRANSCRIPT_NAME}"
            storage.upload_json([s.model_dump() for s in segments], t_key)

        owner_prefix = job_cfg["user_id"] or f"guest/{job_cfg['guest_session_id']}"
        uploaded_clips: list[tuple] = []
        for item in results:
            mp4_path = Path(item.local_path)
            r2_key = f"clips/{owner_prefix}/{job_cfg['id']}/{mp4_path.name}"
            storage.upload_file(mp4_path, r2_key, content_type="video/mp4")

            thumb_r2_key = None
            if item.thumbnail_path:
                tp = Path(item.thumbnail_path)
                thumb_r2_key = f"clips/{owner_prefix}/{job_cfg['id']}/{tp.name}"
                storage.upload_file(tp, thumb_r2_key, content_type="image/jpeg")

            uploaded_clips.append((item, r2_key, thumb_r2_key))

        # Phase 3: Fresh DB session to persist clips, cache, and completion
        async with AsyncSessionLocal() as db:
            res = await db.execute(select(Job).where(Job.id == job_id))
            job = res.scalar_one()

            if t_key:
                cache_res = await db.execute(
                    select(VodCache).where(VodCache.vod_id == job_cfg["vod_id"])
                )
                vod_cache = cache_res.scalar_one_or_none()
                if not vod_cache:
                    db.add(
                        VodCache(
                            vod_id=job_cfg["vod_id"],
                            title=meta.title,
                            channel=meta.channel,
                            duration_seconds=meta.duration_seconds,
                            transcript_r2_key=t_key,
                        )
                    )
                else:
                    vod_cache.transcript_r2_key = t_key

            for item, r2_key, thumb_r2_key in uploaded_clips:
                clip_reason = (
                    getattr(item.clip, "reason", None)
                    or item.clip.proof_of_humor
                    or item.clip.hook_strength
                    or ""
                )
                db.add(
                    Clip(
                        job_id=job.id,
                        user_id=job_cfg["user_id"],
                        vod_id=job_cfg["vod_id"],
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
                        reason=clip_reason,
                        signals_json={
                            "reason": clip_reason,
                            "visual_score": item.clip.visual_score,
                            "audio_score": item.clip.audio_score,
                            "virality_score": item.clip.virality_score,
                            "intent_match_score": item.clip.intent_match_score,
                            # Kept so a trim re-render can use the same facecam layout
                            "webcam": item.clip.webcam.model_dump(mode="json"),
                            "peak": {
                                "time": item.clip.payoff_time,
                                "chat_time": item.clip.chat_peak_time,
                                "replay_time": item.clip.replay_peak_time,
                                "emotes": item.clip.chat_emotes,
                            },
                            # The words burned in, so they can be fixed later
                            "captions": caption_block(
                                item.clip.words, item.clip.start_time, item.clip.end_time
                            )
                            if item.clip.words
                            else None,
                        },
                        hook_caption=item.clip.hook_caption,
                        proof_of_humor=item.clip.proof_of_humor,
                        hook_strength=item.clip.hook_strength,
                        transcription=item.clip.transcription,
                        r2_key=r2_key,
                        thumbnail_r2_key=thumb_r2_key,
                    )
                )

            actual_cost = estimate_job_credits(
                duration_seconds=meta.duration_seconds or job_cfg["vod_duration_seconds"],
                scan_mode=ScanMode(job_cfg["scan_mode"]),
                ai_mode=AIMode(job_cfg["ai_mode"]),
                max_clips=len(results),
                has_cached_transcript=bool(cached_segments),
            )
            unused = max(0, job_cfg["credits_reserved"] - actual_cost)
            if unused > 0 and job_cfg["user_id"]:
                await refund_credits(
                    session=db,
                    user_id=job_cfg["user_id"],
                    job_id=job.id,
                    amount=unused,
                    full_refund=False,
                    description=f"Refunded {unused} unused credits ({len(results)}/{job_cfg['max_clips']} clips rendered)",
                )

            job.status = JobStatus.COMPLETED.value
            job.stage = "complete"
            job.progress_percent = 100
            job.credits_charged = job_cfg["credits_reserved"] - unused
            job.completed_at = datetime.now(timezone.utc)
            await db.commit()

    except Exception as exc:
        async with AsyncSessionLocal() as db:
            res = await db.execute(select(Job).where(Job.id == job_id))
            job = res.scalar_one_or_none()
            if job:
                job.status = JobStatus.FAILED.value
                job.stage = "failed"
                job.error_message = str(exc)
                await db.commit()
            if job_cfg["user_id"] and job_cfg["credits_reserved"] > 0:
                await refund_credits(
                    session=db,
                    user_id=job_cfg["user_id"],
                    job_id=job_id,
                    amount=job_cfg["credits_reserved"],
                    full_refund=True,
                    description=f"Full refund after job failure: {str(exc)[:120]}",
                )


@app.function(
    image=worker_image,
    cpu=4,
    memory=4096,
    timeout=1500,
    secrets=[modal.Secret.from_name("twitchvision-secrets")],
)
def process_vod_job(job_id: str) -> None:
    """Modal entrypoint executed asynchronously per VOD job."""
    _run_call(_run_job_async(job_id))


async def _finish_rerender(
    clip_id: str, render_id: str | None, changes: dict, signals_changes: dict, error: str | None
) -> None:
    """Record how a re-render ended, unless a newer one has replaced it."""
    from sqlalchemy import select

    from api.db import AsyncSessionLocal
    from api.models_db import Clip

    async with AsyncSessionLocal() as db:
        res = await db.execute(select(Clip).where(Clip.id == clip_id))
        clip_row = res.scalar_one_or_none()
        if not clip_row:
            return
        signals = dict(clip_row.signals_json or {})
        render = signals.get("render") or {}
        if render_id and render.get("id") != render_id:
            return
        if error:
            signals["render"] = {**render, "status": "failed", "error": error}
        else:
            signals.pop("render", None)
            signals.update(signals_changes)
            for field, value in changes.items():
                setattr(clip_row, field, value)
        clip_row.signals_json = signals
        await db.commit()


async def _run_rerender_async(
    clip_id: str,
    start_time: float,
    end_time: float,
    hook_caption: str,
    caption_style: str,
    show_hook_banner: bool,
    layout_mode: str = "cam_game",
    captions: list | None = None,
    render_id: str | None = None,
) -> None:
    import tempfile

    from sqlalchemy import select

    from api.db import AsyncSessionLocal
    from api.models_db import WATERMARKED_TIERS, Clip, Job, User
    from api.services.storage import R2Storage
    from core.captions import merge_captions
    from core.ingest import (
        download_youtube_media,
        extract_audio_mp3,
        extract_hls_segment,
        fetch_vod_metadata,
    )
    from core.models import CaptionStyle, RankedClip, WebcamRegion
    from core.render import render_vertical_clip
    from core.transcribe import TranscriptionQuotaError, transcribe_audio_file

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

    signals = dict(clip_row.signals_json or {})
    style = CaptionStyle(caption_style)
    try:
        meta = fetch_vod_metadata(job.vod_url)
        high_url = meta.hls_high_url or meta.hls_low_url
        if not high_url:
            raise RuntimeError("No stream URL available")

        watermark = "TwitchVision.ai" if user.tier in WATERMARKED_TIERS else None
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
                webcam=WebcamRegion(**(signals.get("webcam") or {})),
            )
            signals_changes: dict = {"layout": layout_mode}

            def _transcribe():
                audio = extract_audio_mp3(str(hq_seg), tmp_dir / "clip.mp3")
                return [
                    w.model_copy(update={"start": w.start + start_time, "end": w.end + start_time})
                    for seg in transcribe_audio_file(audio)
                    for w in seg.words
                ]

            if style != CaptionStyle.NONE:
                ranked.words, signals_changes["captions"] = merge_captions(
                    signals.get("captions"), captions, start_time, end_time, _transcribe
                )
            elif captions is not None and signals.get("captions"):
                # Captions are off for now, but keep the text the person fixed
                signals_changes["captions"] = {**signals["captions"], "words": captions}

            out_mp4 = tmp_dir / f"rerender_{clip_row.id}.mp4"
            mp4_path, thumb_path = render_vertical_clip(
                source_video_path=hq_seg,
                output_path=out_mp4,
                clip=ranked,
                start_offset_in_source=0.0,
                watermark_text=watermark,
                enable_captions=style != CaptionStyle.NONE,
                caption_style=style,
                show_hook_banner=show_hook_banner,
                layout_mode=layout_mode,
            )
            r2_key = f"clips/{user.id}/{job.id}/{mp4_path.name}"
            storage.upload_file(mp4_path, r2_key, content_type="video/mp4")
            changes = {
                "r2_key": r2_key,
                "start_time": start_time,
                "end_time": end_time,
                "duration_seconds": end_time - start_time,
                "caption_style": caption_style,
            }
            if thumb_path:
                t_key = f"clips/{user.id}/{job.id}/{thumb_path.name}"
                storage.upload_file(thumb_path, t_key, content_type="image/jpeg")
                changes["thumbnail_r2_key"] = t_key
            signals_changes["version"] = render_id
    except Exception as exc:
        print(f"[rerender={clip_id}] failed: {exc}")
        message = (
            str(exc)
            if isinstance(exc, TranscriptionQuotaError)
            else "The video couldn't be re-made."
        )
        await _finish_rerender(clip_id, render_id, {}, {}, message)
        return

    await _finish_rerender(clip_id, render_id, changes, signals_changes, None)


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
    layout_mode: str = "cam_game",
    captions: list | None = None,
    render_id: str | None = None,
) -> None:
    """Modal entrypoint to trim & re-render an existing clip."""
    _run_call(
        _run_rerender_async(
            clip_id,
            start_time,
            end_time,
            hook_caption,
            caption_style,
            show_hook_banner,
            layout_mode,
            captions,
            render_id,
        )
    )
