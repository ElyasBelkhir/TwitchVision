"""
Stage 0 & Partial Fetch Ingestion:
- Chat-only download (never downloads full 10GB+ VOD MP4)
- yt-dlp HLS stream URL resolution (360p proxy + 1080p source + bestaudio)
- FFmpeg partial HLS segment extraction for candidates and final renders
"""
import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

import httpx

from core.hype import analyze_chat_hype
from core.models import TranscriptSegment, VodMetadata

logger = logging.getLogger(__name__)

TWITCH_PUBLIC_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
CHAT_PAGE_ATTEMPTS = 4
CHAT_EMPTY_LIMIT = 4
CHAT_GRID_STEPS = (10, 30, 60, 300)
# Sampling reads one request at a time, well under the rate Twitch is reported to answer with empty pages
CHAT_REQUEST_GAP_SEC = 0.2
CHAT_BLANK_PAUSE_SEC = 10.0
CHAT_SAMPLE_EVERY_SEC = 30
CHAT_SAMPLE_BUDGET_SEC = 420.0
CHAT_SPIKES_READ_IN_FULL = 40
CHAT_SPIKE_MARGIN_SEC = 45
TWITCH_GQL_CHAT_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"


def _resolve_bin(name: str) -> str:
    """Resolve binary from active Python venv bin dir first, then PATH."""
    venv_bin = Path(sys.executable).parent / name
    if venv_bin.exists():
        return str(venv_bin)
    found = shutil.which(name)
    return found or name


class VodAccessError(RuntimeError):
    """Raised when a Twitch VOD is private, deleted, or subscriber-gated."""


_CHANNEL_URL_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?twitch\.tv/([A-Za-z0-9_]{3,25})(?:/.*|\?.*)?$",
    re.IGNORECASE,
)


def extract_channel_login(vod_or_channel: str) -> Optional[str]:
    """Extract Twitch channel login if input is a channel URL (not /videos/<id>) or @handle."""
    cleaned = vod_or_channel.strip()
    if re.search(r"/videos/\d+", cleaned) or cleaned.isdigit():
        return None
    if cleaned.startswith("@") and re.fullmatch(r"@[A-Za-z0-9_]{3,25}", cleaned):
        return cleaned[1:].lower()
    m = _CHANNEL_URL_RE.match(cleaned)
    if m:
        login = m.group(1).lower()
        if login not in {"videos", "directory", "settings", "subscriptions"}:
            return login
    return None


def resolve_live_channel_vod(channel_login: str) -> tuple[str, bool]:
    """
    Resolve a live Twitch channel to its active in-progress archive VOD ID.
    Returns (vod_id, is_live). Raises VodAccessError if offline or VOD archiving is disabled.
    """
    login = channel_login.strip().lower().lstrip("@")
    query = """
    query($login: String!) {
      user(login: $login) {
        id
        stream { id }
        videos(first: 1, type: ARCHIVE) {
          edges {
            node { id lengthSeconds }
          }
        }
      }
    }
    """
    with httpx.Client(timeout=10.0, headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID}) as client:
        resp = client.post(
            "https://gql.twitch.tv/gql",
            json={"query": query, "variables": {"login": login}},
        )
        if resp.status_code != 200:
            raise VodAccessError(f"Failed to check live channel '{login}' ({resp.status_code})")
        user = (resp.json().get("data") or {}).get("user")
        if not user:
            raise VodAccessError(f"Twitch channel '{login}' not found.")
        is_live = bool(user.get("stream"))
        edges = ((user.get("videos") or {}).get("edges")) or []
        if not is_live:
            raise VodAccessError(
                f"Channel '{login}' is currently offline. Paste a VOD URL or wait until they go live."
            )
        if not edges:
            raise VodAccessError(
                f"Channel '{login}' is live, but VOD archiving ('Store Past Broadcasts') is disabled."
            )
        vod_id = str(edges[0]["node"]["id"])
        return vod_id, True


_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")


