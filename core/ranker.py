"""
Stage 2B & Stage 3: Intent-Driven Candidate Discovery + Low-Res Multimodal Verification
Uses the official `google-genai` SDK with:
- Structured Pydantic response_schema outputs
- media_resolution="low" (~100 tokens/sec) on 360p proxy clips
- Two-tiered model routing (Flash-Lite standard vs Flash Pro judge)
- Guaranteed Gemini File API cleanup in `finally`
"""
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from core.config import get_settings
from core.models import (
    AIMode,
    CandidateWindow,
    HypeMoment,
    PromptPreset,
    RankedClip,
    TranscriptSegment,
    TranscriptWord,
    WebcamQuadrant,
    WebcamRegion,
)
from core.transcribe import format_annotated_transcript

PRESET_INSTRUCTIONS: Dict[PromptPreset, str] = {
    PromptPreset.FUNNIEST: (
        "Find the genuinely funniest moments: comedic timing, unexpected fails, "
        "hilarious reactions, irony, or contagious laughter that work standalone."
    ),
    PromptPreset.HYPE_PLAYS: (
        "Find the most exciting high-skill gameplay clutches, insane reactions, "
        "unbelievable RNG, or peak hype moments."
    ),
    PromptPreset.RAGE_FAILS: (
        "Find the funniest rage moments, desk slams, catastrophic throws, "
        "instant karma, or pure salt reactions."
    ),
    PromptPreset.STORIES_TAKES: (
        "Find the most engaging stories, bold/funny hot takes, memorable quotes, "
        "or charismatic rants with a clear hook and payoff."
    ),
    PromptPreset.CUSTOM: "Follow the user's custom clipping instruction closely.",
}


class _ProposedInterval(BaseModel):
    start_time: float
    end_time: float
    reason: str


class _ProposalResponse(BaseModel):
    candidates: List[_ProposedInterval]


class _SingleClipEvalSchema(BaseModel):
    overall_score: float = Field(ge=0.0, le=10.0)
    confidence: float = Field(ge=0.0, le=100.0)
    intent_match_score: float = Field(ge=0.0, le=10.0)
    visual_score: float = Field(ge=0.0, le=10.0)
    audio_score: float = Field(ge=0.0, le=10.0)
    virality_score: float = Field(ge=0.0, le=10.0)
    standalone_approved: bool
    is_passive_react: bool = False
    streamer_active_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    wide_action: bool = False
    trim_start_offset_sec: float = Field(ge=0.0)
    trim_end_offset_sec: float = Field(ge=0.0)
    hook_caption: str = ""
    funny_moment_timestamp: str = ""
    visual_description: str = ""
    transcription: str = ""
    proof_of_humor: str = ""
    hook_strength: str = ""
    shareability_reason: str = ""
    webcam_quadrant: WebcamQuadrant = WebcamQuadrant.NONE
    webcam_x: Optional[float] = None
    webcam_y: Optional[float] = None
    webcam_w: Optional[float] = None
    webcam_h: Optional[float] = None


def build_intent_prompt(preset: PromptPreset, custom_prompt: str = "") -> str:
    if custom_prompt.strip():
        if preset == PromptPreset.CUSTOM:
            return f"Primary goal — find and rank clips matching this exact request: {custom_prompt.strip()}"
        base = PRESET_INSTRUCTIONS.get(preset, PRESET_INSTRUCTIONS[PromptPreset.FUNNIEST])
        return f"Primary goal: {custom_prompt.strip()}\nSecondary style guide: {base}"
    return PRESET_INSTRUCTIONS.get(preset, PRESET_INSTRUCTIONS[PromptPreset.FUNNIEST])


def _parse_duration_bounds(target_duration_range: str) -> Tuple[float, float]:
    if target_duration_range == "15-30":
        return 14.0, 32.0
    if target_duration_range == "60-90":
        return 45.0, 92.0
    return 14.0, 60.0


