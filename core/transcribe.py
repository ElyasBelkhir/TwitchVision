"""
Stage 2A: Groq Whisper Large v3 Turbo Transcription + Word-Level Timestamps
Includes automatic chunking under 24 MB and annotated transcript formatting for Stage 2 LLM discovery.
"""
import logging
import random
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List

from groq import (
    APIConnectionError,
    APIStatusError,
    BadRequestError,
    Groq,
    InternalServerError,
    RateLimitError,
)

from core.config import get_settings
from core.models import HypeMoment, TranscriptSegment, TranscriptWord

logger = logging.getLogger(__name__)

MAX_GROQ_BYTES = 24 * 1024 * 1024  # Safe margin below 25 MB free-tier cap
MAX_RETRY_WAIT_SEC = 90.0  # a longer wait means the hourly allowance is gone
QUOTA_MESSAGE = (
    "The transcription service's hourly limit is used up. Try again later, or try a shorter video."
)
MIN_AUDIO_BYTES = 1024  # Guard against empty/header-only MP3s from muted segments


class TranscriptionQuotaError(RuntimeError):
    """The account's audio allowance can't cover this request right now."""


class InvalidMediaError(ValueError):
    """Raised when an extracted audio file is empty, corrupt, or rejected by Whisper."""


def split_audio(audio_path: Path, chunk_seconds: int) -> List[Path]:
    """Cut an audio file into consecutive pieces of chunk_seconds."""
    chunk_dir = audio_path.parent / f"{audio_path.stem}_chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-i", str(audio_path),
        "-f", "segment",
        "-segment_time", str(chunk_seconds),
        "-c", "copy",
        str(chunk_dir / "chunk_%03d.mp3"),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg audio chunking failed: {res.stderr[-400:]}")
    return sorted(chunk_dir.glob("chunk_*.mp3"))


def transcribe_audio_file(
    audio_path: Path,
    offset_seconds: float = 0.0,
    language: str = "en",
) -> List[TranscriptSegment]:
    """
    Transcribe an audio file via Groq Whisper Large v3 Turbo with word timestamps.
    Automatically splits files > 24 MB into 40-minute MP3 chunks.
    """
    file_size = audio_path.stat().st_size if audio_path.exists() else 0
    if file_size < MIN_AUDIO_BYTES:
        raise InvalidMediaError(
            f"Audio file is empty or too small ({file_size} bytes): {audio_path.name}"
        )

    settings = get_settings()
    if not settings.GROQ_API_KEY:
        raise ValueError("GROQ_API_KEY is not configured")

    client = Groq(api_key=settings.GROQ_API_KEY)

    if file_size <= MAX_GROQ_BYTES:
        return _transcribe_single_chunk(
            client=client,
            chunk_path=audio_path,
            model=settings.GROQ_WHISPER_MODEL,
            offset_seconds=offset_seconds,
            language=language,
        )

    chunk_duration_sec = 2400  # 40 minutes (~9.6 MB at 32kbps mono)
    chunks = split_audio(audio_path, chunk_duration_sec)

    def _run(item: tuple[int, Path]) -> List[TranscriptSegment]:
        idx, chunk = item
        try:
            return _transcribe_single_chunk(
                client=client,
                chunk_path=chunk,
                model=settings.GROQ_WHISPER_MODEL,
                offset_seconds=offset_seconds + (idx * chunk_duration_sec),
                language=language,
            )
        finally:
            chunk.unlink(missing_ok=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(_run, enumerate(chunks)))
    return [seg for segs in results for seg in segs]