def extract_youtube_id(url: str) -> Optional[str]:
    """Extract YouTube video ID from watch, youtu.be, or /live/ URLs."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if not re.match(r"^https?://", cleaned, re.IGNORECASE):
        if re.match(r"^(?:www\.|m\.|music\.)?(?:youtube\.com|youtu\.be)/", cleaned, re.IGNORECASE):
            cleaned = f"https://{cleaned}"
        else:
            return None

    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.split("/") if p]

    if host in ("youtu.be", "www.youtu.be"):
        if parts and _YOUTUBE_ID_RE.match(parts[0]):
            return parts[0]
        return None

    if host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if parsed.path in ("/watch", "/watch/"):
            video_ids = parse_qs(parsed.query).get("v") or []
            if video_ids and _YOUTUBE_ID_RE.match(video_ids[0]):
                return video_ids[0]
            return None
        if len(parts) >= 2 and parts[0] in ("live", "shorts", "embed", "v"):
            if _YOUTUBE_ID_RE.match(parts[1]):
                return parts[1]
    return None


def is_youtube_url(url: str) -> bool:
    """Return True if the given string is a supported YouTube video/live URL."""
    return extract_youtube_id(url) is not None


def extract_vod_id(vod_url: str) -> str:
    """Extract Twitch VOD ID or prefixed YouTube ID (`yt_<id>`) from a URL, raw ID, or live channel URL."""
    cleaned = vod_url.strip()
    if cleaned.startswith("yt_") and len(cleaned) > 3:
        return cleaned
    yt_id = extract_youtube_id(cleaned)
    if yt_id:
        return f"yt_{yt_id}"
    match = re.search(r"/videos/(\d+)", cleaned)
    if match:
        return match.group(1)
    if cleaned.isdigit():
        return cleaned
    channel = extract_channel_login(cleaned)
    if channel:
        vod_id, _ = resolve_live_channel_vod(channel)
        return vod_id
    raise ValueError(f"Invalid Twitch VOD or channel URL: {vod_url}")


def normalize_vod_url(vod_url_or_id: str) -> str:
    """Return canonical Twitch or YouTube VOD URL."""
    cleaned = vod_url_or_id.strip()
    if cleaned.startswith("yt_") and len(cleaned) > 3:
        return f"https://www.youtube.com/watch?v={cleaned.removeprefix('yt_')}"
    yt_id = extract_youtube_id(cleaned)
    if yt_id:
        return f"https://www.youtube.com/watch?v={yt_id}"
    vod_id = extract_vod_id(cleaned)
    return f"https://www.twitch.tv/videos/{vod_id}"


def _is_port_open(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _ensure_yt_sidecars() -> None:
    """Start bgutil PO-token HTTP server (4416) and Cloudflare WARP wireproxy (1080) if installed."""
    import shutil
    import tempfile
    import time

    pot_entry = Path("/opt/bgutil-pot/server/build/main.js")
    if pot_entry.exists() and not _is_port_open(4416):
        subprocess.Popen(
            ["node", str(pot_entry)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(20):
            if _is_port_open(4416):
                break
            time.sleep(0.2)

    if os.getenv("YT_PROXY_URL", "").strip():
        return

    if shutil.which("wgcf") and shutil.which("wireproxy") and not _is_port_open(1080):
        wgcf_dir = Path(tempfile.gettempdir()) / "tv_wgcf"
        wgcf_dir.mkdir(parents=True, exist_ok=True)
        wp_conf = wgcf_dir / "wireproxy.conf"
        if not wp_conf.exists():
            try:
                if not (wgcf_dir / "wgcf-account.toml").exists():
                    subprocess.run(
                        ["wgcf", "register", "--accept-tos"],
                        cwd=wgcf_dir,
                        capture_output=True,
                        timeout=15,
                    )
                if not (wgcf_dir / "wgcf-profile.conf").exists():
                    subprocess.run(
                        ["wgcf", "generate"],
                        cwd=wgcf_dir,
                        capture_output=True,
                        timeout=15,
                    )
                profile_txt = (wgcf_dir / "wgcf-profile.conf").read_text()
                kv: dict[str, str] = {}
                for line in profile_txt.splitlines():
                    if "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip()
                        if k == "Address":
                            # wireproxy expects a single IPv4 or IPv6 CIDR per Address line
                            v = v.split(",")[0].strip()
                        kv[k] = v
                if {"PrivateKey", "Address", "PublicKey", "Endpoint"} <= kv.keys():
                    wp_conf.write_text(
                        "[Interface]\n"
                        f"PrivateKey = {kv['PrivateKey']}\n"
                        f"Address = {kv['Address']}\n"
                        "DNS = 1.1.1.1\n\n"
                        "[Peer]\n"
                        f"PublicKey = {kv['PublicKey']}\n"
                        f"Endpoint = {kv['Endpoint']}\n\n"
                        "[Socks5]\n"
                        "BindAddress = 127.0.0.1:1080\n"
                    )
            except Exception:
                return

        if wp_conf.exists():
            subprocess.Popen(
                ["wireproxy", "-c", str(wp_conf)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for _ in range(25):
                if _is_port_open(1080):
                    break
                time.sleep(0.2)


def _youtube_ytdlp_args() -> list[str]:
    """Build yt-dlp proxy, PO-token, and optional cookie flags for YouTube."""
    import base64
    import tempfile

    _ensure_yt_sidecars()
    args: list[str] = []

    yt_proxy = os.getenv("YT_PROXY_URL", "").strip()
    use_cookies = os.getenv("YT_USE_COOKIES", "").strip() == "1"
    if yt_proxy:
        args.extend(["--proxy", yt_proxy])
    elif not use_cookies and _is_port_open(1080):
        args.extend(["--proxy", "socks5://127.0.0.1:1080"])

    if use_cookies:
        cookies_b64 = os.getenv("YOUTUBE_COOKIES_B64", "").strip()
        if cookies_b64:
            cookie_path = Path(tempfile.gettempdir()) / "tv_yt_cookies.txt"
            if not cookie_path.exists():
                try:
                    cookie_path.write_bytes(base64.b64decode(cookies_b64))
                except Exception:
                    return args
            args.extend(["--cookies", str(cookie_path)])
    return args


def fetch_vod_metadata(vod_url_or_id: str) -> VodMetadata:
    """
    Resolve VOD metadata and HLS stream URLs using yt-dlp without downloading video.
    Supports Twitch VODs, live Twitch channel URLs, and YouTube VOD/live URLs.
    """
    cleaned = vod_url_or_id.strip()
    is_yt = cleaned.startswith("yt_") or is_youtube_url(cleaned)
    is_live = False

    if is_yt:
        vod_id = extract_vod_id(cleaned)
        url = normalize_vod_url(vod_id)
    else:
        channel_login = extract_channel_login(cleaned)
        if channel_login:
            vod_id, is_live = resolve_live_channel_vod(channel_login)
        else:
            vod_id = extract_vod_id(cleaned)
        url = normalize_vod_url(vod_id)

    cmd = [_resolve_bin("yt-dlp"), "--dump-single-json", "--no-playlist", "--no-warnings"]
    if is_yt:
        cmd.extend(_youtube_ytdlp_args())
    cmd.append(url)
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)

    if result.returncode != 0:
        stderr = result.stderr.strip()
        lower = stderr.lower()
        if any(tok in lower for tok in ("not a bot", "sign in to confirm", "cookies")):
            raise VodAccessError(
                "YouTube blocked this server IP as a bot. Set YOUTUBE_COOKIES_B64 on Railway/Modal or try another video."
            )
        if any(tok in lower for tok in ("subscriber", "private", "not found", "404", "unavailable")):
            raise VodAccessError(f"Cannot access VOD {vod_id}: {stderr}")
        raise RuntimeError(f"yt-dlp metadata failed for {vod_id}: {stderr}")

    info = json.loads(result.stdout)
    formats = info.get("formats") or []

    hls_low_url = _pick_format_url(formats, max_height=480, target_height=360)
    hls_high_url = _pick_format_url(formats, max_height=1080, target_height=1080)
    audio_url = _pick_audio_url(formats)

    if not hls_high_url:
        hls_high_url = info.get("url")
    if not hls_low_url:
        hls_low_url = hls_high_url

    return VodMetadata(
        vod_id=vod_id,
        url=url,
        title=info.get("title") or f"VOD {vod_id}",
        channel=info.get("uploader") or info.get("channel") or "",
        duration_seconds=float(info.get("duration") or 0.0),
        is_live=is_live or bool(info.get("is_live")),
        source="youtube" if is_yt else "twitch",
        hls_low_url=hls_low_url,
        hls_high_url=hls_high_url,
        audio_url=audio_url,
    )


def download_youtube_media(url: str, output_dir: Path) -> Path:
    """Download YouTube video+audio locally via yt-dlp so FFmpeg never hits 403 on raw googlevideo URLs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_template = str(output_dir / "yt_source.%(ext)s")
    target_url = normalize_vod_url(url)
    cmd = [
        _resolve_bin("yt-dlp"),
        "--no-playlist",
        "--no-warnings",
        "-f",
        "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]/best",
        "--merge-output-format",
        "mp4",
        "-o",
        out_template,
        *_youtube_ytdlp_args(),
        target_url,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if result.returncode != 0:
        stderr = result.stderr.strip()
        lower = stderr.lower()
        if any(tok in lower for tok in ("not a bot", "sign in to confirm", "cookies")):
            raise VodAccessError(
                "YouTube blocked this server IP as a bot. Set YOUTUBE_COOKIES_B64 on Railway/Modal or try another video."
            )
        raise RuntimeError(f"yt-dlp download failed for {target_url}: {stderr[-500:]}")
    for ext in ("mp4", "mkv", "webm"):
        candidate = output_dir / f"yt_source.{ext}"
        if candidate.exists():
            return candidate
    matches = sorted(output_dir.glob("yt_source.*"))
    if matches:
        return matches[0]
    raise RuntimeError(f"yt-dlp download produced no output file in {output_dir}")


def fetch_youtube_heatmap(url: str) -> list[dict]:
    """
    Fetch YouTube 'Most Replayed' heatmap buckets via yt-dlp without downloading video.
    Returns a list of {"start_time": float, "end_time": float, "value": float} dicts.
    """
    target_url = normalize_vod_url(url)
    cmd = [
        _resolve_bin("yt-dlp"),
        "--dump-single-json",
        "--no-playlist",
        "--no-warnings",
        *_youtube_ytdlp_args(),
        target_url,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except Exception:
        return []
    if result.returncode != 0:
        return []

    try:
        info = json.loads(result.stdout)
    except Exception:
        return []

    raw_heatmap = info.get("heatmap") or []
    buckets: list[dict] = []
    for item in raw_heatmap:
        if not isinstance(item, dict):
            continue
        try:
            buckets.append(
                {
                    "start_time": float(item["start_time"]),
                    "end_time": float(item["end_time"]),
                    "value": float(item["value"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return buckets


def download_youtube_subtitles(url: str, work_dir: Path) -> Optional[Path]:
    """
    Download English VTT subtitles (manual or auto-generated) for a YouTube video via yt-dlp.
    Returns the path to the downloaded .vtt file, or None if unavailable.
    """
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    vod_id = extract_vod_id(url)
    target_url = normalize_vod_url(vod_id)

    existing = sorted(work_dir.glob(f"{vod_id}*.vtt"))
    if existing:
        return existing[0]

    cmd = [
        _resolve_bin("yt-dlp"),
        "--write-auto-subs",
        "--write-subs",
        "--sub-lang",
        "en",
        "--sub-format",
        "vtt",
        "--skip-download",
        "--no-playlist",
        "--no-warnings",
        *_youtube_ytdlp_args(),
        "-o",
        str(work_dir / f"{vod_id}.%(ext)s"),
        target_url,
    ]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except Exception:
        return None

    matches = sorted(work_dir.glob(f"{vod_id}*.vtt"))
    return matches[0] if matches else None


_VTT_TIMESTAMP_RE = re.compile(
    r"^\s*(\d{1,2}:)?(\d{2}):(\d{2}[.,]\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2}[.,]\d{3})"
)
_VTT_TAG_RE = re.compile(r"<[^>]+>")


def _parse_vtt_ts(hours: Optional[str], minutes: str, seconds: str) -> float:
    h = int(hours.rstrip(":")) if hours else 0
    m = int(minutes)
    s = float(seconds.replace(",", "."))
    return h * 3600.0 + m * 60.0 + s


def parse_vtt_subtitles(vtt_path: Path) -> list[TranscriptSegment]:
    """Parse a WebVTT (.vtt) subtitle file into TranscriptSegment objects."""
    path = Path(vtt_path)
    if not path.exists():
        return []

    content = path.read_text(encoding="utf-8", errors="replace")
    segments: list[TranscriptSegment] = []

    lines = content.splitlines()
    previous_lines: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        match = _VTT_TIMESTAMP_RE.match(line)
        if not match:
            i += 1
            continue

        start = _parse_vtt_ts(match.group(1), match.group(2), match.group(3))
        end = _parse_vtt_ts(match.group(4), match.group(5), match.group(6))
        i += 1

        text_lines: list[str] = []
        while i < len(lines) and lines[i].strip() != "":
            cleaned = _VTT_TAG_RE.sub("", lines[i])
            cleaned = html.unescape(cleaned).strip()
            if cleaned:
                text_lines.append(cleaned)
            i += 1

        # Auto-captions roll: each cue repeats the line before it
        fresh = text_lines[1:] if previous_lines and text_lines[:1] == previous_lines[-1:] else text_lines
        previous_lines = text_lines or previous_lines
        text = " ".join(fresh).strip()
        if not text:
            if text_lines and segments:
                segments[-1].end = max(segments[-1].end, end)
            continue

        if segments and text == segments[-1].text:
            segments[-1].end = max(segments[-1].end, end)
        else:
            segments.append(TranscriptSegment(start=start, end=end, text=text))

    return segments


def _pick_format_url(formats: list, max_height: int, target_height: int) -> Optional[str]:
    """Pick closest video format URL under max_height."""
    video_formats = [
        f for f in formats
        if f.get("url") and f.get("vcodec") not in (None, "none") and f.get("height")
    ]
    if not video_formats:
        return None
    under_cap = [f for f in video_formats if int(f["height"]) <= max_height]
    pool = under_cap if under_cap else video_formats
    best = min(pool, key=lambda f: (abs(int(f["height"]) - target_height), -(f.get("fps") or 30)))
    return best["url"]


def _pick_audio_url(formats: list) -> Optional[str]:
    """Pick audio-only format URL when available, else lowest-height stream."""
    audio_only = [
        f for f in formats
        if f.get("url") and f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")
    ]
    if audio_only:
        return audio_only[0]["url"]
    return _pick_format_url(formats, max_height=360, target_height=160)


def _fetch_chat_page(new_client: Callable[[], httpx.Client], vod_id: str, offset: int) -> tuple[list, str]:
    """
    One page of chat messages around `offset`, and what Twitch said if the page is empty.
    Retries, then raises if Twitch keeps refusing. Each request opens its own connection: on the
    worker, only the first request on a connection got any messages.
    """
    body = [
        {
            "operationName": "VideoCommentsByOffsetOrCursor",
            "variables": {"videoID": vod_id, "contentOffsetSeconds": offset},
            "extensions": {"persistedQuery": {"version": 1, "sha256Hash": TWITCH_GQL_CHAT_HASH}},
        }
    ]
    problem = ""
    for attempt in range(CHAT_PAGE_ATTEMPTS):
        if attempt:
            time.sleep(2 ** (attempt - 1))
        try:
            with new_client() as client:
                resp = client.post("https://gql.twitch.tv/gql", json=body)
            if resp.status_code != 200:
                problem = f"status {resp.status_code}"
                continue
            answer = resp.json()[0]
            video = (answer.get("data") or {}).get("video")
            comments = (video or {}).get("comments")
            if comments is None:
                if not answer.get("errors"):
                    return [], str(answer)[:300]
                problem = str(answer["errors"][0].get("message"))[:100]
                continue
            edges = comments.get("edges") or []
            return edges, "" if edges else str(answer)[:300]
        except (httpx.HTTPError, ValueError) as exc:
            problem = type(exc).__name__
    raise VodAccessError(f"Twitch chat stopped answering: {problem}")


def _fetch_chat_slice(
    new_client: Callable[[], httpx.Client],
    vod_id: str,
    start_sec: float,
    end_sec: float,
    max_pages: int = 4000,
) -> list:
    """Fetch chat messages in [start_sec, end_sec) using contentOffsetSeconds pagination."""
    slice_nodes: list = []
    offset = max(0, int(start_sec))
    seen_ids: set = set()
    empty_in_a_row = 0

    for _ in range(max_pages):
        try:
            edges, answer = _fetch_chat_page(new_client, vod_id, offset)
        except VodAccessError as exc:
            logger.warning("Chat from %ds to %ds is missing from %ds on: %s", start_sec, end_sec, offset, exc)
            break
        if not edges:
            # Past the end of the chat, or a request that came back with nothing
            empty_in_a_row += 1
            if empty_in_a_row == CHAT_EMPTY_LIMIT:
                if offset < end_sec - 120:
                    print(f"Chat part {int(start_sec)}s stopped at {offset}s, Twitch sent: {answer}")
                break
            offset += 30
            if offset >= end_sec:
                break
            continue
        empty_in_a_row = 0

        # Twitch's "has next page" flag is sometimes false in the middle of a video, so it is ignored
        last_ts = -1
        for edge in edges:
            node = edge.get("node") or {}
            msg_ts = float(node.get("contentOffsetSeconds") or 0)
            last_ts = max(last_ts, int(msg_ts))
            if msg_ts >= end_sec:
                break
            msg_id = node.get("id")
            if msg_id and msg_id not in seen_ids:
                seen_ids.add(msg_id)
                slice_nodes.append(node)
            elif not msg_id:
                slice_nodes.append(node)

        offset = last_ts + 1 if last_ts >= offset else offset + 30
        if offset >= end_sec:
            break

    return slice_nodes


def _offset_of(node: dict) -> float:
    return float(node.get("contentOffsetSeconds") or 0)


def _sample_chat(
    new_client: Callable[[], httpx.Client], vod_id: str, start_sec: float, end_sec: float, emotes: set[str]
) -> tuple[list, bool]:
    """
    One page every half minute shows how fast chat is moving and what it is saying there. The busiest
    parts are then read in full. What was not read is filled in by repeating the page, so spike
    detection sees the right pace. Returns the messages and whether the whole stretch was covered.
    """
    started = last_request = time.monotonic()
    requests = 0

    def page(offset: int) -> Optional[list]:
        """None if Twitch has nothing to give, even after a pause."""
        nonlocal last_request, requests
        for attempt in range(2):
            time.sleep(max(0.0, CHAT_REQUEST_GAP_SEC - (time.monotonic() - last_request)))
            last_request = time.monotonic()
            requests += 1
            try:
                edges, _ = _fetch_chat_page(new_client, vod_id, offset)
            except VodAccessError as exc:
                logger.warning("Chat stopped at %ds: %s", offset, exc)
                return None
            if edges:
                return [edge.get("node") or {} for edge in edges]
            if not attempt:
                time.sleep(CHAT_BLANK_PAUSE_SEC)
        return None

    every = CHAT_SAMPLE_EVERY_SEC
    filled: list = []
    read = 0
    complete = True
    for offset in range(int(start_sec), int(end_sec), every):
        nodes = page(offset) if time.monotonic() - started < CHAT_SAMPLE_BUDGET_SEC else None
        if nodes is None:
            # Nothing near the very end is just the end of the chat
            complete = offset >= end_sec - 120
            if not complete:
                print(f"Chat sampling stopped at {offset}s of {int(end_sec)}s")
            break
        read += len(nodes)
        seen_to = max(_offset_of(n) for n in nodes)
        cover = min(max(seen_to - offset, 1.0), every)
        inside = [n for n in nodes if offset <= _offset_of(n) < offset + cover]
        shift = 0.0
        while shift < every:
            filled.extend(
                {**n, "id": None, "contentOffsetSeconds": _offset_of(n) + shift}
                for n in inside
                if _offset_of(n) + shift < offset + every
            )
            shift += cover

    if not complete or not filled:
        return filled, complete

    with tempfile.TemporaryDirectory(prefix="tv_chat_") as tmp:
        path = Path(tmp) / "sampled.json"
        path.write_text(json.dumps(filled), encoding="utf-8")
        _, spikes = analyze_chat_hype(path, end_sec, extra_comedy_emotes=emotes, min_spacing_sec=90.0)

    spans: list[list[float]] = []
    for peak in sorted(m.peak_time for m in spikes[:CHAT_SPIKES_READ_IN_FULL]):
        a, b = max(start_sec, peak - CHAT_SPIKE_MARGIN_SEC), min(end_sec, peak + CHAT_SPIKE_MARGIN_SEC)
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])

    full_spans = 0
    for a, b in spans:
        offset, got = int(a), {}
        while offset < b and time.monotonic() - started < CHAT_SAMPLE_BUDGET_SEC:
            nodes = page(offset)
            if nodes is None:
                break
            for n in nodes:
                if a <= _offset_of(n) < b:
                    got[n.get("id") or len(got)] = n
            offset = max(int(max(_offset_of(n) for n in nodes)), offset) + 1
        if offset < b:
            break
        read += len(got)
        full_spans += 1
        filled = [n for n in filled if not a <= _offset_of(n) < b] + list(got.values())

    print(
        f"Chat sampled all {int(end_sec - start_sec) // 60} minutes and read {full_spans} of {len(spans)} "
        f"busy parts in full: {read} messages, {requests} requests, {time.monotonic() - started:.0f}s"
    )
    return filled, True


def download_chat_only(
    vod_id: str,
    work_dir: Path,
    oauth_token: Optional[str] = None,
    vod_duration: float = 0.0,
    start_offset_sec: float = 0.0,
    sample_channel: Optional[str] = None,
    read_slices_if_incomplete: bool = False,
) -> Path:
    """
    Download only the Twitch chat replay JSON directly via Twitch GQL using
    parallel contentOffsetSeconds slices (avoids cursor integrity errors & full VOD download).

    With sample_channel set, the chat is sampled one request at a time instead. If Twitch stops
    answering, what was sampled is returned, or with read_slices_if_incomplete the slices are read.
    """
    from concurrent.futures import ThreadPoolExecutor

    work_dir.mkdir(parents=True, exist_ok=True)
    if start_offset_sec <= 0.0:
        existing = _find_chat_file(work_dir, vod_id)
        if existing:
            return existing

    headers = {"Client-ID": TWITCH_PUBLIC_CLIENT_ID}
    token = oauth_token or os.getenv("TWITCH_OAUTH_TOKEN")
    if token:
        headers["Authorization"] = f"OAuth {token.removeprefix('oauth:')}"

    total_sec = vod_duration if vod_duration > 0 else 14400.0
    slice_len = 600.0  # short slices, so one that fails leaves a small hole
    slices = []
    cur = max(0.0, start_offset_sec)
    while cur < total_sec:
        slices.append((cur, min(total_sec + 5.0, cur + slice_len)))
        cur += slice_len

    def new_client() -> httpx.Client:
        return httpx.Client(timeout=20.0, headers=headers)

    out_path = work_dir / f"{vod_id}_chat.json"
    if sample_channel is not None:
        emotes = fetch_channel_emotes(sample_channel) if sample_channel else set()
        sampled, complete = _sample_chat(new_client, vod_id, max(0.0, start_offset_sec), total_sec, emotes)
        if sampled and (complete or not read_slices_if_incomplete):
            sampled.sort(key=_offset_of)
            out_path.write_text(json.dumps(sampled), encoding="utf-8")
            return out_path

    total_min = max(1, int((total_sec - max(0.0, start_offset_sec)) // 60))

    def run_slice(bounds):
        return _fetch_chat_slice(new_client, vod_id, bounds[0], bounds[1])

    def one_page(offset):
        try:
            edges, _ = _fetch_chat_page(new_client, vod_id, offset)
        except VodAccessError:
            return []
        return [edge.get("node") or {} for edge in edges]

    all_nodes: list = []
    seen: set = set()

    def add(batches) -> int:
        """Keep the new messages and return how many minutes of the video are covered."""
        for batch in batches:
            for node in batch:
                nid = node.get("id")
                if nid:
                    if nid in seen:
                        continue
                    seen.add(nid)
                all_nodes.append(node)
        minutes = {int(float(n.get("contentOffsetSeconds") or 0) // 60) for n in all_nodes}
        return min(len(minutes), total_min)

    with ThreadPoolExecutor(max_workers=12) as pool:
        covered = add(pool.map(run_slice, slices))
        # In the worker's log, so a partly read chat is visible
        print(f"Chat: {len(all_nodes)} messages, in {covered} of {total_min} minutes")

        # Some servers are only answered at round offsets. Find the finest grid that is, and
        # take one page at each point of it.
        if all_nodes and covered < total_min / 2:
            base = int(max(0.0, start_offset_sec) // 600 + 1) * 600
            answered = []
            for step in CHAT_GRID_STEPS:
                count = len(one_page(base + step))
                print(f"Chat probe at {base + step}s: {count} messages")
                if count:
                    answered.append(step)
            if answered:
                step = answered[0]
                first = int(max(0.0, start_offset_sec) // step) * step
                covered = add(pool.map(one_page, range(first, int(total_sec), step)))
                print(f"Chat every {step}s: {len(all_nodes)} messages, in {covered} of {total_min} minutes")

    if not all_nodes:
        raise VodAccessError(
            f"Chat replay not found for VOD {vod_id}. Chat may be disabled or empty."
        )

    all_nodes.sort(key=_offset_of)
    out_path.write_text(json.dumps(all_nodes), encoding="utf-8")
    return out_path


def _find_chat_file(work_dir: Path, vod_id: str) -> Optional[Path]:
    for vod_dir in work_dir.glob(f"*{vod_id}"):
        verbose = vod_dir / "verbose_chat.json"
        if verbose.exists():
            return verbose
        matches = list(vod_dir.glob("*chat*.json"))
        if matches:
            return matches[0]
    direct = list(work_dir.glob(f"*{vod_id}*chat*.json"))
    return direct[0] if direct else None


def ffmpeg_input_timeout_args(stream_url: str) -> list[str]:
    """Return FFmpeg HTTP socket timeout flags for remote URLs."""
    if stream_url.startswith(("http://", "https://")):
        return ["-rw_timeout", "15000000"]
    return []


def extract_hls_segment(
    stream_url: str,
    output_path: Path,
    start_time: float,
    duration: float,
    reencode_low_res: bool = False,
) -> Path:
    """
    Fetch only [start_time, start_time + duration] from an HLS .m3u8 URL or local file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        *ffmpeg_input_timeout_args(stream_url),
        "-ss", f"{max(0.0, start_time):.3f}",
        "-i", stream_url,
        "-t", f"{duration:.3f}",
    ]
    if reencode_low_res:
        cmd.extend([
            "-vf", "scale=-2:360",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-c:a", "aac", "-b:a", "96k",
        ])
    else:
        # Re-encode: a stream copy starts at the keyframe before start_time, which puts
        # captions and trim points seconds out of step with the picture.
        cmd.extend([
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
            "-c:a", "aac", "-b:a", "192k",
        ])

    cmd.append(str(output_path))
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg HLS segment fetch failed: {result.stderr[-500:]}")
    return output_path


def extract_audio_mp3(
    stream_url: str,
    output_path: Path,
    start_time: Optional[float] = None,
    duration: Optional[float] = None,
) -> Path:
    """
    Extract lightweight 16kHz mono MP3 audio (optimal for Groq Whisper Turbo & VAD).
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", *ffmpeg_input_timeout_args(stream_url)]
    if start_time is not None:
        cmd.extend(["-ss", f"{max(0.0, start_time):.3f}"])
    cmd.extend(["-i", stream_url])
    if duration is not None:
        cmd.extend(["-t", f"{duration:.3f}"])
    cmd.extend([
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "libmp3lame",
        "-b:a", "32k",
        str(output_path),
    ])
    timeout_sec = 90 if duration is not None and duration <= 300 else 900
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg audio extraction failed: {result.stderr[-500:]}")
    return output_path


def fetch_channel_emotes(channel_login: str) -> set[str]:
    """
    Fetch public 7TV and BTTV channel emotes for a Twitch login (lowercase names).
    Uses a short 3s timeout and never raises on network or API failure.
    """
    login = (channel_login or "").strip().lower()
    if not login:
        return set()

    emotes: set[str] = set()
    try:
        with httpx.Client(timeout=3.0) as client:
            gql_resp = client.post(
                "https://gql.twitch.tv/gql",
                headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID},
                json={
                    "query": "query ($login: String!) { user(login: $login) { id } }",
                    "variables": {"login": login},
                },
            )
            if gql_resp.status_code != 200:
                return set()
            user_id = ((gql_resp.json().get("data") or {}).get("user") or {}).get("id")
            if not user_id:
                return set()

            try:
                stv_resp = client.get(f"https://7tv.io/v3/users/twitch/{user_id}")
                if stv_resp.status_code == 200:
                    emote_set = (stv_resp.json().get("emote_set") or {}).get("emotes") or []
                    for emote in emote_set:
                        name = (emote.get("name") or "").strip().lower()
                        if name:
                            emotes.add(name)
            except Exception:
                pass

            try:
                bttv_resp = client.get(f"https://api.betterttv.net/3/cached/users/twitch/{user_id}")
                if bttv_resp.status_code == 200:
                    bttv_data = bttv_resp.json() or {}
                    for emote in (bttv_data.get("channelEmotes") or []) + (bttv_data.get("sharedEmotes") or []):
                        code = (emote.get("code") or "").strip().lower()
                        if code:
                            emotes.add(code)
            except Exception:
                pass
    except Exception:
        return set()

    return emotes