def discover_candidates_from_map(
    segments: List[TranscriptSegment],
    hype_moments: List[HypeMoment],
    vod_duration: float,
    preset: PromptPreset,
    custom_prompt: str = "",
    max_candidates: int = 10,
    target_duration_range: str = "30-60",
) -> List[CandidateWindow]:
    """
    Stage 2B: Read annotated transcript + chat spikes to propose semantic clip intervals.
    """
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured")

    annotated = format_annotated_transcript(segments, hype_moments)
    intent = build_intent_prompt(preset, custom_prompt)

    prompt = f"""You are an expert short-form video editor curating TikTok/Reels/Shorts clips from a Twitch VOD (duration: {vod_duration:.0f}s).

USER INTENT:
{intent}

INSTRUCTIONS:
1. Read the annotated transcript and [CHAT SPIKE] markers below.
2. Select up to {max_candidates} distinct candidate moments that BEST match the user's intent.
3. Align each interval to natural setup-to-payoff boundaries (typically {target_duration_range} seconds long) so the clip starts on the setup/hook and ends right after the reaction.
4. Return timestamps in seconds from VOD start (0 to {vod_duration:.0f}).

ANNOTATED TIMELINE:
{annotated}
"""

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    response = client.models.generate_content(
        model=settings.GEMINI_STANDARD_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_ProposalResponse,
            temperature=0.2,
        ),
    )

    parsed = _ProposalResponse.model_validate_json(response.text)
    windows: List[CandidateWindow] = []
    for idx, item in enumerate(parsed.candidates[:max_candidates]):
        start = max(0.0, item.start_time)
        end = min(vod_duration, max(start + 12.0, item.end_time))
        if end - start > 50.0:
            end = start + 45.0
        windows.append(
            CandidateWindow(
                candidate_id=idx,
                start_time=start,
                end_time=end,
                reason=item.reason,
            )
        )
    return windows


class _TriageResponse(BaseModel):
    selected_ids: List[int]


def triage_candidates_by_transcript(
    candidates: List[CandidateWindow],
    preset: PromptPreset,
    custom_prompt: str = "",
    top_k: int = 6,
) -> List[CandidateWindow]:
    """
    Cheap text-only pre-filter (~$0.0005) over transcribed candidate windows
    to drop silent/boring lobbies before uploading 360p video to Gemini.
    """
    if len(candidates) <= top_k:
        return candidates

    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        return candidates[:top_k]

    intent = build_intent_prompt(preset, custom_prompt)
    lines = []
    for c in candidates:
        txt = (c.transcript_text or "").strip()[:350] or "(no speech detected)"
        lines.append(f"ID {c.candidate_id} | {c.reason} | Speech: \"{txt}\"")

    prompt = (
        f"Select the top {top_k} candidate IDs most likely to satisfy this goal:\n"
        f"{intent}\n\n"
        f"Prefer candidates with clear spoken reaction/comedy/storytelling over silent or generic chatter.\n\n"
        f"CANDIDATES:\n" + "\n".join(lines)
    )

    try:
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        resp = client.models.generate_content(
            model=settings.GEMINI_STANDARD_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_TriageResponse,
                temperature=0.1,
            ),
        )
        selected = _TriageResponse.model_validate_json(resp.text).selected_ids
        by_id = {c.candidate_id: c for c in candidates}
        ordered = [by_id[i] for i in selected if i in by_id]
        # Pad if LLM returned fewer than top_k
        for c in candidates:
            if len(ordered) >= top_k:
                break
            if c not in ordered:
                ordered.append(c)
        return ordered[:top_k]
    except Exception:
        return candidates[:top_k]


def _generate_with_fallback(
    client: genai.Client,
    primary_model: str,
    contents,
    config: types.GenerateContentConfig,
):
    """Retry on transient 503/429 errors and fall back across Flash-Lite/Flash models."""
    fallback_chain = [primary_model]
    for m in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash"):
        if m not in fallback_chain:
            fallback_chain.append(m)

    last_err = None
    for model_name in fallback_chain:
        for attempt in range(2):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as err:
                last_err = err
                msg = str(err)
                if "503" in msg or "429" in msg or "UNAVAILABLE" in msg:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise
    raise last_err


def _format_rel_ts(rel_sec: float) -> str:
    rel = max(0.0, rel_sec)
    tenths = round(rel * 10)
    mins, rem_tenths = divmod(tenths, 600)
    secs = rem_tenths / 10.0
    return f"[{mins:02d}:{secs:04.1f}]"


