"""Integration tests for FFmpeg vertical rendering & .ass subtitle generation."""
import json
import subprocess
from pathlib import Path

from core.models import RankedClip, TranscriptWord, WebcamQuadrant, WebcamRegion
from core.render import (
    generate_ass_subtitles,
    get_video_dimensions,
    render_vertical_clip,
    verify_rendered_clip,
)


def _make_synthetic_source(path: Path, duration: int = 6) -> Path:
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=1280x720:rate=30",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-c:a", "aac",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return path


def test_generate_ass_subtitles(tmp_path: Path):
    words = [
        TranscriptWord(word="bro", start=10.1, end=10.4),
        TranscriptWord(word="no", start=10.5, end=10.8),
        TranscriptWord(word="way", start=10.9, end=11.3),
        TranscriptWord(word="chat", start=11.4, end=11.8),
    ]
    ass_path = tmp_path / "subs.ass"
    res = generate_ass_subtitles(words, clip_start=10.0, clip_end=25.0, output_path=ass_path)
    assert res is not None and res.exists()
    content = res.read_text(encoding="utf-8")
    assert "Dialogue:" in content
    assert "BRO" in content


def test_render_vertical_splitscreen_clip(tmp_path: Path):
    src = _make_synthetic_source(tmp_path / "synthetic_1080p.mp4", duration=6)

    clip = RankedClip(
        candidate_id=0,
        rank=1,
        start_time=0.0,
        end_time=5.5,
        overall_score=9.1,
        confidence=92.0,
        hook_caption="Test clip",
        webcam=WebcamRegion(quadrant=WebcamQuadrant.TOP_LEFT),
        words=[
            TranscriptWord(word="what", start=0.2, end=0.6),
            TranscriptWord(word="a", start=0.7, end=0.9),
            TranscriptWord(word="play", start=1.0, end=1.4),
        ],
    )
    out = tmp_path / "out_vertical.mp4"
    mp4_path, thumb_path = render_vertical_clip(
        source_video_path=src,
        output_path=out,
        clip=clip,
        watermark_text="TwitchVision.ai",
        enable_captions=True,
    )
    assert mp4_path.exists()
    assert mp4_path.stat().st_size > 10_000
    assert thumb_path is not None and thumb_path.exists()
    w, h = get_video_dimensions(mp4_path)
    assert (w, h) == (1080, 1920)

    # Verify both video and audio streams exist via ffprobe
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(mp4_path)],
        capture_output=True, text=True, timeout=15,
    )
    streams = json.loads(probe.stdout)["streams"]
    codec_types = {s["codec_type"] for s in streams}
    assert codec_types == {"video", "audio"}


def test_render_vertical_wide_action_blurred_pillarbox(tmp_path: Path):
    src = _make_synthetic_source(tmp_path / "synthetic_wide.mp4", duration=6)

    clip = RankedClip(
        candidate_id=1,
        rank=1,
        start_time=0.0,
        end_time=5.5,
        overall_score=8.8,
        confidence=90.0,
        hook_caption="Wide action test",
        webcam=WebcamRegion(quadrant=WebcamQuadrant.NONE),
    )
    out = tmp_path / "out_wide_action.mp4"
    mp4_path, thumb_path = render_vertical_clip(
        source_video_path=src,
        output_path=out,
        clip=clip,
        watermark_text="TwitchVision.ai",
        enable_captions=False,
        wide_action=True,
    )
    assert mp4_path.exists()
    assert thumb_path is not None and thumb_path.exists()
    assert get_video_dimensions(mp4_path) == (1080, 1920)

    info = verify_rendered_clip(mp4_path)
    assert info["width"] == 1080
    assert info["height"] == 1920
    assert info["has_audio"] is True
    assert info["duration"] >= 5.0
    assert info["file_size_bytes"] > 10_240
