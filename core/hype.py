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
    min_spacing_sec: float = 180.0,
) -> List[HypeMoment]:
    """
    Detect hype spikes using adaptive velocity Z-score + Twitch emote density + unique chatters.
    Aligns clip windows around [-lookback, +lookahead] from the spike peak.
    """
    if not messages or vod_duration <= 0:
        return []

    settings = get_settings()
    win = window_size or settings.HYPE_WINDOW_SIZE_SEC
    step = step_size or settings.HYPE_STEP_SIZE_SEC
    min_msgs = min_messages or settings.MIN_MESSAGES_PER_WINDOW

    # Build 5s bucket counts to compute stream-wide baseline median & MAD
    bucket_count = max(1, int(vod_duration // step) + 1)
    bucket_msgs: List[List[ChatMessage]] = [[] for _ in range(bucket_count)]
    for m in messages:
        idx = min(max(0, int(m.timestamp // step)), bucket_count - 1)
        bucket_msgs[idx].append(m)

    counts = np.array([len(b) for b in bucket_msgs], dtype=float)
    median_rate = float(np.median(counts))
    mad = float(np.median(np.abs(counts - median_rate))) or 1.0

    raw_moments: List[HypeMoment] = []
    buckets_per_win = max(1, win // step)

    for start_idx in range(0, max(1, bucket_count - buckets_per_win + 1)):
        win_slice = bucket_msgs[start_idx : start_idx + buckets_per_win]
        win_messages = [m for b in win_slice for m in b]
        if len(win_messages) < min_msgs:
            continue

        win_counts = counts[start_idx : start_idx + buckets_per_win]
        peak_offset = int(np.argmax(win_counts))
        peak_time = (start_idx + peak_offset) * step + (step / 2.0)

        velocity = len(win_messages) / float(win)
        peak_bucket_count = float(win_counts[peak_offset])
        zscore = (peak_bucket_count - median_rate) / (1.4826 * mad)

        # Require an actual spike over stream baseline
        if zscore < 1.5:
            continue

        avg_sentiment = float(np.mean([m.sentiment for m in win_messages]))
        avg_emote = float(np.mean([m.emote_score for m in win_messages]))
        peak_sentiment = float(np.max([max(m.sentiment, m.emote_score) for m in win_messages]))
        unique_ratio = len({m.username for m in win_messages}) / len(win_messages)

        # Extract top emotes in this window
        extra_lower = {e.lower() for e in extra_comedy_emotes} if extra_comedy_emotes else set()
        all_comedy = COMEDY_EMOTES | extra_lower
        emote_counter: Counter[str] = Counter()
        comedy_hits = 0
        for m in win_messages:
            for tok in re.findall(r"[A-Za-z0-9_]+", m.text.lower()):
                if tok in TWITCH_EMOTE_WEIGHTS or tok in extra_lower:
                    emote_counter[tok.upper()] += 1
                    if tok in all_comedy:
                        comedy_hits += 1
        top_emotes = [e for e, _ in emote_counter.most_common(4)]
        comedy_boost = min(comedy_hits / max(1, len(win_messages)), 1.0) if preset == "funniest" else 0.0

        peak_texts = Counter(
            m.text.strip()[:40] for m in win_slice[peak_offset] if not m.text.startswith("!")
        )
        sample_messages = [t for t, _ in peak_texts.most_common(5)]

        z_norm = min(max(zscore / 8.0, 0.0), 1.0)
        vader_norm = min(max((avg_sentiment + 1.0) / 2.0, 0.0), 1.0)
        composite = (
            z_norm * 0.40
            + avg_emote * 0.25
            + comedy_boost * 0.20
            + vader_norm * 0.05
            + unique_ratio * 0.10
        )

        clip_start = max(0.0, peak_time - settings.REACTION_LOOKBACK_SEC)
        clip_end = min(vod_duration, peak_time + settings.REACTION_LOOKAHEAD_SEC)

        raw_moments.append(
            HypeMoment(
                start_time=clip_start,
                end_time=clip_end,
                peak_time=peak_time,
                sentiment_score=avg_sentiment,
                emote_score=avg_emote,
                chat_velocity=velocity,
                velocity_zscore=zscore,
                unique_chatter_ratio=unique_ratio,
                peak_sentiment=peak_sentiment,
                message_count=len(win_messages),
                top_emotes=top_emotes,
                sample_messages=sample_messages,
                composite_score=composite,
            )
        )

    merged = _merge_overlapping(raw_moments, vod_duration=vod_duration)
    merged.sort(key=lambda m: m.composite_score, reverse=True)

    if min_spacing_sec > 0 and vod_duration >= 600.0:
        kept: List[HypeMoment] = []
        for moment in merged:
            if all(abs(moment.peak_time - k.peak_time) >= min_spacing_sec for k in kept):
                kept.append(moment)
        return kept

    return merged


def _merge_overlapping(
    moments: List[HypeMoment],
    gap_sec: float = 8.0,
    vod_duration: float = float("inf"),
) -> List[HypeMoment]:
    if not moments:
        return []
    settings = get_settings()
    ordered = sorted(moments, key=lambda m: m.start_time)
    merged: List[HypeMoment] = [ordered[0]]

    for cur in ordered[1:]:
        prev = merged[-1]
        if cur.start_time <= prev.end_time + gap_sec:
            # Keep the strongest peak_time and anchor a tight window around it
            stronger = cur if cur.composite_score > prev.composite_score else prev
            anchor_start = max(0.0, stronger.peak_time - settings.REACTION_LOOKBACK_SEC)
            anchor_end = min(vod_duration, stronger.peak_time + settings.REACTION_LOOKAHEAD_SEC)
            merged[-1] = HypeMoment(
                start_time=anchor_start,
                end_time=anchor_end,
                peak_time=stronger.peak_time,
                sentiment_score=(prev.sentiment_score + cur.sentiment_score) / 2.0,
                emote_score=max(prev.emote_score, cur.emote_score),
                chat_velocity=max(prev.chat_velocity, cur.chat_velocity),
                velocity_zscore=max(prev.velocity_zscore, cur.velocity_zscore),
                unique_chatter_ratio=max(prev.unique_chatter_ratio, cur.unique_chatter_ratio),
                peak_sentiment=max(prev.peak_sentiment, cur.peak_sentiment),
                message_count=max(prev.message_count, cur.message_count),
                top_emotes=stronger.top_emotes,
                sample_messages=stronger.sample_messages,
                composite_score=max(prev.composite_score, cur.composite_score),
            )
        else:
            merged.append(cur)

    return merged


def analyze_chat_hype(
    chat_path: Path,
    vod_duration: float,
    preset: str = "funniest",
    extra_comedy_emotes: set[str] | None = None,
    min_spacing_sec: float = 180.0,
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