def snap_trim_to_words(
    words: List[TranscriptWord],
    abs_start: float,
    abs_end: float,
    min_dur: float = 14.0,
    max_dur: float = 45.0,
) -> Tuple[float, float]:
    """Snap trim boundaries to nearby Whisper word edges to prevent mid-word cuts."""
    new_start = abs_start
    new_end = abs_end

    if words:
        # Snap start: first check if abs_start falls mid-word, else nearest word start within 1.5s
        containing_start = [w for w in words if w.start <= abs_start <= w.end]
        if containing_start:
            new_start = max(0.0, containing_start[0].start - 0.25)
        else:
            nearby_start = [w for w in words if abs(w.start - abs_start) <= 1.5]
            if nearby_start:
                closest = min(nearby_start, key=lambda w: abs(w.start - abs_start))
                new_start = max(0.0, closest.start - 0.25)

        # Snap end: first check if abs_end falls mid-word, else nearest word end within 1.5s
        containing_end = [w for w in words if w.start <= abs_end <= w.end]
        if containing_end:
            new_end = containing_end[-1].end + 0.45
        else:
            nearby_end = [w for w in words if abs(w.end - abs_end) <= 1.5]
            if nearby_end:
                closest = min(nearby_end, key=lambda w: abs(w.end - abs_end))
                new_end = closest.end + 0.45

    if new_end - new_start < min_dur:
        new_end = new_start + min_dur
    elif new_end - new_start > max_dur:
        new_end = new_start + max_dur

    return new_start, new_end


def _verify_single_candidate(
    cand: CandidateWindow,
    intent: str,
    model_name: str,
    api_key: str,
    target_duration_range: str = "30-60",
) -> Optional[RankedClip]:
    """
    Evaluate a single candidate clip in isolation so Gemini can never mix up
    which video corresponds to which candidate_id or transcript.
    """
    if not cand.proxy_clip_path or not Path(cand.proxy_clip_path).exists():
        return None

    client = genai.Client(api_key=api_key)
    uploaded = None
    try:
        uploaded = client.files.upload(file=cand.proxy_clip_path)
        while getattr(uploaded.state, "name", "") == "PROCESSING":
            time.sleep(1.0)
            uploaded = client.files.get(name=uploaded.name)
        if getattr(uploaded.state, "name", "") == "FAILED":
            raise RuntimeError(f"Gemini File API failed processing {uploaded.name}")

        cand_dur = cand.end_time - cand.start_time
        speech_ctx = (cand.transcript_text or "").strip()[:500] or "(no speech detected)"
        if cand.words:
            word_lines = "\n".join(
                f"{_format_rel_ts(w.start - cand.start_time)} {w.word}" for w in cand.words
            )
            word_ctx = f"\n- Word timestamps (relative):\n{word_lines}"
        else:
            word_ctx = ""

        prompt = f"""You are a ruthless TikTok/Shorts clip judge evaluating THIS SINGLE video clip.

USER INTENT:
{intent}

CLIP CONTEXT:
- Duration: {cand_dur:.1f}s
- Detection signal: {cand.reason or 'hype spike'}
- Speech transcript: "{speech_ctx}"{word_ctx}

TASK:
Watch and listen to this clip carefully.
1. Reject if the excitement is off-screen, context-dependent, boring, or misses the user's intent (`standalone_approved=false`).
2. Provide `trim_start_offset_sec` and `trim_end_offset_sec` (0 to {cand_dur:.1f}s) for a tight {target_duration_range}s vertical clip starting right on the hook, aligned to the word timestamps above so no words are cut mid-syllable.
3. Set `is_passive_react=true` if the clip is mostly unedited third-party video/TV without active streamer commentary or laughter (unless the user prompt asks for reacts/videos), and estimate `streamer_active_ratio` (0.0 to 1.0).
4. Set `wide_action=true` if full-room physical action needs the whole 16:9 width preserved.
5. Identify where the streamer's webcam is located (`webcam_quadrant` + normalized 0..1 `webcam_x`, `webcam_y`, `webcam_w`, `webcam_h` if visible, else `none`).
6. Provide a punchy 3-6 word `hook_caption` and concrete `proof_of_humor` / `hook_strength` that strictly describe ONLY what happens in this video.
"""

        config_kwargs = {
            "response_mime_type": "application/json",
            "response_schema": _SingleClipEvalSchema,
            "temperature": 0.2,
        }
        if hasattr(types, "MediaResolution"):
            config_kwargs["media_resolution"] = types.MediaResolution.MEDIA_RESOLUTION_LOW

        response = _generate_with_fallback(
            client=client,
            primary_model=model_name,
            contents=[uploaded, prompt],
            config=types.GenerateContentConfig(**config_kwargs),
        )
        item = _SingleClipEvalSchema.model_validate_json(response.text)

        if item.trim_end_offset_sec <= item.trim_start_offset_sec + 8.0:
            t_start = 0.0
            t_end = min(cand_dur, 28.0)
        else:
            t_start = max(0.0, min(item.trim_start_offset_sec, max(0.0, cand_dur - 12.0)))
            t_end = min(cand_dur, max(t_start + 14.0, item.trim_end_offset_sec))

        abs_start = cand.start_time + t_start
        abs_end = cand.start_time + t_end
        min_d, max_d = _parse_duration_bounds(target_duration_range)
        abs_start, abs_end = snap_trim_to_words(
            cand.words, abs_start, abs_end, min_dur=min_d, max_dur=max_d
        )
        abs_start = max(cand.start_time, abs_start)
        abs_end = min(cand.end_time, max(abs_start + 1.0, abs_end))
        clip_words = [
            w for w in cand.words if abs_start - 0.1 <= w.start <= abs_end + 0.1
        ]

        return RankedClip(
            candidate_id=cand.candidate_id,
            start_time=abs_start,
            end_time=abs_end,
            overall_score=item.overall_score,
            confidence=item.confidence,
            intent_match_score=item.intent_match_score,
            visual_score=item.visual_score,
            audio_score=item.audio_score,
            virality_score=item.virality_score,
            standalone_approved=item.standalone_approved,
            is_passive_react=item.is_passive_react,
            streamer_active_ratio=item.streamer_active_ratio,
            wide_action=item.wide_action,
            hook_caption=item.hook_caption,
            funny_moment_timestamp=item.funny_moment_timestamp,
            visual_description=item.visual_description,
            transcription=item.transcription,
            proof_of_humor=item.proof_of_humor,
            hook_strength=item.hook_strength,
            shareability_reason=item.shareability_reason,
            webcam=WebcamRegion(
                quadrant=item.webcam_quadrant,
                x=item.webcam_x,
                y=item.webcam_y,
                w=item.webcam_w,
                h=item.webcam_h,
            ),
            words=clip_words,
        )
    finally:
        if uploaded is not None:
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass


