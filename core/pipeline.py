"""
Unified TwitchVision 5-Stage Clipping Pipeline Orchestrator.
Includes:
- Preset-aware Twitch hype detection
- Transcript-first triage before video upload
- Multi-batch quality gate (expands search instead of rendering 4/10 duds)
- Structured PipelineEvalReport saved for observability & tuning
"""
import json
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, List, Optional

from core.config import get_settings
from core.hype import analyze_chat_hype, detect_youtube_heatmap_moments
from core.ingest import (
    VodAccessError,
    download_chat_only,
    download_youtube_media,
    download_youtube_subtitles,
    extract_audio_mp3,
    extract_hls_segment,
    fetch_channel_emotes,
    fetch_vod_metadata,
    fetch_youtube_heatmap,
    parse_vtt_subtitles,
)
from core.models import (
    AIMode,
    CandidateEvalRecord,
    CandidateWindow,
    CaptionStyle,
    ClipResult,
    PipelineEvalReport,
    PipelineProgress,
    PromptPreset,
    RankedClip,
    ScanMode,
    TranscriptSegment,
    VodMetadata,
)
from core.ranker import (
    discover_candidates_from_map,
    triage_candidates_by_transcript,
    verify_and_rank_clips,
)
from core.render import render_vertical_clip
from core.transcribe import InvalidMediaError, transcribe_audio_file

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[PipelineProgress], None]


def _emit(cb: Optional[ProgressCallback], stage: str, percent: int, message: str) -> None:
    if cb:
        cb(PipelineProgress(stage=stage, percent=percent, message=message))


def _passes_quality_gate(
    clip: RankedClip,
    min_score: float,
    min_confidence: float,
    allow_passive_react: bool = False,
) -> bool:
    if clip.is_passive_react and not allow_passive_react:
        return False
    return (
        clip.standalone_approved
        and clip.overall_score >= min_score
        and clip.confidence >= min_confidence
    )


