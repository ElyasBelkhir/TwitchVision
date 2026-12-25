"""Integration tests for FFmpeg vertical rendering & .ass subtitle generation."""
import json
import subprocess
from pathlib import Path

from core.ingest import extract_hls_segment
from core.models import CaptionStyle, RankedClip, TranscriptWord, WebcamQuadrant, WebcamRegion
from core.render import (
    build_video_filter,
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


def test_generate_ass_subtitles_clean_white_and_none(tmp_path: Path):
    words = [
        TranscriptWord(word="clean", start=1.0, end=1.4),
        TranscriptWord(word="white", start=1.5, end=1.9),
        TranscriptWord(word="subs", start=2.0, end=2.4),
    ]
    clean_path = generate_ass_subtitles(
        words,
        clip_start=0.0,
        clip_end=5.0,
        output_path=tmp_path / "clean.ass",
        caption_style=CaptionStyle.CLEAN_WHITE,
    )
    assert clean_path is not None and clean_path.exists()
    content = clean_path.read_text(encoding="utf-8")
    assert "&H00FFFFFF,&H00FFFFFF" in content
    assert "&H0000FFFF" not in content
    assert "CLEAN" in content

    none_path = generate_ass_subtitles(
        words,
        clip_start=0.0,
        clip_end=5.0,
        output_path=tmp_path / "none.ass",
        caption_style=CaptionStyle.NONE,
    )
    assert none_path is None
    assert not (tmp_path / "none.ass").exists()


def test_render_vertical_clean_white_and_hook_banner(tmp_path: Path):
    src = _make_synthetic_source(tmp_path / "synthetic_hook.mp4", duration=6)

    clip = RankedClip(
        candidate_id=2,
        rank=1,
        start_time=0.0,
        end_time=5.5,
        overall_score=9.3,
        confidence=94.0,
        hook_caption="NO WAY HE HIT THAT",
        webcam=WebcamRegion(quadrant=WebcamQuadrant.NONE),
        words=[
            TranscriptWord(word="no", start=0.3, end=0.6),
            TranscriptWord(word="way", start=0.7, end=1.1),
            TranscriptWord(word="bro", start=1.2, end=1.6),
        ],
    )
    filter_str = build_video_filter(
        width=1280,
        height=720,
        webcam=clip.webcam,
        hook_banner_text=clip.hook_caption,
    )
    assert "y=110" in filter_str
    assert "box=1:boxcolor=black@0.65:boxborderw=16" in filter_str
    assert "enable='between(t,0,3)'" in filter_str

    out = tmp_path / "out_clean_hook.mp4"
    mp4_path, thumb_path = render_vertical_clip(
        source_video_path=src,
        output_path=out,
        clip=clip,
        caption_style=CaptionStyle.CLEAN_WHITE,
        show_hook_banner=True,
    )
    assert mp4_path.exists()
    assert thumb_path is not None and thumb_path.exists()
    info = verify_rendered_clip(mp4_path)
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["has_audio"] is True
    assert info["duration"] >= 5.0


def test_render_vertical_caption_style_none(tmp_path: Path):
    src = _make_synthetic_source(tmp_path / "synthetic_nocap.mp4", duration=6)

    clip = RankedClip(
        candidate_id=3,
        rank=1,
        start_time=0.0,
        end_time=5.5,
        overall_score=8.5,
        confidence=88.0,
        hook_caption="",
        webcam=WebcamRegion(quadrant=WebcamQuadrant.NONE),
        words=[
            TranscriptWord(word="hidden", start=0.4, end=0.9),
            TranscriptWord(word="captions", start=1.0, end=1.5),
        ],
    )
    out = tmp_path / "out_none.mp4"
    mp4_path, thumb_path = render_vertical_clip(
        source_video_path=src,
        output_path=out,
        clip=clip,
        caption_style=CaptionStyle.NONE,
        show_hook_banner=True,
    )
    assert mp4_path.exists()
    assert thumb_path is not None and thumb_path.exists()
    assert not out.with_suffix(".ass").exists()
    info = verify_rendered_clip(mp4_path)
    assert (info["width"], info["height"]) == (1080, 1920)


def test_captions_break_at_pauses_without_overlapping(tmp_path: Path):
    words = [
        TranscriptWord(word="wait", start=1.0, end=1.3),
        TranscriptWord(word="what", start=4.0, end=4.3),
    ]
    out = generate_ass_subtitles(words, 0.0, 10.0, tmp_path / "s.ass")
    lines = [ln for ln in out.read_text().splitlines() if ln.startswith("Dialogue")]
    assert len(lines) == 2
    assert lines[0].endswith("WAIT") and lines[1].endswith("WHAT")


def test_hq_segment_is_cut_exactly(tmp_path: Path):
    src = _make_synthetic_source(tmp_path / "src.mp4", duration=20)
    out = extract_hls_segment(str(src), tmp_path / "seg.mp4", 9.5, 5.0)
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        capture_output=True, text=True,
    )
    # A stream copy would start at the keyframe before 9.5s and run long
    assert abs(float(probe.stdout) - 5.0) < 0.2


def test_facecam_split_wins_over_wide_action():
    cam = WebcamRegion(quadrant=WebcamQuadrant.BOTTOM_RIGHT, x=0.75, y=0.7, w=0.2, h=0.25)
    assert "vstack" in build_video_filter(1920, 1080, cam, wide_action=True)
    assert "boxblur" in build_video_filter(1920, 1080, WebcamRegion(), wide_action=True)
