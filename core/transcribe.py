"""
Stage 2A: Groq Whisper Large v3 Turbo Transcription + Word-Level Timestamps
Includes automatic chunking under 24 MB and annotated transcript formatting for Stage 2 LLM discovery.
"""
import logging
import random
import subprocess
import time
from pathlib import Path
from typing import List

from groq import APIConnectionError, BadRequestError, Groq, InternalServerError, RateLimitError

from core.config import get_settings
from core.models import HypeMoment, TranscriptSegment, TranscriptWord

logger = logging.getLogger(__name__)

MAX_GROQ_BYTES = 24 * 1024 * 1024  # Safe margin below 25 MB free-tier cap
MIN_AUDIO_BYTES = 1024  # Guard against empty/header-only MP3s from muted segments


class InvalidMediaError(ValueError):
    """Raised when an extracted audio file is empty, corrupt, or rejected by Whisper."""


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

    chunk_dir = audio_path.parent / f"{audio_path.stem}_chunks"
    chunk_dir.mkdir(parents=True, exist_ok=True)
    chunk_pattern = chunk_dir / "chunk_%03d.mp3"
    chunk_duration_sec = 2400  # 40 minutes (~9.6 MB at 32kbps mono)

    cmd = [
        "ffmpeg", "-y",
        "-i", str(audio_path),
        "-f", "segment",
        "-segment_time", str(chunk_duration_sec),
        "-c", "copy",
        str(chunk_pattern),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg audio chunking failed: {res.stderr[-400:]}")

    all_segments: List[TranscriptSegment] = []
    chunks = sorted(chunk_dir.glob("chunk_*.mp3"))
    for idx, chunk in enumerate(chunks):
        chunk_offset = offset_seconds + (idx * chunk_duration_sec)
        segs = _transcribe_single_chunk(
            client=client,
            chunk_path=chunk,
            model=settings.GROQ_WHISPER_MODEL,
            offset_seconds=chunk_offset,
            language=language,
        )
        all_segments.extend(segs)
        chunk.unlink(missing_ok=True)

    return all_segments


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
        except (RateLimitError, InternalServerError, APIConnectionError) as e:
            if attempt >= max_attempts - 1:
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
    max_chars: int = 120_000,
) -> str:
    """
    Merge transcript segments with inline [CHAT SPIKE] markers for Stage 2 LLM discovery.
    """
    events: List[tuple[float, str]] = []

    for seg in segments:
        mm = int(seg.start // 60)
        ss = int(seg.start % 60)
        events.append((seg.start, f"[{mm:02d}:{ss:02d}] {seg.text}"))

    for m in hype_moments[:40]:
        mm = int(m.peak_time // 60)
        ss = int(m.peak_time % 60)
        emotes = ",".join(m.top_emotes[:3]) if m.top_emotes else "HYPE"
        events.append(
            (
                m.peak_time,
                f"[{mm:02d}:{ss:02d}] [CHAT SPIKE z={m.velocity_zscore:.1f} vel={m.chat_velocity:.1f}/s emotes={emotes}]",
            )
        )

    events.sort(key=lambda x: x[0])
    lines = [line for _, line in events]
    joined = "\n".join(lines)
    if len(joined) > max_chars:
        return joined[:max_chars] + "\n...[truncated]"
    return joined
