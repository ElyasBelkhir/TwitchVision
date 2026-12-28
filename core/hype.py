"""
Stage 1: Twitch-Native Hype & Audio Energy Detector
Replaces raw VADER thresholds with:
- Twitch emote & reaction lexicon (KEKW, OMEGALUL, LULW, ICANT, PogU, etc.)
- Rolling median/MAD velocity Z-score (adapts to any stream size)
- Unique chatter diversity weighting (filters single-bot spam)
- Reaction-lag lookback [-20s, +15s] around spike peak
"""
import json
import logging
import re
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

import nltk
import numpy as np
from nltk.sentiment.vader import SentimentIntensityAnalyzer

from core.config import get_settings
from core.models import ChatMessage, HypeMoment

logger = logging.getLogger(__name__)



def _ensure_vader_lexicon(attempts: int = 4) -> None:
    """Download the sentiment word list if it's missing. One failed download shouldn't fail a run."""
    try:
        nltk.data.find("sentiment/vader_lexicon.zip")
        return
    except LookupError:
        pass
    for attempt in range(attempts):
        if nltk.download("vader_lexicon", quiet=True):
            return
        time.sleep(2**attempt)
    logger.warning("Could not download the sentiment word list")


_ensure_vader_lexicon()

# Weighted Twitch reaction lexicon (case-insensitive token match)
TWITCH_EMOTE_WEIGHTS: Dict[str, float] = {
    "omegalul": 1.0,
    "kekw": 1.0,
    "lulw": 0.95,
    "lul": 0.85,
    "lol": 0.85,
    "lo": 0.85,
    "icant": 1.0,
    "lmao": 0.9,
    "lmfao": 0.95,
    "pepelaugh": 0.9,
    "pog": 0.8,
    "pogu": 0.85,
    "pogchamp": 0.8,
    "pagman": 0.8,
    "monkaw": 0.75,
    "monkas": 0.7,
    "pepega": 0.75,
    "clueless": 0.7,
    "aware": 0.75,
    "cooked": 0.75,
    "nah": 0.65,
    "catjam": 0.55,
    "ez": 0.45,
    "rip": 0.7,
    "nooo": 0.8,
    "what": 0.5,
    "bruh": 0.65,
    "w": 0.4,
    "l": 0.4,
}

COMEDY_EMOTES = {
    "omegalul", "kekw", "lulw", "lul", "lol", "lo",
    "icant", "lmao", "lmfao", "pepelaugh", "pepega", "clueless",
}
HYPE_EMOTES = {"pog", "pogu", "pogchamp", "pagman", "ez", "w", "what", "monkaw"}

_ELONGATED_RE = re.compile(r"(.)\1{3,}", re.IGNORECASE)
_QUESTION_SPAM_RE = re.compile(r"\?{2,}")
_LAUGH_EMOJI_RE = re.compile(r"[😭💀😂🤣]")
_LAUGH_RE = re.compile(
    r"\b(?:l+o+l+|lo+|lu+l|lulw|omegalul|kekw|icant|lmf?ao+|haha\w*|pepelaugh)\b|[😭💀😂🤣]", re.IGNORECASE
)

# A moment is judged over this stretch, from just before its first second to 30s after
_SCORE_BEFORE_SEC = 5.0
_SCORE_AFTER_SEC = 30.0
# "Normal" for a moment is the chat this far either side of it, so quiet and busy hours both count
_LOCAL_SEC = 300.0
_LAUGH_WEIGHT = 2.0
# Two moments closer than this are the same one
_SAME_MOMENT_SEC = 35.0

_LOL_VARIANT_RE = re.compile(r"\b(?:l+o+l+|l+o{2,})\b", re.IGNORECASE)


