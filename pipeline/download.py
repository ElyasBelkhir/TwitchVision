"""
Download Pipeline - Download Twitch VOD and Chat
Uses twitch-archiver to download video and chat data
"""
import os
import subprocess
import json
import re
from pathlib import Path
from typing import Tuple

from config import Config


def download_vod(vod_url: str) -> Tuple[str, str, float]:
    """
    Downloads Twitch VOD and chat using twitch-archiver.

    Args:
        vod_url: Twitch VOD URL (e.g., https://www.twitch.tv/videos/1234567890)

    Returns:
        Tuple of (video_path, chat_path, vod_duration)

    Raises:
        Exception: If download fails or files not found
    """
    # Extract VOD ID from URL
    vod_id = extract_vod_id(vod_url)

    # Check if VOD is already downloaded
    existing_vod_dirs = list(Config.DOWNLOAD_DIR.glob(f"*{vod_id}"))
    if existing_vod_dirs:
        vod_dir = existing_vod_dirs[0]

        # Check if it has both video and chat
        video_files = list(vod_dir.glob("*.mp4")) + list(vod_dir.glob("*.mkv"))
        chat_files = list(vod_dir.glob("*chat*.json"))

        if video_files and chat_files:
            print(f"✅ VOD already downloaded: {vod_dir.name}")
            print(f"   Skipping download, using existing files")

            video_path = video_files[0]
            chat_path = chat_files[0]

            # Get video duration
            duration = get_video_duration(str(video_path))

            print(f"   Video: {video_path.name} ({video_path.stat().st_size / 1e6:.1f} MB)")
            print(f"   Chat: {chat_path.name}")
            print(f"   Duration: {duration:.1f}s ({duration/60:.1f} min)")

            return str(video_path), str(chat_path), duration

    print(f"📥 Downloading VOD: {vod_url}")
    print(f"   VOD ID: {vod_id}")

    # Ensure download directory exists
    Config.DOWNLOAD_DIR.mkdir(exist_ok=True)

    # Download VOD with chat using twitch-archiver
    # Command: twitch-archiver -v <vod_id> -d <directory>
    # Note: Both video and chat are downloaded by default (don't use -C or -V flags)
    cmd = [
        "twitch-archiver",
        "-v", vod_id,
        "-d", str(Config.DOWNLOAD_DIR)
    ]

    # Add OAuth token if available (required for chat on many channels)
    oauth_token = os.getenv("TWITCH_OAUTH_TOKEN")
    if oauth_token:
        cmd.extend(["-o", oauth_token])
        print(f"   Using OAuth authentication for chat access")

    print(f"   Running: {' '.join(cmd)}")

    # Run with timeout (30 minutes for large VODs)
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=1800
    )

    if result.returncode != 0:
        raise Exception(f"Download failed: {result.stderr}")

    # Find downloaded files
    # twitch-archiver creates a subdirectory: <date>_<time> - <stream_title> - <vod_id>/
    # Inside: video.mp4, verbose_chat.json, readable_chat.txt, vod.json

    # Find the VOD directory (ends with the VOD ID)
    vod_dirs = list(Config.DOWNLOAD_DIR.glob(f"*{vod_id}"))
    if not vod_dirs:
        raise Exception(f"VOD directory not found for ID: {vod_id}")

    vod_dir = vod_dirs[0]  # Use first match

    # Find video file (usually video.mp4 or similar)
    video_files = list(vod_dir.glob("*.mp4")) + list(vod_dir.glob("*.mkv"))
    if not video_files:
        raise Exception(f"Video file not found in: {vod_dir}")
    video_path = video_files[0]

    # Find chat file (verbose_chat.json contains full data)
    chat_path = vod_dir / "verbose_chat.json"
    if not chat_path.exists():
        # Try alternative patterns
        chat_files = list(vod_dir.glob("*chat*.json"))
        if chat_files:
            chat_path = chat_files[0]
        else:
            raise Exception(
                f"Chat file not found - chat may not be available for this VOD.\n"
                f"  Possible causes:\n"
                f"  - Chat replay disabled by streamer\n"
                f"  - VOD requires OAuth authentication (run: twitch-archiver --help for -o flag)\n"
                f"  - Chat data was deleted by Twitch\n"
                f"  Try a different, more recent VOD with active chat."
            )

    print(f"✅ Downloaded video: {video_path.name} ({video_path.stat().st_size / 1e6:.1f} MB)")
    print(f"✅ Downloaded chat: {chat_path.name}")

    # Get video duration using ffprobe
    duration = get_video_duration(str(video_path))
    print(f"   Duration: {duration:.1f}s ({duration/60:.1f} min)")

    return str(video_path), str(chat_path), duration


def extract_vod_id(vod_url: str) -> str:
    """
    Extracts VOD ID from Twitch URL.

    Supports formats:
    - https://www.twitch.tv/videos/1234567890
    - https://twitch.tv/videos/1234567890
    - twitch.tv/videos/1234567890
    - 1234567890 (already just the ID)

    Args:
        vod_url: Twitch VOD URL or ID

    Returns:
        VOD ID string

    Raises:
        ValueError: If URL format is invalid
    """
    # Pattern: /videos/NUMBER
    match = re.search(r'/videos/(\d+)', vod_url)
    if match:
        return match.group(1)

    # Check if already just a number
    if vod_url.isdigit():
        return vod_url

    raise ValueError(f"Invalid Twitch VOD URL format: {vod_url}")


def get_video_duration(video_path: str) -> float:
    """
    Gets video duration in seconds using ffprobe.

    Args:
        video_path: Path to video file

    Returns:
        Duration in seconds

    Raises:
        Exception: If ffprobe fails
    """
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        video_path
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        raise Exception(f"ffprobe failed: {result.stderr}")

    data = json.loads(result.stdout)
    duration = float(data["format"]["duration"])

    return duration
