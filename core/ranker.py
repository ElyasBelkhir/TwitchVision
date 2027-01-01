"""
Stage 2B & Stage 3: Intent-Driven Candidate Discovery + Low-Res Multimodal Verification
Uses the official `google-genai` SDK with:
- Structured Pydantic response_schema outputs
- media_resolution="low" (~100 tokens/sec) on 360p proxy clips
- Two-tiered model routing (Flash-Lite standard vs Flash Pro judge)
- Guaranteed Gemini File API cleanup in `finally`
"""
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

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

logger = logging.getLogger(__name__)

# Long videos are read in slices: one pass over hours of talk skips most of it.
DISCOVERY_SLICE_SEC = 2700.0
DISCOVERY_SLICE_OVERLAP_SEC = 90.0

# (seconds before a chat peak, seconds after). Chat reacts late, so most of the window is setup.
PEAK_WINDOWS: Dict[str, Tuple[float, float]] = {
    "15-30": (28.0, 12.0),
    "30-60": (45.0, 18.0),
    "60-90": (75.0, 20.0),
}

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
    payoff_time: float = 0.0
    match_score: float = 5.0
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
    payoff_offset_sec: float = 0.0
    hook_caption: str = ""
    funny_moment_timestamp: str = ""
    visual_description: str = ""
    transcription: str = ""
    proof_of_humor: str = ""
    hook_strength: str = ""
    shareability_reason: str = ""
    webcam_quadrant: WebcamQuadrant = WebcamQuadrant.NONE
    webcam_box_2d: List[int] = Field(default_factory=list)


def is_custom_search(custom_prompt: str) -> bool:
    return bool(custom_prompt.strip())


def build_intent_prompt(preset: PromptPreset, custom_prompt: str = "") -> str:
    if is_custom_search(custom_prompt):
        return (
            f'Find moments that match this request: "{custom_prompt.strip()}"\n'
            "Read it the way a person would: cover synonyms, slang, nicknames and the obvious "
            "intent, not just the exact words. If it lists several things, a moment only needs one "
            "of them. A moment that is entertaining but does not match is a wrong answer."
        )
    return PRESET_INSTRUCTIONS.get(preset, PRESET_INSTRUCTIONS[PromptPreset.FUNNIEST])


def rank_score(clip: RankedClip, custom_prompt: str = "") -> float:
    """How good a pick this is. For a custom search, matching the request counts most."""
    if is_custom_search(custom_prompt):
        return clip.intent_match_score * 0.65 + clip.overall_score * 0.35
    return clip.overall_score * 0.6 + clip.intent_match_score * 0.4


