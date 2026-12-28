"""
VOD Preview & Credit Estimator Router (0-credit free chat hype scan).
"""
import asyncio
import json
import logging
import re
import subprocess
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import List

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.db import get_db
from api.models_db import User, VodCache
from api.routers.auth import get_current_user
from api.services.chat import MAX_UPLOAD_BYTES, chat_key, pack, parse_upload
from api.services.credits import estimate_job_credits
from api.services.storage import R2Storage
from core.hype import analyze_chat_hype, detect_youtube_heatmap_moments
from core.ingest import (
    TWITCH_PUBLIC_CLIENT_ID,
    VodAccessError,
    download_chat_only,
    extract_vod_id,
    fetch_vod_metadata,
    fetch_youtube_heatmap,
    is_youtube_url,
)
from core.models import AIMode, HypeMoment, ScanMode

router = APIRouter(prefix="/v1/vods", tags=["vods"])
logger = logging.getLogger(__name__)

FEATURED_CHANNELS: dict[str, str] = {
    "tarik": "gaming",
    "caedrel": "gaming",
    "shroud": "gaming",
    "aceu": "gaming",
    "clix": "gaming",
    "summit1g": "gaming",
    "jasontheween": "irl",
    "stableronaldo": "irl",
    "kaicenat": "irl",
    "xqc": "irl",
    "nmplol": "irl",
    "caseoh_": "irl",
    "theyard": "podcast",
    "trashtaste": "podcast",
    "fearand": "podcast",
    "hasanabi": "podcast",
}
_CHANNELS_CACHE: dict = {"ts": 0.0, "data": []}
_SEARCH_CACHE: dict[str, dict] = {}


@router.get("/channels")
async def list_top_channels():
    """Return featured Twitch channels with live status, category & latest archive VOD (cached 60s)."""
    now = time.time()
    if _CHANNELS_CACHE["data"] and now - _CHANNELS_CACHE["ts"] < 60.0:
        return _CHANNELS_CACHE["data"]

    query = """
    query($login: String!) {
      user(login: $login) {
        login
        displayName
        profileImageURL(width: 70)
        stream { id viewersCount title }
        videos(first: 1, type: ARCHIVE) {
          edges { node { id title lengthSeconds } }
        }
      }
    }
    """
    payload = [
        {"query": query, "variables": {"login": ch}} for ch in FEATURED_CHANNELS
    ]
    results = []
    try:
        async with httpx.AsyncClient(
            timeout=8.0, headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID}
        ) as client:
            resp = await client.post("https://gql.twitch.tv/gql", json=payload)
            if resp.status_code == 200:
                for item in resp.json():
                    user = ((item.get("data") or {}).get("user")) or None
                    if not user:
                        continue
                    stream = user.get("stream")
                    edges = ((user.get("videos") or {}).get("edges")) or []
                    vod = edges[0]["node"] if edges else None
                    if not stream and not vod:
                        continue
                    login = user["login"]
                    results.append(
                        {
                            "login": login,
                            "display_name": user.get("displayName") or login,
                            "avatar_url": user.get("profileImageURL") or "",
                            "category": FEATURED_CHANNELS.get(login.lower(), "irl"),
                            "is_live": bool(stream),
                            "viewer_count": (stream or {}).get("viewersCount") or 0,
                            "latest_vod_id": str(vod["id"]) if vod else None,
                            "latest_vod_title": (
                                (stream or {}).get("title")
                                or (vod or {}).get("title")
                                or ""
                            ),
                            "latest_vod_duration": float((vod or {}).get("lengthSeconds") or 0),
                        }
                    )
    except Exception:
        pass

    results.sort(key=lambda c: (1 if c["is_live"] else 0, c["viewer_count"]), reverse=True)
    if results:
        _CHANNELS_CACHE["ts"] = now
        _CHANNELS_CACHE["data"] = results
    return results


_LOGIN_RE = re.compile(r"[A-Za-z0-9_]{3,25}")

_SUGGEST_GQL = """
query($q: String!, $compact: String!) {
  searchUsers(userQuery: $q, first: 6) { edges { node { login } } }
  searchSuggestions(queryFragment: $q) { edges { node { text } } }
  joined: searchSuggestions(queryFragment: $compact) { edges { node { text } } }
}
"""