def verify_and_rank_clips(
    candidates: List[CandidateWindow],
    preset: PromptPreset,
    custom_prompt: str = "",
    ai_mode: AIMode = AIMode.STANDARD,
    target_duration_range: str = "30-60",
) -> List[RankedClip]:
    """
    Stage 3: Evaluate each 360p proxy clip in isolated parallel calls so
    candidate_id, transcript, and visual/audio evaluation stay 100% synced.
    """
    if not candidates:
        return []

    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured")

    from concurrent.futures import ThreadPoolExecutor

    intent = build_intent_prompt(preset, custom_prompt)
    model_name = (
        settings.GEMINI_PRO_MODEL if ai_mode == AIMode.PRO else settings.GEMINI_STANDARD_MODEL
    )

    ranked: List[RankedClip] = []
    with ThreadPoolExecutor(max_workers=min(4, len(candidates))) as pool:
        results = list(
            pool.map(
                lambda c: _verify_single_candidate(
                    c,
                    intent=intent,
                    model_name=model_name,
                    api_key=settings.GEMINI_API_KEY,
                    target_duration_range=target_duration_range,
                ),
                candidates,
            )
        )
    for res in results:
        if res is not None:
            ranked.append(res)

    pro_model = getattr(settings, "GEMINI_PRO_MODEL", None)
    if ai_mode == AIMode.STANDARD and pro_model and pro_model != model_name:
        borderline = sorted(
            [r for r in ranked if 5.5 <= r.overall_score < 7.5 and not r.is_passive_react],
            key=lambda r: r.overall_score,
            reverse=True,
        )[:2]
        if borderline:
            cand_by_id = {c.candidate_id: c for c in candidates}
            esc_cands = [
                cand_by_id[r.candidate_id] for r in borderline if r.candidate_id in cand_by_id
            ]
            if esc_cands:
                with ThreadPoolExecutor(max_workers=len(esc_cands)) as pool:
                    esc_results = list(
                        pool.map(
                            lambda c: _verify_single_candidate(
                                c,
                                intent=intent,
                                model_name=pro_model,
                                api_key=settings.GEMINI_API_KEY,
                            ),
                            esc_cands,
                        )
                    )
                replaced = {r.candidate_id: r for r in esc_results if r is not None}
                ranked = [replaced.get(r.candidate_id, r) for r in ranked]

    ranked.sort(
        key=lambda c: (
            1 if c.standalone_approved else 0,
            c.overall_score * 0.6 + c.intent_match_score * 0.4,
        ),
        reverse=True,
    )
    for idx, clip in enumerate(ranked, 1):
        clip.rank = idx
    return ranked
