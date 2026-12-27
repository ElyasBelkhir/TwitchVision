"""
Stage 4: High-Quality Vertical 9:16 FFmpeg Renderer
- Smart split-screen layout (Facecam top 35% + Gameplay bottom 65%) when webcam detected
- Center crop fallback when no webcam is present
- Word-level .ass burned-in TikTok captions from Groq Whisper timestamps
- Audio loudness normalization (loudnorm) + CRF 20 H.264 + JPEG thumbnail
"""
import json
import re
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from core.config import get_settings
from core.ingest import ffmpeg_input_timeout_args
from core.models import CaptionStyle, RankedClip, TranscriptWord, WebcamQuadrant, WebcamRegion

_ASS_STYLE_LINES = {
    CaptionStyle.BOLD_YELLOW: (
        "Style: Default,DejaVu Sans,68,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,"
        "-1,0,0,0,100,100,0,0,1,5,2,2,60,60,360,1"
    ),
    CaptionStyle.CLEAN_WHITE: (
        "Style: Default,DejaVu Sans,62,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2,3,2,60,60,360,1"
    ),
}


def get_video_dimensions(video_path: Path | str) -> Tuple[int, int]:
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
    caption_style: CaptionStyle = CaptionStyle.BOLD_YELLOW,
) -> Optional[Path]:
    """
    Generate styled .ass subtitles with active-word highlighting grouped in 3-word phrases.
    """
    if caption_style == CaptionStyle.NONE:
        return None

    filtered = [w for w in words if clip_start - 0.05 <= w.start <= clip_end]
    if not filtered:
        return None

    style_line = _ASS_STYLE_LINES.get(caption_style, _ASS_STYLE_LINES[CaptionStyle.BOLD_YELLOW])
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_line}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: List[str] = []
    groups: List[List[TranscriptWord]] = []
    for w in filtered:
        prev = groups[-1] if groups else None
        if prev and len(prev) < 3 and w.start - prev[-1].end < 0.6 and not prev[-1].word.endswith((".", "?", "!")):
            prev.append(w)
        else:
            groups.append([w])
    for i, group in enumerate(groups):
        g_start = max(0.0, group[0].start - clip_start)
        g_end = max(g_start + 0.2, group[-1].end - clip_start)
        if i + 1 < len(groups):
            g_end = min(g_end, max(g_start + 0.05, groups[i + 1][0].start - clip_start))

        karaoke_parts = []
        cursor = group[0].start
        for w in group:
            gap_cs = int(round((w.start - cursor) * 100))
            if gap_cs > 0:
                karaoke_parts.append(f"{{\\k{gap_cs}}}")
            cursor = max(cursor, w.end)
            dur_cs = max(10, int(round((w.end - w.start) * 100)))
            # Caption text can be typed by the person, so drop anything ASS reads as a command
            safe_word = re.sub(r"[{}\\\r\n]", "", w.word).upper()
            karaoke_parts.append(f"{{\\k{dur_cs}}}{safe_word}")

        line_text = " ".join(karaoke_parts).replace("} {", "}{")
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
    hook_banner_text: Optional[str] = None,
    layout_mode: str = "cam_game",
) -> str:
    """
    Build FFmpeg filter_complex string producing 1080x1920 vertical video.
    """
    settings = get_settings()
    out_w = settings.OUTPUT_WIDTH
    out_h = settings.OUTPUT_HEIGHT
    cam_box = _resolve_webcam_crop(webcam, width, height)

    if layout_mode == "cam_only":
        if cam_box:
            cw, ch, cx, cy = cam_box
        else:
            cw = max(2, int(width * 0.28))
            ch = max(2, int(height * 0.28))
            cx, cy = 0, 0
        chain = (
            f"[0:v]crop={cw}:{ch}:{cx}:{cy},"
            f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
            f"crop={out_w}:{out_h}[vbase]"
        )
    elif layout_mode != "game_only" and wide_action and not (
        cam_box and webcam.quadrant != WebcamQuadrant.CENTER_CAM
    ):
        chain = (
            f"[0:v]split=2[vbg][vfg];"
            # Blurred at quarter size and scaled back up: it looks the same and is far cheaper
            f"[vbg]scale={out_w // 4}:{out_h // 4}:force_original_aspect_ratio=increase,"
            f"crop={out_w // 4}:{out_h // 4},boxblur=5:5,scale={out_w}:{out_h},setsar=1[bg];"
            f"[vfg]scale={out_w}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2[vbase]"
        )
    elif layout_mode != "game_only" and cam_box and webcam.quadrant != WebcamQuadrant.CENTER_CAM:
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

    if hook_banner_text and hook_banner_text.strip():
        safe_hook = (
            hook_banner_text.strip()
            .replace("\\", "\\\\")
            .replace(":", "\\:")
            .replace("'", "")
        )
        chain += (
            f";[{cur}]drawtext=text='{safe_hook}':fontsize=42:fontcolor=white:"
            f"x=(w-text_w)/2:y=110:box=1:boxcolor=black@0.65:boxborderw=16:"
            f"enable='between(t,0,3)'[vhook]"
        )
        cur = "vhook"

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
    source_video_path: Path | str,
    output_path: Path,
    clip: RankedClip,
    start_offset_in_source: float = 0.0,
    watermark_text: Optional[str] = None,
    enable_captions: bool = True,
    wide_action: Optional[bool] = None,
    caption_style: CaptionStyle = CaptionStyle.BOLD_YELLOW,
    show_hook_banner: bool = False,
    layout_mode: str = "cam_game",
) -> Tuple[Path, Optional[Path]]:
    """
    Render vertical 1080x1920 clip + JPEG thumbnail. The source is a local file or a stream URL,
    read from start_offset_in_source.
    """
    settings = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    duration = max(5.0, clip.end_time - clip.start_time)

    width, height = get_video_dimensions(source_video_path)

    ass_path: Optional[Path] = None
    if enable_captions and caption_style != CaptionStyle.NONE and clip.words:
        ass_candidate = output_path.with_suffix(".ass")
        ass_path = generate_ass_subtitles(
            words=clip.words,
            clip_start=clip.start_time,
            clip_end=clip.end_time,
            output_path=ass_candidate,
            caption_style=caption_style,
        )

    use_wide_action = (
        wide_action if wide_action is not None else bool(getattr(clip, "wide_action", False))
    )
    hook_banner_text = (
        clip.hook_caption
        if show_hook_banner and clip.hook_caption and clip.hook_caption.strip()
        else None
    )
    filter_complex = build_video_filter(
        width=width,
        height=height,
        webcam=clip.webcam,
        ass_path=ass_path,
        watermark_text=watermark_text,
        wide_action=use_wide_action,
        hook_banner_text=hook_banner_text,
        layout_mode=layout_mode,
    )

    cmd = [
        "ffmpeg", "-y",
        *ffmpeg_input_timeout_args(str(source_video_path)),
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

    res = subprocess.run(cmd, capture_output=True, text=True, timeout=480)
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