_CHANNELS_BY_LOGIN_GQL = """
query($logins: [String!]) {
  users(logins: $logins) {
    login
    displayName
    profileImageURL(width: 70)
    followers { totalCount }
    stream { id viewersCount title game { name } }
    videos(first: 5, type: ARCHIVE) {
      edges { node { id title lengthSeconds createdAt } }
    }
  }
}
"""


def _direct_hits(data: dict) -> set[str]:
    edges = (data.get("searchUsers") or {}).get("edges") or []
    return {(((e or {}).get("node") or {}).get("login") or "").lower() for e in edges}


def _channel_logins(data: dict, compact: str) -> list[str]:
    """Logins worth looking up: exact guess, Twitch's user search, then its type-ahead."""
    found: list[str] = [compact] if _LOGIN_RE.fullmatch(compact) else []
    for edge in (data.get("searchUsers") or {}).get("edges") or []:
        found.append(((edge or {}).get("node") or {}).get("login") or "")
    for key in ("searchSuggestions", "joined"):
        for edge in (data.get(key) or {}).get("edges") or []:
            found.append(((edge or {}).get("node") or {}).get("text") or "")
    return list(dict.fromkeys(x.lower() for x in found if _LOGIN_RE.fullmatch(x)))[:20]


def _match_tier(login: str, compact: str) -> int:
    name = login.lower().replace("_", "")
    wanted = compact.replace("_", "")
    if name == wanted:
        return 2
    if name.startswith(wanted) or SequenceMatcher(None, name, wanted).ratio() >= 0.75:
        return 1
    return 0


@router.get("/search")
async def search_channels(q: str):
    """Find a Twitch streamer by name (partial or slightly misspelled) with recent VODs (cached 60s)."""
    query_str = (q or "").strip().lower().lstrip("@")
    if len(query_str) < 2:
        return []

    now = time.time()
    cached = _SEARCH_CACHE.get(query_str)
    if cached and now - cached["ts"] < 60.0:
        return cached["data"]

    compact = re.sub(r"[^a-z0-9_]", "", query_str)
    first_word = re.sub(r"[^a-z0-9_]", "", query_str.split()[0])
    ranked: list[tuple[int, int, dict]] = []
    try:
        async with httpx.AsyncClient(
            timeout=8.0, headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID}
        ) as client:
            resp = await client.post(
                "https://gql.twitch.tv/gql",
                json={"query": _SUGGEST_GQL, "variables": {"q": query_str, "compact": compact or query_str}},
            )
            data = (resp.json().get("data") or {}) if resp.status_code == 200 else {}
            direct = _direct_hits(data)
            logins = _channel_logins(data, compact) if data else []
            # "tarik valorant": the first word is usually the streamer
            if first_word != compact and _LOGIN_RE.fullmatch(first_word):
                logins = [*logins, first_word]
            users = []
            if logins:
                resp = await client.post(
                    "https://gql.twitch.tv/gql",
                    json={"query": _CHANNELS_BY_LOGIN_GQL, "variables": {"logins": logins}},
                )
                if resp.status_code == 200:
                    users = (resp.json().get("data") or {}).get("users") or []

            for node in users:
                login = (node or {}).get("login")
                if not login:
                    continue
                stream = node.get("stream")
                vod_edges = ((node.get("videos") or {}).get("edges")) or []
                recent_vods = [
                    {
                        "id": str(v["node"]["id"]),
                        "title": v["node"].get("title") or f"VOD {v['node']['id']}",
                        "duration_seconds": float(v["node"].get("lengthSeconds") or 0),
                        "created_at": v["node"].get("createdAt") or "",
                    }
                    for v in vod_edges
                    if (v or {}).get("node") and v["node"].get("id")
                ]
                if not stream and not recent_vods:
                    continue
                followers = (node.get("followers") or {}).get("totalCount") or 0
                tier = _match_tier(login, compact)
                if not tier and first_word != compact and _match_tier(login, first_word) == 2:
                    tier = 1
                # Twitch pads suggestions with popular channels that have nothing to do with the query
                if not tier and login.lower() not in direct:
                    continue
                ranked.append(
                    (
                        tier,
                        followers,
                        {
                            "login": login,
                            "display_name": node.get("displayName") or login,
                            "avatar_url": node.get("profileImageURL") or "",
                            "is_live": bool(stream),
                            "viewer_count": (stream or {}).get("viewersCount") or 0,
                            "stream_title": (stream or {}).get("title") or "",
                            "game_name": ((stream or {}).get("game") or {}).get("name") or "",
                            "recent_vods": recent_vods,
                        },
                    )
                )
    except Exception:
        logger.warning("Channel search failed", exc_info=True)

    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    results = [r[2] for r in ranked[:6]]
    if results:
        _SEARCH_CACHE[query_str] = {"ts": now, "data": results}
    return results