def _transcribe_single_chunk(
    client: Groq,
    chunk_path: Path,
    model: str,
    offset_seconds: float,
    language: str,
) -> List[TranscriptSegment]:
    audio_bytes = chunk_path.read_bytes()
    if len(audio_bytes) < MIN_AUDIO_BYTES:
        raise InvalidMediaError(
            f"Audio chunk is empty or too small ({len(audio_bytes)} bytes): {chunk_path.name}"
        )

    max_attempts = 4
    resp = None
    for attempt in range(max_attempts):
        try:
            resp = client.audio.transcriptions.create(
                file=(chunk_path.name, audio_bytes),
                model=model,
                response_format="verbose_json",
                timestamp_granularities=["word", "segment"],
                language=language,
            )
            break
        except BadRequestError as e:
            msg = str(e).lower()
            if "invalid_media_file" in msg or "could not process file" in msg:
                raise InvalidMediaError(f"Groq rejected media file {chunk_path.name}: {e}") from e
            raise
        except (APIStatusError, APIConnectionError) as e:
            status = getattr(e, "status_code", None)
            # 413: this one request is bigger than the whole hourly allowance
            if status == 413:
                raise TranscriptionQuotaError(QUOTA_MESSAGE) from e
            if not isinstance(e, (RateLimitError, InternalServerError, APIConnectionError)):
                raise
            retry_after = None
            response = getattr(e, "response", None)
            if response is not None:
                raw_ra = response.headers.get("retry-after")
                if raw_ra:
                    try:
                        retry_after = float(raw_ra)
                    except ValueError:
                        retry_after = None
            if isinstance(e, RateLimitError) and (
                attempt >= max_attempts - 1 or (retry_after or 0.0) > MAX_RETRY_WAIT_SEC
            ):
                raise TranscriptionQuotaError(QUOTA_MESSAGE) from e
            if attempt >= max_attempts - 1:
                raise
            delay = max(retry_after or 0.0, 2.0 * (2 ** attempt)) + random.uniform(0.2, 1.0)
            logger.warning(
                "Groq Whisper transient error (%s) on %s; retrying in %.1fs (attempt %d/%d)",
                type(e).__name__,
                chunk_path.name,
                delay,
                attempt + 1,
                max_attempts,
            )
            time.sleep(delay)

    raw_words = getattr(resp, "words", None) or []
    words = [
        TranscriptWord(
            word=str(w["word"] if isinstance(w, dict) else w.word).strip(),
            start=float(w["start"] if isinstance(w, dict) else w.start) + offset_seconds,
            end=float(w["end"] if isinstance(w, dict) else w.end) + offset_seconds,
        )
        for w in raw_words
    ]

    raw_segs = getattr(resp, "segments", None) or []
    segments: List[TranscriptSegment] = []
    for s in raw_segs:
        s_start = float(s["start"] if isinstance(s, dict) else s.start) + offset_seconds
        s_end = float(s["end"] if isinstance(s, dict) else s.end) + offset_seconds
        s_text = str(s["text"] if isinstance(s, dict) else s.text).strip()
        seg_words = [w for w in words if s_start - 0.1 <= w.start <= s_end + 0.1]
        segments.append(
            TranscriptSegment(
                start=s_start,
                end=s_end,
                text=s_text,
                words=seg_words,
            )
        )

    return segments


def format_annotated_transcript(
    segments: List[TranscriptSegment],
    hype_moments: List[HypeMoment],
    start: float = 0.0,
    end: float = float("inf"),
) -> str:
    """
    Merge transcript segments with inline [CHAT SPIKE] / [MOST REPLAYED] markers for Stage 2 LLM
    discovery. Times are plain seconds, so the model can copy them instead of converting.
    """
    events: List[tuple[float, str]] = [
        (seg.start, f"[{seg.start:.0f}s] {seg.text}") for seg in segments if start <= seg.start <= end
    ]

    in_range = [m for m in hype_moments if start <= m.peak_time <= end]
    in_range.sort(key=lambda m: m.composite_score, reverse=True)
    for m in in_range[:40]:
        if m.message_count == 0:
            marker = "[MOST REPLAYED]"
        else:
            marker = f"[CHAT SPIKE strength={m.velocity_zscore:.0f}"
            if m.top_emotes:
                marker += f" emotes={','.join(m.top_emotes[:3])}"
            marker += "]"
            if m.sample_messages:
                marker += " viewers: " + " | ".join(m.sample_messages)
        events.append((m.peak_time, f"[{m.peak_time:.0f}s] {marker}"))

    events.sort(key=lambda x: x[0])
    return "\n".join(line for _, line in events)
