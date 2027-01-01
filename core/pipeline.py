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
from concurrent.futures import ThreadPoolExecutor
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
    attach_words,
    discover_candidates_from_audio,
    discover_candidates_from_map,
    is_custom_search,
    max_window_sec,
    overlap_ratio,
    peak_window,
    rank_score,
    triage_candidates_by_transcript,
    verify_and_rank_clips,
)
from core.render import render_vertical_clip
from core.transcribe import (
    InvalidMediaError,
    TranscriptionQuotaError,
    split_audio,
    transcribe_audio_file,
)

logger = logging.getLogger(__name__)

# Longer than this, a video is listened to by Gemini instead of transcribed in full
FULL_TRANSCRIBE_MAX_SEC = 1500.0
LISTEN_SLICE_SEC = 1800
STRONG_REACTION_SCORE = 7.0
# With chat for less than this share of the video's minutes, the whole video is listened to as well
MIN_CHAT_COVERAGE = 0.9
# Longer videos than this would take too much of the free listening allowance in one run
THIN_CHAT_LISTEN_MAX_SEC = 8 * 3600
# Clips encoded at once; each 1080p encode also uses several cores itself
PARALLEL_RENDERS = 3

ProgressCallback = Callable[[PipelineProgress], None]


def _emit(cb: Optional[ProgressCallback], stage: str, percent: int, message: str) -> None:
    if cb:
        cb(PipelineProgress(stage=stage, percent=percent, message=message))


def _passes_quality_gate(
    clip: RankedClip,
    min_score: float,
    min_confidence: float,
    allow_passive_react: bool = False,
    custom_search: bool = False,
) -> bool:
    if custom_search:
        # The person asked for something specific: matching it matters more than being a banger
        return clip.standalone_approved and clip.intent_match_score >= 6.0 and clip.overall_score >= 4.0
    # Reacting to something is much of what some streamers do: a strong one still counts
    if clip.is_passive_react and not allow_passive_react and clip.overall_score < STRONG_REACTION_SCORE:
        return False
    return (
        clip.standalone_approved
        and clip.overall_score >= min_score
        and clip.confidence >= min_confidence
    )


def _distinct(clips: List[RankedClip], limit: int) -> List[RankedClip]:
    """Best first, without two clips of the same moment."""
    kept: List[RankedClip] = []
    for c in clips:
        if all(overlap_ratio(c.start_time, c.end_time, k.start_time, k.end_time) < 0.3 for k in kept):
            kept.append(c)
        if len(kept) >= limit:
            break
    return kept


