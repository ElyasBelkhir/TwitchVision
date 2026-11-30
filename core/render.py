"""
Stage 4: High-Quality Vertical 9:16 FFmpeg Renderer
- Smart split-screen layout (Facecam top 35% + Gameplay bottom 65%) when webcam detected
- Center crop fallback when no webcam is present
- Word-level .ass burned-in TikTok captions from Groq Whisper timestamps
- Audio loudness normalization (loudnorm) + CRF 20 H.264 + JPEG thumbnail
"""
import json
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from core.config import get_settings
from core.models import RankedClip, TranscriptWord, WebcamQuadrant, WebcamRegion


def get_video_dimensions(video_path: Path) -> Tuple[int, int]:
    """Probe source video width and height via ffprobe."""
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {res.stderr.strip()}")
    stream = json.loads(res.stdout)["streams"][0]
    return int(stream["width"]), int(stream["height"])


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = seconds % 60.0
    return f"{hrs}:{mins:02d}:{secs:05.2f}"


def generate_ass_subtitles(
    words: List[TranscriptWord],
    clip_start: float,
    clip_end: float,
    output_path: Path,
) -> Optional[Path]:
    """
    Generate styled .ass subtitles with active-word highlighting grouped in 3-word phrases.
    """
    filtered = [w for w in words if clip_start - 0.05 <= w.start <= clip_end]
    if not filtered:
        return None

    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,68,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,60,60,360,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: List[str] = []
    chunk_size = 3
    for i in range(0, len(filtered), chunk_size):
        group = filtered[i : i + chunk_size]
        g_start = max(0.0, group[0].start - clip_start)
        g_end = max(g_start + 0.2, group[-1].end - clip_start)

        karaoke_parts = []
        for w in group:
            dur_cs = max(10, int(round((w.end - w.start) * 100)))
            safe_word = w.word.replace("{", "").replace("}", "").upper()
            karaoke_parts.append(f"{{\\k{dur_cs}}}{safe_word}")

        line_text = " ".join(karaoke_parts)
        events.append(
            f"Dialogue: 0,{_format_ass_time(g_start)},{_format_ass_time(g_end)},Default,,0,0,0,,{line_text}"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return output_path


def _resolve_webcam_crop(
    webcam: WebcamRegion,
    width: int,
    height: int,
) -> Optional[Tuple[int, int, int, int]]:
    """Return pixel (crop_w, crop_h, x, y) for the webcam region, or None."""
    if webcam.quadrant == WebcamQuadrant.NONE:
        return None

    if all(v is not None for v in (webcam.x, webcam.y, webcam.w, webcam.h)):
        # Expand detected bounding box by +12% safety padding (6% on each side)
        pad_x = webcam.w * 0.06
        pad_y = webcam.h * 0.06
        nx1 = max(0.0, webcam.x - pad_x)
        ny1 = max(0.0, webcam.y - pad_y)
        nx2 = min(1.0, webcam.x + webcam.w + pad_x)
        ny2 = min(1.0, webcam.y + webcam.h + pad_y)

        cx = max(0, int(nx1 * width))
        cy = max(0, int(ny1 * height))
        cw = min(width, max(160, int((nx2 - nx1) * width)))
        ch = min(height, max(120, int((ny2 - ny1) * height)))
        cx = max(0, min(width - cw, cx))
        cy = max(0, min(height - ch, cy))
        return cw, ch, cx, cy

    # Standard corner webcam heuristic (~22% width, ~28% height of 16:9 canvas)
    cw = int(width * 0.24)
    ch = int(height * 0.28)
    quadrant_offsets = {
        WebcamQuadrant.TOP_LEFT: (0, 0),
        WebcamQuadrant.TOP_RIGHT: (width - cw, 0),
        WebcamQuadrant.BOTTOM_LEFT: (0, height - ch),
        WebcamQuadrant.BOTTOM_RIGHT: (width - cw, height - ch),
        WebcamQuadrant.CENTER_CAM: ((width - cw) // 2, (height - ch) // 2),
    }
    cx, cy = quadrant_offsets.get(webcam.quadrant, (0, 0))
    return cw, ch, cx, cy


def build_video_filter(
    width: int,
    height: int,
    webcam: WebcamRegion,
    ass_path: Optional[Path] = None,
    watermark_text: Optional[str] = None,
    wide_action: bool = False,
) -> str:
    """
    Build FFmpeg filter_complex string producing 1080x1920 vertical video.
    """
    settings = get_settings()
    out_w = settings.OUTPUT_WIDTH
    out_h = settings.OUTPUT_HEIGHT
    cam_box = _resolve_webcam_crop(webcam, width, height)

    if wide_action:
        chain = (
            f"[0:v]split=2[vbg][vfg];"
            f"[vbg]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h},boxblur=20:5[bg];"
            f"[vfg]scale={out_w}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[vbase]"
        )
    elif cam_box and webcam.quadrant != WebcamQuadrant.CENTER_CAM:
        cw, ch, cx, cy = cam_box
        cam_h = 672  # 35% of 1920
        game_h = out_h - cam_h  # 1248 (65%)

        # Gameplay crop matching 1080:1248 aspect ratio
        game_aspect = out_w / float(game_h)
        g_crop_h = height
        g_crop_w = min(width, int(g_crop_h * game_aspect))
        g_x = (width - g_crop_w) // 2

        chain = (
            f"[0:v]split=2[vcam][vgame];"
            f"[vcam]crop={cw}:{ch}:{cx}:{cy},scale={out_w}:{cam_h}:force_original_aspect_ratio=increase,crop={out_w}:{cam_h}[top];"
            f"[vgame]crop={g_crop_w}:{g_crop_h}:{g_x}:0,scale={out_w}:{game_h}[bot];"
            f"[top][bot]vstack=inputs=2[vbase]"
        )
    else:
        target_aspect = out_w / float(out_h)
        if (width / float(height)) > target_aspect:
            cw = int(height * target_aspect)
            ch = height
            cx = (width - cw) // 2
            cy = 0
        else:
            cw = width
            ch = int(width / target_aspect)
            cx = 0
            cy = (height - ch) // 2
        chain = f"[0:v]crop={cw}:{ch}:{cx}:{cy},scale={out_w}:{out_h}[vbase]"

    cur = "vbase"
    if ass_path and ass_path.exists():
        escaped = str(ass_path).replace("\\", "/").replace(":", "\\:")
        chain += f";[{cur}]ass='{escaped}'[vsub]"
        cur = "vsub"

    if watermark_text:
        safe_wm = watermark_text.replace(":", "\\:").replace("'", "")
        chain += (
            f";[{cur}]drawtext=text='{safe_wm}':fontsize=28:fontcolor=white@0.55:"
            f"x=w-tw-30:y=40[vwm]"
        )
        cur = "vwm"

    chain += f";[{cur}]null[vout]"
    return chain


def verify_rendered_clip(mp4_path: Path) -> dict:
    """Verify rendered clip via ffprobe (1080x1920 video, audio stream, >=5s, >10KB)."""
    if not mp4_path.exists():
        raise RuntimeError(f"Rendered clip not found: {mp4_path}")

    file_size_bytes = mp4_path.stat().st_size
    if file_size_bytes <= 10_240:
        raise RuntimeError(f"Rendered clip too small ({file_size_bytes} bytes): {mp4_path}")

    cmd = [
        "ffprobe", "-v", "error",
        "-show_streams", "-show_format",
        "-of", "json",
        str(mp4_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {mp4_path}: {res.stderr.strip()}")

    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

    if not video_streams:
        raise RuntimeError(f"No video stream found in {mp4_path}")
    if not audio_streams:
        raise RuntimeError(f"No audio stream found in {mp4_path}")

    v_stream = video_streams[0]
    width = int(v_stream.get("width", 0))
    height = int(v_stream.get("height", 0))
    if (width, height) != (1080, 1920):
        raise RuntimeError(f"Expected 1080x1920 video stream, got {width}x{height} in {mp4_path}")

    duration = float(data.get("format", {}).get("duration") or v_stream.get("duration") or 0.0)
    if duration < 5.0:
        raise RuntimeError(f"Rendered clip duration {duration:.2f}s < 5.0s in {mp4_path}")

    return {
        "width": width,
        "height": height,
        "has_audio": True,
        "duration": duration,
        "file_size_bytes": file_size_bytes,
    }


def render_vertical_clip(
    source_video_path: Path,
    output_path: Path,
    clip: RankedClip,
    start_offset_in_source: float = 0.0,
    watermark_text: Optional[str] = None,
    enable_captions: bool = True,
    wide_action: Optional[bool] = None,
) -> Tuple[Path, Optional[Path]]:
    """
    Render vertical 1080x1920 clip + JPEG thumbnail from a source segment.
    """
    settings = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    duration = max(5.0, clip.end_time - clip.start_time)

    width, height = get_video_dimensions(source_video_path)

    ass_path: Optional[Path] = None
    if enable_captions and clip.words:
        ass_candidate = output_path.with_suffix(".ass")
        ass_path = generate_ass_subtitles(
            words=clip.words,
            clip_start=clip.start_time,
            clip_end=clip.end_time,
            output_path=ass_candidate,
        )

    use_wide_action = (
        wide_action if wide_action is not None else bool(getattr(clip, "wide_action", False))
    )
    filter_complex = build_video_filter(
        width=width,
        height=height,
        webcam=clip.webcam,
        ass_path=ass_path,
        watermark_text=watermark_text,
        wide_action=use_wide_action,
    )

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{max(0.0, start_offset_in_source):.3f}",
        "-i", str(source_video_path),
        "-t", f"{duration:.3f}",
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        "-map", "0:a?",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v", "libx264",
        "-preset", settings.FFMPEG_PRESET,
        "-crf", str(settings.FFMPEG_CRF),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", settings.AUDIO_BITRATE,
        "-movflags", "+faststart",
        str(output_path),
    ]

    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if ass_path and ass_path.exists():
        ass_path.unlink(missing_ok=True)

    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg render failed: {res.stderr[-600:]}")

    thumb_path = output_path.with_suffix(".jpg")
    thumb_cmd = [
        "ffmpeg", "-y",
        "-ss", f"{min(1.5, duration / 2):.2f}",
        "-i", str(output_path),
        "-vframes", "1",
        "-q:v", "3",
        str(thumb_path),
    ]
    thumb_res = subprocess.run(thumb_cmd, capture_output=True, text=True, timeout=30)
    verify_rendered_clip(output_path)
    return output_path, (thumb_path if thumb_res.returncode == 0 and thumb_path.exists() else None)