_YT_SEARCH_CACHE: dict[str, dict] = {}

FEATURED_YOUTUBE_SHOWS = [
    {
        "id": "yt_show_yard",
        "channel": "The Yard",
        "category": "podcast",
        "query": "The Yard Podcast full episode",
        "avatar_url": "",
        "description": "Comedy & creator podcast",
    },
    {
        "id": "yt_show_trashtaste",
        "channel": "Trash Taste",
        "category": "podcast",
        "query": "Trash Taste Podcast full episode",
        "avatar_url": "",
        "description": "Anime, Japan & creator stories",
    },
    {
        "id": "yt_show_theo",
        "channel": "Theo Von",
        "category": "podcast",
        "query": "This Past Weekend Theo Von",
        "avatar_url": "",
        "description": "Longform comedy interviews",
    },
    {
        "id": "yt_show_killtony",
        "channel": "Kill Tony",
        "category": "podcast",
        "query": "KILL TONY full episode",
        "avatar_url": "",
        "description": "Live standup & roast moments",
    },
    {
        "id": "yt_show_jre",
        "channel": "PowerfulJRE",
        "category": "podcast",
        "query": "Joe Rogan Experience full episode",
        "avatar_url": "",
        "description": "Deep-dive longform interviews",
    },
    {
        "id": "yt_show_diary",
        "channel": "Diary Of A CEO",
        "category": "podcast",
        "query": "The Diary Of A CEO full episode",
        "avatar_url": "",
        "description": "Founder & creator conversations",
    },
]


@router.get("/youtube/featured")
async def list_featured_youtube():
    """Return curated YouTube podcast & longform shows."""
    return FEATURED_YOUTUBE_SHOWS


