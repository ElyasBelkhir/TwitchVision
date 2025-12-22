"""
Render Pipeline - FFmpeg Vertical Crop & Export
Converts clips to 9:16 vertical TikTok format
"""
import subprocess
import json
from pathlib import Path
from datetime import datetime
from typing import Tuple

from models import HypeMoment
from config import Config


def render_vertical_clip(
    video_path: str,
    moment: HypeMoment,
    output_filename: str = None,
    vod_duration: float = None
) -> str:
    """
    Crops clip to 9:16 vertical format and exports final TikTok.

    Uses FFmpeg to:
    1. Extract the verified time range
    2. Crop to center (9:16 aspect ratio)
    3. Scale to exact TikTok dimensions (1080x1920)
    4. Export with high quality settings

    Args:
        video_path: Path to source VOD
        moment: HypeMoment to render
        output_filename: Optional custom filename (default: auto-generated)
        vod_duration: Total VOD duration (for boundary checks)

    Returns:
        Path to rendered clip file

    Raises:
        Exception: If rendering fails
    """
    print(f"🎬 Rendering vertical TikTok clip...")

    # Determine clip duration (15-30 seconds)
    clip_duration = moment.end_time - moment.start_time

    # Adjust to meet duration requirements
    start_time, duration = adjust_clip_duration(
        moment.start_time,
        clip_duration,
        vod_duration or float('inf')
    )

    print(f"   Time range: {start_time:.1f}s - {start_time + duration:.1f}s ({duration:.1f}s)")

    # Generate output filename if not provided
    if output_filename is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"tiktok_clip_{timestamp}_{int(start_time)}.mp4"

    output_path = Config.OUTPUT_DIR / output_filename

    # Ensure output directory exists
    Config.OUTPUT_DIR.mkdir(exist_ok=True)

    # Crop and export using FFmpeg
    crop_and_export(
        input_path=video_path,
        output_path=str(output_path),
        start_time=start_time,
        duration=duration
    )

    print(f"✅ Rendered: {output_path.name}")
    print(f"   Size: {output_path.stat().st_size / 1e6:.2f} MB")

    return str(output_path)


def adjust_clip_duration(
    start_time: float,
    duration: float,
    vod_duration: float
) -> Tuple[float, float]:
    """
    Adjusts clip duration to meet 15-30 second requirements.

    Strategy:
    - If < 15s: Extend symmetrically (add to both start and end)
    - If > 30s: Cap at 30s
    - Ensure we don't go below 0 or beyond VOD end

    Args:
        start_time: Original start time
        duration: Original duration
        vod_duration: Total VOD duration

    Returns:
        Tuple of (adjusted_start_time, adjusted_duration)
    """
    min_dur = Config.MIN_CLIP_DURATION
    max_dur = Config.MAX_CLIP_DURATION

    # If too short, extend symmetrically
    if duration < min_dur:
        deficit = min_dur - duration
        # Add half to start, half to end
        start_time = max(0, start_time - deficit / 2)
        duration = min_dur

        # If extended beyond VOD end, shift back
        if start_time + duration > vod_duration:
            start_time = max(0, vod_duration - duration)
            duration = min(min_dur, vod_duration)

    # If too long, cap at max
    elif duration > max_dur:
        duration = max_dur

    return start_time, duration


def crop_and_export(
    input_path: str,
    output_path: str,
    start_time: float,
    duration: float
):
    """
    FFmpeg vertical crop strategy for TikTok format.

    Strategy:
    1. Probe input video dimensions
    2. Calculate center crop for 9:16 aspect ratio
    3. Extract + crop + scale in single FFmpeg pass
    4. Export with high quality (5Mbps video, 128k audio)

    Most Twitch streams are 16:9 (1920x1080):
    - Target: 9:16 (1080x1920)
    - Crop width to 1080 from center
    - Scale height to 1920

    Args:
        input_path: Path to source video
        output_path: Path for output file
        start_time: Start time in seconds
        duration: Duration in seconds

    Raises:
        Exception: If FFmpeg fails
    """
    # Get input dimensions using ffprobe
    width, height = get_video_dimensions(input_path)

    print(f"   Input: {width}x{height}")

    # Calculate crop for 9:16 aspect ratio
    target_aspect = 9 / 16  # 0.5625
    current_aspect = width / height

    if current_aspect > target_aspect:
        # Video is wider than 9:16, crop width (common case)
        new_width = int(height * target_aspect)
        new_height = height
        x_offset = (width - new_width) // 2  # Center horizontally
        y_offset = 0
    else:
        # Video is taller than 9:16 (rare), crop height
        new_width = width
        new_height = int(width / target_aspect)
        x_offset = 0
        y_offset = (height - new_height) // 2  # Center vertically

    print(f"   Crop: {new_width}x{new_height} at offset ({x_offset}, {y_offset})")

    # Build FFmpeg command
    # -ss before -i for fast seeking
    # crop filter: crop=width:height:x:y
    # scale filter: scale=width:height
    cmd = [
        "ffmpeg",
        "-y",  # Overwrite output
        "-ss", str(start_time),  # Seek to start (before -i for speed)
        "-i", input_path,
        "-t", str(duration),  # Duration
        "-vf", f"crop={new_width}:{new_height}:{x_offset}:{y_offset},scale={Config.OUTPUT_WIDTH}:{Config.OUTPUT_HEIGHT}",
        "-c:v", "libx264",  # H.264 codec
        "-preset", Config.FFMPEG_PRESET,  # Encoding speed
        "-b:v", Config.VIDEO_BITRATE,  # Video bitrate
        "-c:a", "aac",  # AAC audio
        "-b:a", Config.AUDIO_BITRATE,  # Audio bitrate
        "-movflags", "+faststart",  # Optimize for streaming
        output_path
    ]

    print(f"   Running FFmpeg...")

    # Run FFmpeg
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        raise Exception(f"FFmpeg rendering failed: {result.stderr}")

    print(f"   Output: {Config.OUTPUT_WIDTH}x{Config.OUTPUT_HEIGHT}")


def get_video_dimensions(video_path: str) -> Tuple[int, int]:
    """
    Gets video width and height using ffprobe.

    Args:
        video_path: Path to video file

    Returns:
        Tuple of (width, height)

    Raises:
        Exception: If ffprobe fails
    """
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "json",
        video_path
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        raise Exception(f"ffprobe failed: {result.stderr}")

    data = json.loads(result.stdout)
    stream = data["streams"][0]
    width = int(stream["width"])
    height = int(stream["height"])

    return width, height