def run_clipping_pipeline(
    vod_url_or_id: str,
    preset: PromptPreset = PromptPreset.FUNNIEST,
    custom_prompt: str = "",
    ai_mode: AIMode = AIMode.STANDARD,
    scan_mode: ScanMode = ScanMode.PRESET_HYPE,
    max_clips: int = 3,
    min_score: float = 6.0,
    min_confidence: float = 65.0,
    allow_fallback_if_none_pass: bool = False,
    enable_captions: bool = True,
    caption_style: CaptionStyle = CaptionStyle.BOLD_YELLOW,
    show_hook_banner: bool = False,
    lookback_minutes: Optional[int] = None,
    target_duration_range: str = "30-60",
    watermark_text: Optional[str] = None,
    output_dir: Optional[Path] = None,
    cached_segments: Optional[List[TranscriptSegment]] = None,
    oauth_token: Optional[str] = None,
    progress_cb: Optional[ProgressCallback] = None,
) -> tuple[VodMetadata, List[ClipResult], List[TranscriptSegment], PipelineEvalReport]:
    """
    Execute the 5-stage pipeline and return (metadata, rendered_clips, transcript_segments, eval_report).
    """
    settings = get_settings()
    out_dir = output_dir or settings.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="tv_job_") as tmp:
        work_dir = Path(tmp)

        # Stage 0 & 1: Metadata + Chat (optional in deep_freeform mode)
        _emit(progress_cb, "ingest", 10, "Fetching Twitch VOD metadata and chat replay...")
        meta = fetch_vod_metadata(vod_url_or_id)
        if meta.is_live and lookback_minutes is None:
            lookback_minutes = 30
        start_offset = (
            max(0.0, meta.duration_seconds - (lookback_minutes * 60.0))
            if lookback_minutes and meta.duration_seconds > 0
            else 0.0
        )
        # Keep 15s safety buffer behind live edge so HLS segments are flushed
        effective_end = (
            max(0.0, meta.duration_seconds - 15.0)
            if meta.is_live and meta.duration_seconds > 30.0
            else meta.duration_seconds
        )
        is_youtube = meta.source == "youtube" or meta.vod_id.startswith("yt_")
        is_freeform = scan_mode == ScanMode.DEEP_FREEFORM or bool(custom_prompt.strip())
        messages = []
        hype_moments = []

        if is_youtube:
            _emit(progress_cb, "ingest", 15, "Downloading YouTube video via yt-dlp...")
            local_yt = download_youtube_media(meta.url, work_dir)
            meta.audio_url = str(local_yt)
            meta.hls_low_url = str(local_yt)
            meta.hls_high_url = str(local_yt)
            _emit(progress_cb, "hype", 25, "Analyzing YouTube replay heatmap...")
            heatmap = fetch_youtube_heatmap(meta.url)
            hype_moments = detect_youtube_heatmap_moments(heatmap, effective_end)
        else:
            try:
                chat_path = download_chat_only(
                    meta.vod_id,
                    work_dir / "chat",
                    oauth_token=oauth_token,
                    vod_duration=effective_end,
                    start_offset_sec=start_offset,
                )
                _emit(progress_cb, "hype", 25, "Analyzing Twitch chat emotes and velocity spikes...")
                extra_emotes = fetch_channel_emotes(meta.channel) if meta.channel else None
                messages, hype_moments = analyze_chat_hype(
                    chat_path,
                    effective_end,
                    preset=preset.value,
                    extra_comedy_emotes=extra_emotes,
                )
                if start_offset > 0:
                    hype_moments = [m for m in hype_moments if m.peak_time >= start_offset]
            except VodAccessError:
                if not is_freeform:
                    raise
                _emit(progress_cb, "hype", 25, "Chat replay unavailable; continuing with full-audio transcript...")

        # Stage 2: Transcript & Candidate Discovery
        segments: List[TranscriptSegment] = cached_segments or []
        candidates: List[CandidateWindow] = []

        if is_youtube and not segments:
            vtt_path = download_youtube_subtitles(meta.url, work_dir / "subs")
            if vtt_path:
                segments = parse_vtt_subtitles(vtt_path)

        if scan_mode == ScanMode.DEEP_FREEFORM or custom_prompt.strip() or (is_youtube and not hype_moments):
            if not segments:
                _emit(progress_cb, "transcribe", 40, "Extracting audio and transcribing via Groq Whisper...")
                audio_src = meta.audio_url or meta.hls_low_url
                if not audio_src:
                    raise RuntimeError("No audio or HLS stream URL found for VOD")
                full_audio = extract_audio_mp3(
                    audio_src,
                    work_dir / "full_audio.mp3",
                    start_time=start_offset if start_offset > 0 else None,
                    duration=(effective_end - start_offset) if start_offset > 0 else None,
                )
                segments = transcribe_audio_file(full_audio, offset_seconds=start_offset)

            _emit(progress_cb, "discover", 55, "Matching transcript and chat spikes to your prompt...")
            candidates = discover_candidates_from_map(
                segments=segments,
                hype_moments=hype_moments,
                vod_duration=meta.duration_seconds,
                preset=preset,
                custom_prompt=custom_prompt,
                max_candidates=settings.MAX_CANDIDATE_WINDOWS,
                target_duration_range=target_duration_range,
            )
        else:
            # Preset Hype Mode: Transcribe top 12 peak-anchored windows in parallel (~$0.007)
            from concurrent.futures import ThreadPoolExecutor

            _emit(progress_cb, "transcribe", 40, "Transcribing top hype windows via Groq Whisper...")
            top_moments = hype_moments[: settings.MAX_CANDIDATE_WINDOWS]
            audio_src = meta.audio_url or meta.hls_low_url
            is_story = target_duration_range == "60-90"

            def _transcribe_moment(idx_m):
                idx, m = idx_m
                win_start = max(0.0, m.start_time - (15.0 if is_story else 0.0))
                dur = (
                    min(90.0, max(55.0, m.end_time - win_start + 15.0))
                    if is_story
                    else min(55.0 if target_duration_range == "30-60" else 35.0, max(20.0, m.end_time - m.start_time))
                )
                audio_out = work_dir / f"win_{idx}.mp3"
                win_segs = None
                sources = [s for s in (audio_src, meta.hls_low_url) if s]
                # Deduplicate while preserving order
                unique_sources = list(dict.fromkeys(sources))

                for src_idx, src in enumerate(unique_sources):
                    try:
                        win_audio = extract_audio_mp3(
                            src,
                            audio_out,
                            start_time=win_start,
                            duration=dur,
                        )
                        win_segs = transcribe_audio_file(win_audio, offset_seconds=win_start)
                        break
                    except (InvalidMediaError, RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
                        logger.warning(
                            "Skipping/retrying moment %d (%.1fs-%.1fs) from source %d/%d: %s",
                            idx,
                            win_start,
                            win_start + dur,
                            src_idx + 1,
                            len(unique_sources),
                            exc,
                        )
                        audio_out.unlink(missing_ok=True)
                        win_segs = None

                if win_segs is None:
                    return None

                win_words = [w for s in win_segs for w in s.words]
                cand = CandidateWindow(
                    candidate_id=idx,
                    start_time=win_start,
                    end_time=win_start + dur,
                    reason=f"Chat spike z={m.velocity_zscore:.1f} ({','.join(m.top_emotes[:3])})",
                    hype_moment=m,
                    transcript_text=" ".join(s.text for s in win_segs),
                    words=win_words,
                )
                return win_segs, cand

            if top_moments:
                with ThreadPoolExecutor(max_workers=min(4, len(top_moments))) as pool:
                    for item in pool.map(_transcribe_moment, enumerate(top_moments)):
                        if item is None:
                            continue
                        win_segs, cand = item
                        segments.extend(win_segs)
                        candidates.append(cand)
                if not candidates:
                    raise RuntimeError("All hype moment audio windows failed or were muted.")

        if segments and candidates:
            all_words = [w for s in segments for w in s.words]
            for c in candidates:
                if not c.words:
                    c.words = [w for w in all_words if c.start_time - 0.1 <= w.start <= c.end_time + 0.1]

        # Stage 2.5: Cheap text-only triage to prioritize non-silent, funny/engaging windows
        batch1 = triage_candidates_by_transcript(
            candidates,
            preset=preset,
            custom_prompt=custom_prompt,
            top_k=settings.MAX_MULTIMODAL_CANDIDATES,
        )
        batch1_ids = {c.candidate_id for c in batch1}
        batch2 = [c for c in candidates if c.candidate_id not in batch1_ids]

        # Stage 3: Low-res multimodal verification + multi-batch expansion if needed
        _emit(progress_cb, "verify", 70, "Verifying top candidates with Gemini multimodal AI...")
        low_url = meta.hls_low_url or meta.hls_high_url
        evaluated_all: List[RankedClip] = []

        def _verify_batch(batch: List[CandidateWindow]) -> List[RankedClip]:
            if not batch:
                return []
            from concurrent.futures import ThreadPoolExecutor

            max_proxy = 95.0 if target_duration_range == "60-90" else 60.0

            def _fetch_proxy(c: CandidateWindow) -> bool:
                dur = min(max_proxy, max(15.0, c.end_time - c.start_time))
                proxy_path = work_dir / f"proxy_{c.candidate_id}.mp4"
                try:
                    extract_hls_segment(low_url, proxy_path, c.start_time, dur, reencode_low_res=True)
                    if not proxy_path.exists() or proxy_path.stat().st_size < 1024:
                        logger.warning("Proxy segment too small for candidate %d; skipping.", c.candidate_id)
                        return False
                    c.proxy_clip_path = str(proxy_path)
                    return True
                except Exception as exc:
                    logger.warning("Proxy extraction failed for candidate %d; skipping: %s", c.candidate_id, exc)
                    proxy_path.unlink(missing_ok=True)
                    return False

            with ThreadPoolExecutor(max_workers=min(4, len(batch))) as pool:
                ok_flags = list(pool.map(_fetch_proxy, batch))

            valid_batch = [c for c, ok in zip(batch, ok_flags, strict=True) if ok]
            if not valid_batch:
                return []

            return verify_and_rank_clips(
                candidates=valid_batch,
                preset=preset,
                custom_prompt=custom_prompt,
                ai_mode=ai_mode,
                target_duration_range=target_duration_range,
            )

        allow_passive = any(
            kw in custom_prompt.lower() for kw in ("react", "video", "watch", "sketch")
        )
        evaluated_all.extend(_verify_batch(batch1))
        passing = [
            c for c in evaluated_all
            if _passes_quality_gate(c, min_score, min_confidence, allow_passive_react=allow_passive)
        ]

        if len(passing) < max_clips and batch2:
            _emit(progress_cb, "verify", 78, "Expanding search to secondary candidates to meet quality gate...")
            evaluated_all.extend(_verify_batch(batch2[: settings.MAX_MULTIMODAL_CANDIDATES]))
            passing = [
                c for c in evaluated_all
                if _passes_quality_gate(c, min_score, min_confidence, allow_passive_react=allow_passive)
            ]

        passing.sort(
            key=lambda c: (c.overall_score * 0.6 + c.intent_match_score * 0.4),
            reverse=True,
        )

        if not passing and allow_fallback_if_none_pass:
            evaluated_all.sort(key=lambda c: c.overall_score, reverse=True)
            final_clips = evaluated_all[:max_clips]
        else:
            final_clips = passing[:max_clips]

        for idx, clip in enumerate(final_clips, 1):
            clip.rank = idx

        # Build structured eval report for observability
        eval_by_cid = {r.candidate_id: r for r in evaluated_all}
        selected_ids = {c.candidate_id for c in final_clips}
        eval_records: List[CandidateEvalRecord] = []
        for c in candidates:
            r = eval_by_cid.get(c.candidate_id)
            if c.candidate_id in selected_ids:
                decision = "selected"
            elif r is not None:
                decision = "rejected_by_gate"
            else:
                decision = "not_verified"
            eval_records.append(
                CandidateEvalRecord(
                    candidate_id=c.candidate_id,
                    start_time=c.start_time,
                    end_time=c.end_time,
                    peak_time=c.hype_moment.peak_time if c.hype_moment else None,
                    chat_zscore=c.hype_moment.velocity_zscore if c.hype_moment else 0.0,
                    top_emotes=c.hype_moment.top_emotes if c.hype_moment else [],
                    transcript_text=c.transcript_text,
                    overall_score=r.overall_score if r else None,
                    confidence=r.confidence if r else None,
                    intent_match_score=r.intent_match_score if r else None,
                    standalone_approved=r.standalone_approved if r else None,
                    proof_of_humor=r.proof_of_humor if r else "",
                    decision=decision,
                )
            )

        avg_score = (
            sum(c.overall_score for c in final_clips) / len(final_clips) if final_clips else 0.0
        )
        avg_conf = (
            sum(c.confidence for c in final_clips) / len(final_clips) if final_clips else 0.0
        )
        eval_report = PipelineEvalReport(
            vod_id=meta.vod_id,
            vod_title=meta.title,
            preset=preset.value,
            custom_prompt=custom_prompt,
            ai_mode=ai_mode.value,
            total_chat_messages=len(messages),
            total_hype_moments=len(hype_moments),
            candidates_evaluated=len(evaluated_all),
            clips_passed_gate=len(passing),
            avg_selected_score=round(avg_score, 2),
            avg_selected_confidence=round(avg_conf, 1),
            candidates=eval_records,
        )
        eval_path = out_dir / f"vod_{meta.vod_id}_eval_report.json"
        eval_path.write_text(json.dumps(eval_report.model_dump(), indent=2), encoding="utf-8")

        # Stage 4: Render final clips that passed quality gate
        _emit(progress_cb, "render", 88, f"Rendering {len(final_clips)} vertical 1080p clips...")
        high_url = meta.hls_high_url or meta.hls_low_url
        results: List[ClipResult] = []

        for clip in final_clips:
            dur = max(10.0, clip.end_time - clip.start_time)
            hq_seg = work_dir / f"hq_{clip.rank}.mp4"
            extract_hls_segment(high_url, hq_seg, clip.start_time, dur, reencode_low_res=False)

            out_mp4 = out_dir / f"vod_{meta.vod_id}_clip_{clip.rank}_score_{clip.overall_score:.1f}.mp4"
            effective_style = caption_style if enable_captions else CaptionStyle.NONE
            mp4_path, thumb_path = render_vertical_clip(
                source_video_path=hq_seg,
                output_path=out_mp4,
                clip=clip,
                start_offset_in_source=0.0,
                watermark_text=watermark_text,
                enable_captions=enable_captions,
                caption_style=effective_style,
                show_hook_banner=show_hook_banner,
            )
            results.append(
                ClipResult(
                    clip=clip,
                    local_path=str(mp4_path),
                    thumbnail_path=str(thumb_path) if thumb_path else None,
                    duration_seconds=dur,
                    file_size_bytes=mp4_path.stat().st_size,
                )
            )

        if not results:
            raise RuntimeError(
                "No clips could be generated (all candidate segments were muted or below quality threshold)."
            )

        _emit(progress_cb, "complete", 100, f"Generated {len(results)} clips (passed gate: {len(passing)}/{len(evaluated_all)})")
        return meta, results, segments, eval_report