@router.get("/youtube/search")
async def search_youtube_videos(q: str):
    """Search YouTube videos/podcasts via yt-dlp ytsearch6 (cached 120s)."""
    query_str = (q or "").strip()
    if len(query_str) < 2:
        return []

    key = query_str.lower()
    now = time.time()
    cached = _YT_SEARCH_CACHE.get(key)
    if cached and now - cached["ts"] < 120.0:
        return cached["data"]

    def _run_yt_search() -> list[dict]:
        cmd = [
            "yt-dlp",
            "--flat-playlist",
            "--dump-single-json",
            "--no-warnings",
            f"ytsearch6:{query_str}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout)
        entries = data.get("entries") or []
        out: list[dict] = []
        for entry in entries:
            if not entry:
                continue
            vid_id = entry.get("id")
            if not vid_id:
                continue
            thumbs = entry.get("thumbnails") or []
            thumb_url = (thumbs[-1].get("url") if thumbs else None) or entry.get("thumbnail") or ""
            out.append(
                {
                    "id": str(vid_id),
                    "title": entry.get("title") or f"YouTube Video {vid_id}",
                    "channel": entry.get("channel") or entry.get("uploader") or "YouTube",
                    "duration_seconds": float(entry.get("duration") or 0),
                    "url": entry.get("url")
                    if str(entry.get("url", "")).startswith("http")
                    else f"https://www.youtube.com/watch?v={vid_id}",
                    "thumbnail": thumb_url,
                }
            )
        return out

    try:
        results = await asyncio.to_thread(_run_yt_search)
    except Exception:
        results = []

    if results:
        _YT_SEARCH_CACHE[key] = {"ts": now, "data": results}
    return results


class PreviewRequest(BaseModel):
    vod_url: str
    scan_mode: ScanMode = ScanMode.PRESET_HYPE
    ai_mode: AIMode = AIMode.STANDARD
    max_clips: int = Field(default=3, ge=1, le=10)
    lookback_minutes: int | None = Field(default=None, ge=5, le=180)


class PreviewResponse(BaseModel):
    vod_id: str
    title: str
    channel: str
    duration_seconds: float
    is_live: bool = False
    has_cached_transcript: bool
    estimated_credits: int
    hype_moments: List[HypeMoment]


@router.post("/preview", response_model=PreviewResponse)
async def preview_vod(
    body: PreviewRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Free chat-only hype scan + upfront credit cost estimate before spending credits.
    """
    try:
        vod_id = extract_vod_id(body.vod_url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    res = await db.execute(select(VodCache).where(VodCache.vod_id == vod_id))
    cached = res.scalar_one_or_none()

    if cached and cached.hype_summary_json is not None:
        moments = [HypeMoment(**m) for m in cached.hype_summary_json]
        est = estimate_job_credits(
            duration_seconds=cached.duration_seconds,
            scan_mode=body.scan_mode,
            ai_mode=body.ai_mode,
            max_clips=body.max_clips,
            has_cached_transcript=bool(cached.transcript_r2_key),
        )
        return PreviewResponse(
            vod_id=vod_id,
            title=cached.title,
            channel=cached.channel,
            duration_seconds=cached.duration_seconds,
            has_cached_transcript=bool(cached.transcript_r2_key),
            estimated_credits=est,
            hype_moments=moments[:20],
        )

    try:
        meta = fetch_vod_metadata(body.vod_url)
        if is_youtube_url(body.vod_url) or meta.vod_id.startswith("yt_"):
            heatmap = fetch_youtube_heatmap(meta.url)
            moments = detect_youtube_heatmap_moments(heatmap, meta.duration_seconds)
            effective_lookback = None
        else:
            effective_lookback = body.lookback_minutes or (30 if meta.is_live else None)
            start_offset = (
                max(0.0, meta.duration_seconds - effective_lookback * 60.0)
                if effective_lookback and meta.duration_seconds > 0
                else 0.0
            )
            with tempfile.TemporaryDirectory(prefix="tv_prev_") as tmp:
                chat_path = download_chat_only(
                    vod_id,
                    Path(tmp),
                    vod_duration=meta.duration_seconds,
                    start_offset_sec=start_offset,
                )
                _, moments = analyze_chat_hype(chat_path, meta.duration_seconds)
                if start_offset > 0:
                    moments = [m for m in moments if m.peak_time >= start_offset]
    except VodAccessError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to inspect VOD: {e}") from e

    top_moments = moments[:20]
    if not meta.is_live:
        cache_row = VodCache(
            vod_id=vod_id,
            title=meta.title,
            channel=meta.channel,
            duration_seconds=meta.duration_seconds,
            hype_summary_json=[m.model_dump() for m in top_moments],
        )
        await db.merge(cache_row)
        await db.commit()

    est_duration = (
        min(meta.duration_seconds, effective_lookback * 60.0)
        if effective_lookback
        else meta.duration_seconds
    )
    est = estimate_job_credits(
        duration_seconds=est_duration,
        scan_mode=body.scan_mode,
        ai_mode=body.ai_mode,
        max_clips=body.max_clips,
        has_cached_transcript=False,
    )
    return PreviewResponse(
        vod_id=vod_id,
        title=meta.title,
        channel=meta.channel,
        duration_seconds=meta.duration_seconds,
        is_live=meta.is_live,
        has_cached_transcript=False,
        estimated_credits=est,
        hype_moments=top_moments,
    )


@router.put("/{video_id}/chat", status_code=204)
async def upload_chat(video_id: str, request: Request, user: User = Depends(get_current_user)):
    """Take the chat replay the visitor's browser read, for their next run on this video."""
    if not video_id.isdigit():
        raise HTTPException(status_code=400, detail="Not a Twitch video")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Chat is too large")
    try:
        await asyncio.to_thread(parse_upload, bytes(body))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    await asyncio.to_thread(
        R2Storage().upload_bytes, pack(video_id, bytes(body)), chat_key(user.id), "application/octet-stream"
    )