def overlap_ratio(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Shared time as a fraction of the shorter interval."""
    shared = min(a_end, b_end) - max(a_start, b_start)
    return max(0.0, shared) / max(0.1, min(a_end - a_start, b_end - b_start))


def _parse_duration_bounds(target_duration_range: str) -> Tuple[float, float]:
    if target_duration_range == "15-30":
        return 14.0, 32.0
    if target_duration_range == "60-90":
        return 50.0, 92.0
    return 24.0, 62.0


def max_window_sec(target_duration_range: str) -> float:
    """Longest stretch of video to show the judge for one candidate."""
    return sum(PEAK_WINDOWS.get(target_duration_range, PEAK_WINDOWS["30-60"]))


def peak_window(
    peak_time: float, vod_duration: float, target_duration_range: str, is_replay_peak: bool = False
) -> Tuple[float, float]:
    """Window around a chat spike, or around a YouTube "most replayed" peak (which has no lag)."""
    before, after = PEAK_WINDOWS.get(target_duration_range, PEAK_WINDOWS["30-60"])
    if is_replay_peak:
        before = after = (before + after) / 2.0
    start = max(0.0, peak_time - before)
    end = peak_time + after
    return start, (min(vod_duration, end) if vod_duration > 0 else end)


def _discover_in_slice(
    client: genai.Client,
    annotated: str,
    slice_start: float,
    slice_end: float,
    intent: str,
    limit: int,
    target_duration_range: str,
    video_context: str,
) -> List[_ProposedInterval]:
    prompt = f"""You are an expert short-form video editor finding moments to clip for TikTok, Reels and Shorts.
{video_context}
This is the part of the video from {slice_start:.0f}s to {slice_end:.0f}s.

WHAT TO FIND:
{intent}

HOW TO READ THE TIMELINE:
- Every line starts with its time in seconds from the start of the video, like [1234s].
- The transcript is automatic: names, games and slang are often misspelled. Judge by meaning and sound.
- [CHAT SPIKE] lines show viewers reacting, usually 5 to 15 seconds after the thing that caused it. What viewers type can reveal something you can't hear, such as a death, a jumpscare or someone walking in.
- [MOST REPLAYED] lines mark parts that viewers rewatch.

INSTRUCTIONS:
1. Propose up to {limit} separate moments. Fewer, or none, is right when little here fits.
2. Each one must make sense to someone who has seen nothing else: start where the setup begins and end just after the payoff and the reaction to it. Aim for {target_duration_range} seconds.
3. start_time, end_time and payoff_time (the punchline, play or key line) are seconds from the start of the video, taken from the [..s] markers.
4. match_score is 0 to 10 for how well it fits WHAT TO FIND. Use the whole range.
5. reason: one sentence on what happens.

TIMELINE:
{annotated}
"""
    response = _generate_with_fallback(
        client=client,
        primary_model=get_settings().GEMINI_STANDARD_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_ProposalResponse,
            temperature=0.2,
        ),
    )
    return _ProposalResponse.model_validate_json(response.text).candidates


def discover_candidates_from_map(
    segments: List[TranscriptSegment],
    hype_moments: List[HypeMoment],
    vod_duration: float,
    preset: PromptPreset,
    custom_prompt: str = "",
    max_candidates: int = 10,
    target_duration_range: str = "30-60",
    video_context: str = "",
) -> List[CandidateWindow]:
    """
    Stage 2B: Read the whole transcript + chat spikes, slice by slice, and propose clip windows.
    """
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured")

    times = [s.start for s in segments] + [m.peak_time for m in hype_moments]
    if not times:
        return []
    first, last = min(times), max([s.end for s in segments] + [m.peak_time for m in hype_moments])
    n_slices = max(1, math.ceil((last - first) / DISCOVERY_SLICE_SEC))
    slice_len = (last - first) / n_slices
    slices = []
    for i in range(n_slices):
        lo = first + i * slice_len
        hi = last if i == n_slices - 1 else lo + slice_len + DISCOVERY_SLICE_OVERLAP_SEC
        annotated = format_annotated_transcript(segments, hype_moments, start=lo, end=hi)
        if annotated:
            slices.append((lo, hi, annotated))

    intent = build_intent_prompt(preset, custom_prompt)
    per_slice = max(5, math.ceil(max_candidates * 1.5 / max(1, len(slices))))
    client = genai.Client(api_key=settings.GEMINI_API_KEY)

    def _run(item):
        lo, hi, annotated = item
        try:
            return _discover_in_slice(
                client, annotated, lo, hi, intent, per_slice, target_duration_range, video_context
            )
        except Exception as exc:
            logger.warning("Discovery failed for %.0fs-%.0fs: %s", lo, hi, exc)
            return exc

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_run, slices))
    errors = [r for r in results if isinstance(r, Exception)]
    if errors and len(errors) == len(results):
        raise errors[0]
    proposals = [p for r in results if not isinstance(r, Exception) for p in r]
    return _windows_from_proposals(
        proposals, vod_duration if vod_duration > 0 else last, max_candidates, target_duration_range
    )


def _windows_from_proposals(
    proposals: List[_ProposedInterval],
    limit: float,
    max_candidates: int,
    target_duration_range: str,
) -> List[CandidateWindow]:
    """Best proposals first, padded, capped in length and without repeats."""
    proposals.sort(key=lambda p: p.match_score, reverse=True)

    cap = max_window_sec(target_duration_range)
    windows: List[CandidateWindow] = []
    for item in proposals:
        # Leave room either side so the judge, who sees the video, can pick the exact cut
        start = max(0.0, item.start_time - 6.0)
        end = min(limit, max(item.end_time, item.start_time + 12.0) + 6.0)
        payoff = item.payoff_time if item.start_time <= item.payoff_time <= item.end_time else None
        if end - start > cap:
            if payoff is not None:
                end = min(end, max(payoff + 12.0, start + cap))
            start = max(start, end - cap)
        if end - start < 10.0:
            continue
        if any(overlap_ratio(start, end, w.start_time, w.end_time) > 0.5 for w in windows):
            continue
        windows.append(
            CandidateWindow(
                candidate_id=len(windows), start_time=start, end_time=end, reason=item.reason
            )
        )
        if len(windows) >= max_candidates:
            break
    return windows


class _HeardMoment(BaseModel):
    start: str
    end: str
    payoff: str = ""
    match_score: float = 5.0
    reason: str


class _HeardResponse(BaseModel):
    moments: List[_HeardMoment]


def _parse_clock(value: str) -> Optional[float]:
    """"MM:SS", "H:MM:SS" or plain seconds."""
    total = 0.0
    try:
        for part in value.strip().strip("[]").split(":"):
            total = total * 60.0 + float(part)
    except ValueError:
        return None
    return total


def _clock(seconds: float) -> str:
    mins, secs = divmod(int(max(0.0, seconds)), 60)
    return f"{mins:02d}:{secs:02d}"


def _listen_to_slice(
    client: genai.Client,
    path: Path,
    offset: float,
    hype_moments: List[HypeMoment],
    length: float,
    intent: str,
    limit: int,
    target_duration_range: str,
    video_context: str,
) -> List[_ProposedInterval]:
    spikes = [m for m in hype_moments if offset <= m.peak_time < offset + length]
    spikes = sorted(spikes, key=lambda m: m.composite_score, reverse=True)[:30]
    chat = "\n".join(
        f"{_clock(m.peak_time - offset)} viewers reacted"
        + (f": {' | '.join(m.sample_messages)}" if m.sample_messages else "")
        for m in sorted(spikes, key=lambda m: m.peak_time)
    )
    prompt = f"""You are an expert short-form video editor finding moments to clip for TikTok, Reels and Shorts.
{video_context}
The audio attached is one part of the video.

WHAT TO FIND:
{intent}

CHAT REACTIONS (they come 5 to 15 seconds after whatever caused them):
{chat or 'none'}

INSTRUCTIONS:
1. Listen to all of it. Propose up to {limit} separate moments. Fewer, or none, is right when little fits.
2. Each one must make sense on its own: start where the setup begins and end after the payoff and \
reaction. Aim for {target_duration_range} seconds.
3. start, end and payoff are times within this audio, written MM:SS.
4. match_score is 0 to 10 for how well it fits WHAT TO FIND. reason: one sentence on what happens.
"""
    uploaded = client.files.upload(file=str(path))
    try:
        while getattr(uploaded.state, "name", "") == "PROCESSING":
            time.sleep(1.0)
            uploaded = client.files.get(name=uploaded.name)
        for attempt in range(3):
            try:
                response = _generate_with_fallback(
                    client=client,
                    primary_model=get_settings().GEMINI_STANDARD_MODEL,
                    contents=[uploaded, prompt],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_HeardResponse,
                        temperature=0.2,
                    ),
                )
                break
            except Exception as exc:
                # Free allowances refill every minute
                if attempt == 2 or "429" not in str(exc):
                    raise
                time.sleep(45.0)
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass

    out: List[_ProposedInterval] = []
    for m in _HeardResponse.model_validate_json(response.text).moments:
        start, end = _parse_clock(m.start), _parse_clock(m.end)
        if start is None or end is None or end <= start or start >= length:
            continue
        payoff = _parse_clock(m.payoff) if m.payoff else None
        out.append(
            _ProposedInterval(
                start_time=offset + start,
                end_time=offset + min(end, length),
                payoff_time=offset + payoff if payoff is not None else 0.0,
                match_score=m.match_score,
                reason=m.reason,
            )
        )
    return out


def discover_candidates_from_audio(
    slices: List[Tuple[Path, float]],
    slice_seconds: float,
    hype_moments: List[HypeMoment],
    vod_duration: float,
    preset: PromptPreset,
    custom_prompt: str = "",
    max_candidates: int = 10,
    target_duration_range: str = "30-60",
    video_context: str = "",
) -> List[CandidateWindow]:
    """
    Find moments by having Gemini listen to the whole video, slice by slice. Used when a long
    video can't be transcribed within the transcription allowance.
    """
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured")
    intent = build_intent_prompt(preset, custom_prompt)
    per_slice = max(5, math.ceil(max_candidates * 1.5 / max(1, len(slices))))
    client = genai.Client(api_key=settings.GEMINI_API_KEY)

    def _run(item):
        path, offset = item
        try:
            return _listen_to_slice(
                client, path, offset, hype_moments, slice_seconds, intent, per_slice,
                target_duration_range, video_context,
            )
        except Exception as exc:
            logger.warning("Listening failed for the slice at %.0fs: %s", offset, exc)
            return exc

    # Two at a time: a slice is about 58k tokens, and free allowances are counted per minute
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_run, slices))
    errors = [r for r in results if isinstance(r, Exception)]
    if errors and len(errors) == len(results):
        raise errors[0]
    proposals = [p for r in results if not isinstance(r, Exception) for p in r]
    return _windows_from_proposals(proposals, vod_duration, max_candidates, target_duration_range)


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
    # Nothing transcribed yet: keep the order they were found in (strongest first)
    if not any((c.transcript_text or "").strip() for c in candidates):
        return candidates[:top_k]

    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        return candidates[:top_k]

    intent = build_intent_prompt(preset, custom_prompt)
    preference = (
        "Judge only by how likely each one is to match; a quiet moment that matches beats a loud one that doesn't."
        if is_custom_search(custom_prompt)
        else "Prefer clear spoken reactions, comedy or storytelling over silence, generic chatter, "
        "sponsor reads, and thanking people for subs and donations."
    )
    lines = []
    for c in candidates:
        txt = (c.transcript_text or "").strip()[:700] or "(no speech detected)"
        lines.append(f"ID {c.candidate_id} | {c.reason} | Speech: \"{txt}\"")

    prompt = (
        f"Select the top {top_k} candidate IDs most likely to satisfy this goal:\n"
        f"{intent}\n\n"
        f"Put the best first. {preference}\n\n"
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


def _format_word_lines(words: List[TranscriptWord], origin: float, per_line: int = 6) -> str:
    """Transcript as short timed lines, broken at pauses."""
    lines: List[str] = []
    group: List[TranscriptWord] = []
    for w in words:
        if group and (len(group) >= per_line or w.start - group[-1].end > 0.6):
            lines.append(f"{_format_rel_ts(group[0].start - origin)} {' '.join(x.word for x in group)}")
            group = []
        group.append(w)
    if group:
        lines.append(f"{_format_rel_ts(group[0].start - origin)} {' '.join(x.word for x in group)}")
    return "\n".join(lines)


PHRASE_GAP_SEC = 0.35


def _is_phrase_break(prev: TranscriptWord, nxt: TranscriptWord) -> bool:
    return nxt.start - prev.end >= PHRASE_GAP_SEC or prev.word.rstrip("\"')").endswith((".", "?", "!"))


def snap_trim_to_words(
    words: List[TranscriptWord],
    abs_start: float,
    abs_end: float,
    min_dur: float = 14.0,
    max_dur: float = 45.0,
) -> Tuple[float, float]:
    """Move the cut points to the nearest sentence or pause, so clips don't start or stop mid-phrase."""
    new_start = abs_start
    new_end = abs_end

    if words:
        last = len(words) - 1
        starts = [i for i in range(len(words)) if i == 0 or _is_phrase_break(words[i - 1], words[i])]
        ends = [i for i in range(len(words)) if i == last or _is_phrase_break(words[i], words[i + 1])]

        # Reach further back for a start and further on for an end: a little extra beats a cut-off line
        near = [i for i in starts if abs_start - 2.5 <= words[i].start <= abs_start + 0.6]
        if not near:
            near = [
                i for i, w in enumerate(words)
                if w.start <= abs_start <= w.end or abs(w.start - abs_start) <= 1.5
            ]
        if near:
            i = min(near, key=lambda i: abs(words[i].start - abs_start))
            new_start = max(0.0, words[i].start - 0.25)
            if i > 0:
                new_start = min(words[i].start, max(new_start, words[i - 1].end))

        near = [i for i in ends if abs_end - 0.6 <= words[i].end <= abs_end + 2.5]
        if not near:
            near = [
                i for i, w in enumerate(words)
                if w.start <= abs_end <= w.end or abs(w.end - abs_end) <= 1.5
            ]
        if near:
            i = min(near, key=lambda i: abs(words[i].end - abs_end))
            new_end = words[i].end + 0.45
            if i < last:
                new_end = max(words[i].end, min(new_end, words[i + 1].start))

    if new_end - new_start < min_dur:
        new_end = new_start + min_dur
    elif new_end - new_start > max_dur:
        new_end = new_start + max_dur

    return new_start, new_end


def _resolve_trim(
    cand: CandidateWindow, item: _SingleClipEvalSchema, target_duration_range: str
) -> Tuple[float, float]:
    """Turn the judge's suggested cut into final times that keep the payoff and the asked-for length."""
    window = cand.end_time - cand.start_time
    min_d, max_d = _parse_duration_bounds(target_duration_range)
    min_d = min(min_d, window)
    start, end = item.trim_start_offset_sec, min(item.trim_end_offset_sec, window)
    payoff = item.payoff_offset_sec if 0.0 < item.payoff_offset_sec <= window else None

    if start >= window or end <= start + 5.0:
        # Unusable cut: build one around the payoff, else around what flagged this moment
        anchor = payoff
        if anchor is None and cand.hype_moment:
            anchor = cand.hype_moment.peak_time - cand.start_time
        if anchor is None:
            anchor = window * 0.7
        start = max(0.0, anchor - min_d * 0.75)
        end = min(window, anchor + max(4.0, min_d * 0.25))
    if payoff is not None:
        start = min(start, max(0.0, payoff - 2.0))
        end = max(end, min(window, payoff + 1.5))

    if end - start < min_d:
        start = max(0.0, end - min_d)
        end = min(window, start + min_d)
    if end - start > max_d:
        if payoff is not None:
            end = max(start + max_d, min(end, payoff + 3.0))
        start = max(start, end - max_d)

    abs_start, abs_end = snap_trim_to_words(
        cand.words,
        cand.start_time + start,
        cand.start_time + end,
        min_dur=min_d,
        max_dur=max_d + 4.0,
    )
    abs_start = max(cand.start_time, abs_start)
    return abs_start, min(cand.end_time, max(abs_start + 1.0, abs_end))


def attach_words(clip: RankedClip, cand: CandidateWindow, target_duration_range: str) -> None:
    """Give a chosen clip its caption words, and move its cuts onto sentence edges."""
    if clip.words or not cand.words:
        return
    min_d, max_d = _parse_duration_bounds(target_duration_range)
    start, end = snap_trim_to_words(
        cand.words, clip.start_time, clip.end_time,
        min_dur=min(min_d, cand.end_time - cand.start_time), max_dur=max_d + 4.0,
    )
    clip.start_time = max(cand.start_time, start)
    clip.end_time = min(cand.end_time, max(clip.start_time + 1.0, end))
    clip.words = [w for w in cand.words if clip.start_time - 0.1 <= w.start <= clip.end_time + 0.1]


def _webcam_from_eval(item: _SingleClipEvalSchema) -> WebcamRegion:
    """Gemini boxes are [ymin, xmin, ymax, xmax] on a 0-1000 grid."""
    box = item.webcam_box_2d
    if item.webcam_quadrant == WebcamQuadrant.NONE:
        return WebcamRegion()
    if len(box) == 4:
        y1, x1, y2, x2 = (min(1000, max(0, v)) / 1000.0 for v in box)
        w, h = x2 - x1, y2 - y1
        if w * h > 0.4:
            return WebcamRegion()  # the camera is the whole picture, so there is nothing to split
        if w >= 0.05 and h >= 0.05:
            return WebcamRegion(quadrant=item.webcam_quadrant, x=x1, y=y1, w=w, h=h)
    return WebcamRegion(quadrant=item.webcam_quadrant)


def _verify_single_candidate(
    cand: CandidateWindow,
    intent: str,
    model_name: str,
    api_key: str,
    target_duration_range: str = "30-60",
    video_context: str = "",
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
        if cand.words:
            speech_ctx = (
                "Speech, with times relative to the start of this clip (automatic, names may be misspelled):\n"
                + _format_word_lines(cand.words, cand.start_time)
            )
        else:
            text = (cand.transcript_text or "").strip()[:1500]
            speech_ctx = (
                f'Speech transcript: "{text}"' if text else "Speech: not transcribed, so rely on what you hear."
            )

        prompt = f"""You are a ruthless TikTok/Shorts editor judging THIS SINGLE stretch of video.
{video_context}
WHAT WE WANT:
{intent}

CONTEXT:
- Duration: {cand_dur:.1f}s
- Why it was flagged: {cand.reason or 'viewers reacted here'}
- {speech_ctx}

Watch and listen to all of it, then:
1. SCORE against every clip on the internet, not just this stream. 9-10: people would send it to a friend. 7-8: clearly worth posting. 5-6: watchable but forgettable. 0-4: filler. Most stretches are below 7.
   7 or higher needs something a stranger can follow that HAPPENS: a mistake, a fail, a shock, a scare, an \
accident, or a line that lands as a joke on its own. Score what happens, not how loud the streamer gets. \
At most 5 for: answering or complaining about chat, reading a donation or alert with an ordinary reply, opinions \
or speculation with no punchline, and laughing or shouting over something the viewer cannot see or follow.
   intent_match_score is only about how well it fits WHAT WE WANT.
2. standalone_approved=false if a stranger would be lost, the exciting part is off screen or never arrives, or it is filler: thanking subs or donations, sponsor reads, menus, waiting, or small talk.
3. CUT it to {target_duration_range}s. payoff_offset_sec is when the punchline, play or key line lands. trim_start_offset_sec is the latest point where the setup still makes sense: the first second must already be interesting, so skip dead air and never start mid-sentence. trim_end_offset_sec is right after the reaction to the payoff, on a finished sentence. All are 0 to {cand_dur:.1f}, in seconds.
4. is_passive_react=true if it is mostly someone else's video or TV with little from the streamer. Estimate streamer_active_ratio (0.0 to 1.0).
5. wide_action=true only for real-life footage where people move across the whole frame. \
It is false for gameplay, websites and anything with a webcam inset.
6. WEBCAM: only when a small camera inset sits on top of a game or screen, give its webcam_quadrant and webcam_box_2d as [ymin, xmin, ymax, xmax] on a 0-1000 grid, tight to the inset. If the camera fills the picture or there is none, use none.
7. hook_caption: 3 to 6 punchy words that make someone stop scrolling, without giving away the payoff. proof_of_humor: one plain sentence on what happens and why it works. Describe only what is in this video.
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

        abs_start, abs_end = _resolve_trim(cand, item, target_duration_range)
        clip_words = [
            w for w in cand.words if abs_start - 0.1 <= w.start <= abs_end + 0.1
        ]

        def _inside(t: Optional[float]) -> Optional[float]:
            return t if t is not None and abs_start <= t <= abs_end else None

        payoff = item.payoff_offset_sec
        spike = cand.hype_moment
        # A moment with no messages is a YouTube "most replayed" peak, not a chat spike
        from_chat = bool(spike and spike.message_count)
        chat_peak = _inside(spike.peak_time) if from_chat else None

        return RankedClip(
            payoff_time=_inside(cand.start_time + payoff) if 0.0 < payoff <= cand_dur else None,
            chat_peak_time=chat_peak,
            replay_peak_time=_inside(spike.peak_time) if spike and not from_chat else None,
            chat_emotes=spike.top_emotes[:3] if chat_peak is not None else [],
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
            webcam=_webcam_from_eval(item),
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
    max_clips: int = 3,
    video_context: str = "",
    add_words: Optional[Callable[[List[CandidateWindow]], List[CandidateWindow]]] = None,
) -> List[RankedClip]:
    """
    Stage 3: Evaluate each 360p proxy clip in isolated parallel calls so
    candidate_id, transcript, and visual/audio evaluation stay 100% synced.
    The finalists then get a second look, and their final cut, from the stronger model.
    """
    if not candidates:
        return []

    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY is not configured")

    intent = build_intent_prompt(preset, custom_prompt)
    model_name = (
        settings.GEMINI_PRO_MODEL if ai_mode == AIMode.PRO else settings.GEMINI_STANDARD_MODEL
    )

    def _judge(cands: List[CandidateWindow], model: str) -> Tuple[List[RankedClip], List[Exception]]:
        def _one(c: CandidateWindow):
            try:
                return _verify_single_candidate(
                    c,
                    intent=intent,
                    model_name=model,
                    api_key=settings.GEMINI_API_KEY,
                    target_duration_range=target_duration_range,
                    video_context=video_context,
                )
            except Exception as exc:
                logger.warning("Judging candidate %d with %s failed: %s", c.candidate_id, model, exc)
                return exc

        with ThreadPoolExecutor(max_workers=min(5, len(cands))) as pool:
            out = list(pool.map(_one, cands))
        return (
            [r for r in out if isinstance(r, RankedClip)],
            [r for r in out if isinstance(r, Exception)],
        )

    ranked, errors = _judge(candidates, model_name)
    if errors and not ranked:
        raise errors[0]

    pro_model = getattr(settings, "GEMINI_PRO_MODEL", None)
    if ai_mode == AIMode.STANDARD and pro_model and pro_model != model_name:
        custom = is_custom_search(custom_prompt)
        contenders = [
            r for r in ranked
            if (r.intent_match_score >= 5.0 if custom else r.overall_score >= 5.5 and not r.is_passive_react)
        ]
        contenders.sort(key=lambda r: rank_score(r, custom_prompt), reverse=True)
        cand_by_id = {c.candidate_id: c for c in candidates}
        finalists = [cand_by_id[r.candidate_id] for r in contenders[: min(4, max_clips + 1)]]
        if finalists and add_words:
            # Only the finalists are transcribed, to spare the transcription allowance
            usable = add_words(finalists)
            unusable = {c.candidate_id for c in finalists} - {c.candidate_id for c in usable}
            ranked = [r for r in ranked if r.candidate_id not in unusable]
            finalists = usable
        if finalists:
            second_look, _ = _judge(finalists, pro_model)
            replaced = {r.candidate_id: r for r in second_look}
            ranked = [replaced.get(r.candidate_id, r) for r in ranked]

    ranked.sort(
        key=lambda c: (1 if c.standalone_approved else 0, rank_score(c, custom_prompt)),
        reverse=True,
    )
    for idx, clip in enumerate(ranked, 1):
        clip.rank = idx
    return ranked