def score_twitch_message(
    text: str,
    sia: SentimentIntensityAnalyzer,
    extra_comedy_emotes: set[str] | None = None,
) -> Tuple[float, float, List[str]]:
    """
    Return (vader_compound, twitch_emote_score [0..1], matched_emotes).
    """
    vader = float(sia.polarity_scores(text)["compound"])
    tokens = re.findall(r"[A-Za-z0-9_]+", text.lower())
    extra_lower = {e.lower() for e in extra_comedy_emotes} if extra_comedy_emotes else set()

    matched = []
    emote_total = 0.0
    for tok in tokens:
        if tok in TWITCH_EMOTE_WEIGHTS:
            matched.append(tok.upper())
            emote_total += TWITCH_EMOTE_WEIGHTS[tok]
        elif tok in extra_lower:
            matched.append(tok.upper())
            emote_total += 0.85

    if _LOL_VARIANT_RE.search(text):
        emote_total += 0.6
    if _LAUGH_EMOJI_RE.search(text):
        emote_total += 0.75

    # Bonus for ALL-CAPS shouting, elongated words ("NOOOOO"), or "???" bursts
    alpha_chars = [c for c in text if c.isalpha()]
    if len(alpha_chars) >= 4 and sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars) >= 0.8:
        emote_total += 0.35
    if _ELONGATED_RE.search(text):
        emote_total += 0.25
    if _QUESTION_SPAM_RE.search(text):
        emote_total += 0.25

    emote_score = min(emote_total, 1.0)
    return vader, emote_score, matched