def _transcribe_window(source: str, audio_out: Path, start: float, duration: float) -> Optional[List[TranscriptSegment]]:
    try:
        audio = extract_audio_mp3(source, audio_out, start_time=start, duration=duration)
        return transcribe_audio_file(audio, offset_seconds=start)
    except TranscriptionQuotaError:
        raise
    except (InvalidMediaError, RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("Could not transcribe %.1fs-%.1fs: %s", start, start + duration, exc)
        audio_out.unlink(missing_ok=True)
        return None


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
        custom_search = is_custom_search(custom_prompt)
        video_context = f'The video is "{meta.title}" by {meta.channel or "an unknown creator"}.'
        is_freeform = scan_mode == ScanMode.DEEP_FREEFORM or custom_search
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
                    sample_channel=meta.channel or "",
                    # Too long to listen to, so partly read chat is all there is
                    read_slices_if_incomplete=effective_end - start_offset > THIN_CHAT_LISTEN_MAX_SEC,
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
                # No chat replay: the transcript alone can still find moments
                _emit(progress_cb, "hype", 25, "Chat replay unavailable; continuing with full-audio transcript...")

        # Stage 2: Transcript & Candidate Discovery
        segments: List[TranscriptSegment] = [
            s for s in (cached_segments or []) if s.end >= start_offset
        ]
        candidates: List[CandidateWindow] = []
        transcript_covers_video = bool(cached_segments) and start_offset == 0

        if is_youtube and not segments:
            vtt_path = download_youtube_subtitles(meta.url, work_dir / "subs")
            if vtt_path:
                segments = parse_vtt_subtitles(vtt_path)

        # Twitch often gives this server only scraps of a chat, so most of the video has no spikes to find
        chat_thin = bool(
            not is_youtube
            and not is_freeform
            and messages
            and len({int(m.timestamp // 60) for m in messages}) < (effective_end - start_offset) / 60 * MIN_CHAT_COVERAGE
            and effective_end - start_offset <= THIN_CHAT_LISTEN_MAX_SEC
        )

        # Without enough chat or a replay graph, the only way to find moments is to go through it all
        if is_freeform or not hype_moments or chat_thin:
            try:
                audio_src = meta.audio_url or meta.hls_low_url
                full_audio = None
                if not segments:
                    if not audio_src:
                        raise RuntimeError("No audio or HLS stream URL found for VOD")
                    _emit(progress_cb, "transcribe", 40, "Extracting the audio...")
                    full_audio = extract_audio_mp3(
                        audio_src,
                        work_dir / "full_audio.mp3",
                        start_time=start_offset if start_offset > 0 else None,
                        duration=(effective_end - start_offset) if start_offset > 0 else None,
                    )
                    if effective_end - start_offset <= FULL_TRANSCRIBE_MAX_SEC:
                        try:
                            segments = transcribe_audio_file(full_audio, offset_seconds=start_offset)
                            transcript_covers_video = start_offset == 0
                        except TranscriptionQuotaError as exc:
                            logger.warning("Transcription allowance used up, listening instead: %s", exc)

                _emit(progress_cb, "discover", 55, "Going through the whole video for matching moments...")
                search_args = dict(
                    hype_moments=hype_moments,
                    vod_duration=effective_end,
                    preset=preset,
                    custom_prompt=custom_prompt,
                    max_candidates=settings.MAX_CANDIDATE_WINDOWS,
                    target_duration_range=target_duration_range,
                    video_context=video_context,
                )
                if segments:
                    candidates = discover_candidates_from_map(segments=segments, **search_args)
                else:
                    slices = [
                        (path, start_offset + i * LISTEN_SLICE_SEC)
                        for i, path in enumerate(split_audio(full_audio, LISTEN_SLICE_SEC))
                    ]
                    candidates = discover_candidates_from_audio(slices, LISTEN_SLICE_SEC, **search_args)
                if not candidates and custom_search:
                    raise RuntimeError(
                        "Nothing in this video matched your search. Try describing it another way."
                    )
            except Exception as exc:
                if not chat_thin:
                    raise
                # The free allowances can run out; the chat that was read still gives some moments
                logger.warning("Could not go through the whole video, using chat: %s", exc)
                candidates = []

        if not candidates and hype_moments and not is_freeform:
            _emit(progress_cb, "hype", 40, "Picking the moments chat reacted to...")
            for idx, m in enumerate(hype_moments[: settings.MAX_CANDIDATE_WINDOWS]):
                win_start, win_end = peak_window(
                    m.peak_time, effective_end, target_duration_range, is_replay_peak=m.message_count == 0
                )
                reason = (
                    "viewers rewatch this part"
                    if m.message_count == 0
                    else f"chat spiked at {m.peak_time - win_start:.0f}s into the clip ({', '.join(m.top_emotes[:3])})"
                )
                if m.sample_messages:
                    reason += f"; viewers typed: {' | '.join(m.sample_messages)}"
                candidates.append(
                    CandidateWindow(
                        candidate_id=idx, start_time=win_start, end_time=win_end, reason=reason, hype_moment=m
                    )
                )

        # Words we already have (cached transcript or subtitles) cost nothing
        all_words = [w for s in segments for w in s.words]
        for c in candidates:
            c.words = [w for w in all_words if c.start_time - 0.1 <= w.start <= c.end_time + 0.1]
            c.transcript_text = " ".join(w.word for w in c.words) or " ".join(
                s.text for s in segments if c.start_time <= s.start < c.end_time
            )

        # Everything else is transcribed only once it makes the shortlist
        audio_sources = [s for s in dict.fromkeys((meta.audio_url or meta.hls_low_url, meta.hls_low_url)) if s]
        unusable_ids: set[int] = set()
        quota_used_up = False

        def _add_words(cands: List[CandidateWindow]) -> List[CandidateWindow]:
            """Transcribe any of these that lack word timings. Muted ones are left out of the result."""
            nonlocal quota_used_up
            for c in cands:
                if c.words or c.candidate_id in unusable_ids or quota_used_up:
                    continue
                try:
                    segs = None
                    for src in audio_sources:
                        segs = _transcribe_window(
                            src, work_dir / f"win_{c.candidate_id}.mp3", c.start_time, c.end_time - c.start_time
                        )
                        if segs is not None:
                            break
                except TranscriptionQuotaError as exc:
                    # Clips without captions beat no clips
                    logger.warning("Transcription allowance used up: %s", exc)
                    quota_used_up = True
                    continue
                if segs is None:
                    unusable_ids.add(c.candidate_id)
                    continue
                c.words = [w for s in segs for w in s.words]
                c.transcript_text = " ".join(s.text for s in segs)
                if not is_youtube and not is_freeform:
                    segments.extend(segs)
            return [c for c in cands if c.candidate_id not in unusable_ids]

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
            max_proxy = max_window_sec(target_duration_range)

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
                max_clips=max_clips,
                video_context=video_context,
                add_words=_add_words,
            )

        allow_passive = any(
            kw in custom_prompt.lower() for kw in ("react", "video", "watch", "sketch")
        )
        def _passing() -> List[RankedClip]:
            found = [
                c for c in evaluated_all
                if _passes_quality_gate(
                    c, min_score, min_confidence,
                    allow_passive_react=allow_passive, custom_search=custom_search,
                )
            ]
            found.sort(key=lambda c: rank_score(c, custom_prompt), reverse=True)
            return _distinct(found, len(found))

        evaluated_all.extend(_verify_batch(batch1))
        passing = _passing()

        if len(passing) < max_clips and batch2:
            _emit(progress_cb, "verify", 78, "Expanding search to secondary candidates to meet quality gate...")
            evaluated_all.extend(_verify_batch(batch2[: settings.MAX_MULTIMODAL_CANDIDATES]))
            passing = _passing()

        cand_by_id = {c.candidate_id: c for c in candidates}

        def _take(ordered: List[RankedClip]) -> List[RankedClip]:
            """The first max_clips that have usable audio, each with its caption words."""
            taken: List[RankedClip] = []
            for clip in ordered:
                if len(taken) >= max_clips:
                    break
                cand = cand_by_id.get(clip.candidate_id)
                if cand and not _add_words([cand]):
                    continue
                if cand:
                    attach_words(clip, cand, target_duration_range)
                taken.append(clip)
            return taken

        final_clips = _take(passing)
        if not final_clips:
            # Better to hand over the closest thing than nothing, but never something off-request
            close = [
                c for c in evaluated_all
                if c.standalone_approved
                and (c.intent_match_score >= 5.0 if custom_search else c.overall_score >= 4.5)
                and (custom_search or allow_passive or not c.is_passive_react)
            ]
            close.sort(key=lambda c: rank_score(c, custom_prompt), reverse=True)
            final_clips = _take(_distinct(close, len(close)))
        if not final_clips and allow_fallback_if_none_pass:
            evaluated_all.sort(key=lambda c: c.overall_score, reverse=True)
            final_clips = evaluated_all[:max_clips]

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

        # The only record of why moments were turned down: the report file doesn't outlive the worker
        print(f"Judged {len(evaluated_all)} of {len(candidates)} moments, {len(passing)} passed")
        for r in evaluated_all:
            print(
                f"  {r.start_time:.0f}-{r.end_time:.0f}s score={r.overall_score} confidence={r.confidence} "
                f"stands_alone={r.standalone_approved} passive={r.is_passive_react}"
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
            transcript_covers_video=transcript_covers_video,
            avg_selected_score=round(avg_score, 2),
            avg_selected_confidence=round(avg_conf, 1),
            candidates=eval_records,
        )
        eval_path = out_dir / f"vod_{meta.vod_id}_eval_report.json"
        eval_path.write_text(json.dumps(eval_report.model_dump(), indent=2), encoding="utf-8")

        # Stage 4: Render final clips that passed quality gate
        _emit(progress_cb, "render", 88, f"Rendering {len(final_clips)} vertical 1080p clips...")
        high_url = meta.hls_high_url or meta.hls_low_url
        def _render(clip: RankedClip) -> ClipResult:
            out_mp4 = out_dir / f"vod_{meta.vod_id}_clip_{clip.rank}_score_{clip.overall_score:.1f}.mp4"
            effective_style = caption_style if enable_captions else CaptionStyle.NONE
            # Straight from the stream in one encode, without cutting a local copy first
            mp4_path, thumb_path = render_vertical_clip(
                source_video_path=high_url,
                output_path=out_mp4,
                clip=clip,
                start_offset_in_source=clip.start_time,
                watermark_text=watermark_text,
                enable_captions=enable_captions,
                caption_style=effective_style,
                show_hook_banner=show_hook_banner,
            )
            return ClipResult(
                clip=clip,
                local_path=str(mp4_path),
                thumbnail_path=str(thumb_path) if thumb_path else None,
                duration_seconds=max(10.0, clip.end_time - clip.start_time),
                file_size_bytes=mp4_path.stat().st_size,
            )

        with ThreadPoolExecutor(max_workers=PARALLEL_RENDERS) as pool:
            results: List[ClipResult] = list(pool.map(_render, final_clips))

        if not results:
            if custom_search:
                raise RuntimeError(
                    "Nothing in this video matched your search. Try describing it another way."
                )
            raise RuntimeError(
                "No clips could be generated (all candidate segments were muted or below quality threshold)."
            )

        _emit(progress_cb, "complete", 100, f"Generated {len(results)} clips (passed gate: {len(passing)}/{len(evaluated_all)})")
        return meta, results, segments, eval_report