def parse_chat_file(
    chat_path: Path,
    extra_comedy_emotes: set[str] | None = None,
) -> List[ChatMessage]:
    """Parse Twitch verbose_chat.json into sorted ChatMessage models."""
    with open(chat_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    comments = raw if isinstance(raw, list) else raw.get("comments", [])
    sia = SentimentIntensityAnalyzer()
    messages: List[ChatMessage] = []

    for msg in comments:
        try:
            ts = float(msg.get("contentOffsetSeconds", msg.get("content_offset_seconds", 0)))
            commenter = msg.get("commenter") or {}
            username = commenter.get("displayName") or commenter.get("display_name") or "unknown"
            msg_obj = msg.get("message") or {}
            fragments = msg_obj.get("fragments") or []
            if fragments:
                text = " ".join(frag.get("text", "") for frag in fragments).strip()
            else:
                text = (msg_obj.get("body") or "").strip()

            if not text:
                continue

            vader, emote_score, _ = score_twitch_message(text, sia, extra_comedy_emotes=extra_comedy_emotes)
            messages.append(
                ChatMessage(
                    timestamp=ts,
                    username=username,
                    text=text,
                    sentiment=vader,
                    emote_score=emote_score,
                )
            )
        except Exception:
            continue

    messages.sort(key=lambda m: m.timestamp)
    return messages


def detect_hype_moments(
    messages: List[ChatMessage],
    vod_duration: float,
    window_size: int | None = None,
    step_size: int | None = None,
    min_messages: int | None = None,
    preset: str = "funniest",
    extra_comedy_emotes: set[str] | None = None,
    min_spacing_sec: float = 90.0,
) -> List[HypeMoment]:
    """
    Rank moments by how far chat speeds up and laughs more than it did around them.
    Both weights were picked by checking which moments viewers clipped (evals/viewer_clips.py).
    """
    if not messages or vod_duration <= 0:
        return []

    settings = get_settings()
    step = step_size or settings.HYPE_STEP_SIZE_SEC
    min_msgs = min_messages or settings.MIN_MESSAGES_PER_WINDOW
    extra_lower = {e.lower() for e in extra_comedy_emotes} if extra_comedy_emotes else set()
    all_comedy = COMEDY_EMOTES | extra_lower

    messages = sorted(messages, key=lambda m: m.timestamp)
    times = np.array([m.timestamp for m in messages])
    tokens = [re.findall(r"[A-Za-z0-9_]+", m.text.lower()) for m in messages]
    laughs = np.array(
        [bool(_LAUGH_RE.search(m.text)) or any(t in extra_lower for t in toks) for m, toks in zip(messages, tokens, strict=True)]
    )
    laughs_before = np.concatenate(([0], np.cumsum(laughs)))

    # Stream-wide message rate per step, for the velocity z-score shown with each moment
    bucket_count = max(1, int(vod_duration // step) + 1)
    counts = np.bincount(
        np.clip((times // step).astype(int), 0, bucket_count - 1), minlength=bucket_count
    ).astype(float)
    median_rate = float(np.median(counts))
    mad = float(np.median(np.abs(counts - median_rate))) or 1.0

    scored: list[tuple[float, float, int, int]] = []
    for start in np.arange(0.0, vod_duration, step):
        first, last = np.searchsorted(times, [start - _SCORE_BEFORE_SEC, start + _SCORE_AFTER_SEC])
        if last - first < min_msgs:
            continue
        local_from, local_to = max(0.0, start - _LOCAL_SEC), min(vod_duration, start + _LOCAL_SEC)
        local_first, local_last = np.searchsorted(times, [local_from, local_to])
        rate = (last - first) / (_SCORE_BEFORE_SEC + _SCORE_AFTER_SEC)
        usual_rate = max((local_last - local_first) / max(local_to - local_from, 1.0), 0.1)
        laugh_share = (laughs_before[last] - laughs_before[first]) / (last - first)
        usual_share = (laughs_before[local_last] - laughs_before[local_first]) / max(local_last - local_first, 1)
        score = float(np.log(rate / usual_rate + 0.05) + _LAUGH_WEIGHT * (laugh_share - usual_share))
        if score > 0:
            # The busiest step inside the stretch is what the clip is timed around
            busiest = int(np.argmax(np.bincount(((times[first:last] - times[first]) // step).astype(int))))
            peak_time = float(times[first] + busiest * step + step / 2.0)
            scored.append((score, min(peak_time, vod_duration), int(first), int(last)))

    spacing = _SAME_MOMENT_SEC
    if vod_duration >= 600.0:
        spacing = max(spacing, min_spacing_sec)

    moments: List[HypeMoment] = []
    for score, peak_time, first, last in sorted(scored, key=lambda s: s[0], reverse=True):
        if any(abs(peak_time - m.peak_time) < spacing for m in moments):
            continue
        window = messages[first:last]
        emote_counter: Counter[str] = Counter()
        for toks in tokens[first:last]:
            emote_counter.update(t.upper() for t in toks if t in TWITCH_EMOTE_WEIGHTS or t in all_comedy)
        sample_texts = Counter(
            m.text.strip()[:40]
            for m in window
            if abs(m.timestamp - peak_time) <= step / 2.0 and not m.text.startswith("!")
        )
        peak_count = float(counts[min(int((peak_time - step / 2.0) // step), bucket_count - 1)])

        moments.append(
            HypeMoment(
                start_time=max(0.0, peak_time - settings.REACTION_LOOKBACK_SEC),
                end_time=min(vod_duration, peak_time + settings.REACTION_LOOKAHEAD_SEC),
                peak_time=peak_time,
                sentiment_score=float(np.mean([m.sentiment for m in window])),
                emote_score=float(np.mean([m.emote_score for m in window])),
                chat_velocity=len(window) / (_SCORE_BEFORE_SEC + _SCORE_AFTER_SEC),
                velocity_zscore=(peak_count - median_rate) / (1.4826 * mad),
                unique_chatter_ratio=len({m.username for m in window}) / len(window),
                peak_sentiment=float(max(max(m.sentiment, m.emote_score) for m in window)),
                message_count=len(window),
                top_emotes=[e for e, _ in emote_counter.most_common(4)],
                sample_messages=[t for t, _ in sample_texts.most_common(5)],
                composite_score=float(1.0 / (1.0 + np.exp(-2.0 * score))),
            )
        )

    return moments


def analyze_chat_hype(
    chat_path: Path,
    vod_duration: float,
    preset: str = "funniest",
    extra_comedy_emotes: set[str] | None = None,
    min_spacing_sec: float = 90.0,
) -> Tuple[List[ChatMessage], List[HypeMoment]]:
    """Parse chat JSON and return (messages, ranked_hype_moments)."""
    messages = parse_chat_file(chat_path, extra_comedy_emotes=extra_comedy_emotes)
    moments = detect_hype_moments(
        messages,
        vod_duration,
        preset=preset,
        extra_comedy_emotes=extra_comedy_emotes,
        min_spacing_sec=min_spacing_sec,
    )
    return messages, moments


_EBUR128_LINE_RE = re.compile(r"\bt:\s*([\d.]+).*?\bM:\s*(-?[\d.]+)")


def analyze_audio_energy(audio_path: Path, bucket_sec: float = 1.0) -> list[tuple[float, float]]:
    """
    Analyze audio loudness over time using ffmpeg ebur128 to detect loud laughter/reaction spikes.
    Returns a list of (bucket_start_sec, normalized_energy [0..1]) tuples, or [] if ffmpeg fails.
    """
    if bucket_sec <= 0 or not Path(audio_path).exists():
        return []

    cmd = [
        "ffmpeg",
        "-nostats",
        "-i",
        str(audio_path),
        "-af",
        "ebur128=peak=none",
        "-f",
        "null",
        "-",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception:
        return []

    if result.returncode != 0:
        return []

    buckets: Dict[int, float] = {}
    for line in result.stderr.splitlines():
        match = _EBUR128_LINE_RE.search(line)
        if not match:
            continue
        ts = float(match.group(1))
        momentary_lufs = float(match.group(2))
        energy = min(max((momentary_lufs + 60.0) / 60.0, 0.0), 1.0)
        idx = int(ts // bucket_sec)
        if idx not in buckets or energy > buckets[idx]:
            buckets[idx] = energy

    return [(idx * bucket_sec, buckets[idx]) for idx in sorted(buckets)]


def detect_youtube_heatmap_moments(
    heatmap: list[dict],
    vod_duration: float,
    min_spacing_sec: float = 180.0,
) -> list[HypeMoment]:
    """
    Convert YouTube 'Most Replayed' heatmap entries into HypeMoment objects
    anchored [-15s, +20s] around top peaks with NMS spacing.
    """
    if not heatmap or vod_duration <= 0:
        return []

    parsed_entries: list[tuple[float, float, float]] = []
    for entry in heatmap:
        if not isinstance(entry, dict):
            continue
        try:
            start = float(entry["start_time"])
            end = float(entry["end_time"])
            val = float(entry["value"])
        except (KeyError, TypeError, ValueError):
            continue
        if val <= 0:
            continue
        parsed_entries.append((start, end, val))

    if not parsed_entries:
        return []

    max_val = max(val for _, _, val in parsed_entries)
    scale = max_val if max_val > 1.0 else 1.0

    candidates: list[HypeMoment] = []
    for start, end, val in parsed_entries:
        score = min(max(val / scale, 0.0), 1.0)
        peak_time = (start + end) / 2.0
        # The opening seconds are always "most replayed" because people restart videos
        if vod_duration > 600.0 and peak_time < 30.0:
            continue
        clip_start = max(0.0, peak_time - 15.0)
        clip_end = min(vod_duration, peak_time + 20.0)
        candidates.append(
            HypeMoment(
                start_time=clip_start,
                end_time=clip_end,
                peak_time=peak_time,
                sentiment_score=0.0,
                emote_score=score,
                chat_velocity=0.0,
                composite_score=score,
            )
        )

    candidates.sort(key=lambda m: m.composite_score, reverse=True)

    if min_spacing_sec > 0:
        kept: list[HypeMoment] = []
        for moment in candidates:
            if all(abs(moment.peak_time - k.peak_time) >= min_spacing_sec for k in kept):
                kept.append(moment)
        return kept

    return candidates
