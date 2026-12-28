"""
The clips viewers made of a video. A moment many people watched back is the best sign there is
that it makes a good clip.
"""
import logging

import httpx

from core.ingest import TWITCH_PUBLIC_CLIENT_ID
from core.models import HypeMoment

logger = logging.getLogger(__name__)

# Only the first page can be read (Twitch refuses the next one), so several periods are combined
_PERIODS = ("LAST_DAY", "LAST_WEEK", "LAST_MONTH", "ALL_TIME")
_QUERY = (
    "query($login: String!, $period: ClipsPeriod!) { user(login: $login) { clips(first: 100,"
    " criteria: {period: $period}) { edges { node { slug title viewCount videoOffsetSeconds"
    " durationSeconds video { id } } } } } }"
)
_SAME_MOMENT_SEC = 60.0
# Fewer views than this is usually one person's clip of nothing much
_MIN_VIEWS = 10
# The clip window reaches this far past a moment's peak time less than it does before it
_PEAK_BEFORE_END_SEC = 10.0


def fetch_clips(login: str, vod_id: str) -> list[dict]:
    """The streamer's most watched viewer clips cut from this video. Never raises."""
    found: dict[str, dict] = {}
    for period in _PERIODS:
        try:
            resp = httpx.post(
                "https://gql.twitch.tv/gql",
                headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID},
                json={"query": _QUERY, "variables": {"login": login.strip().lower(), "period": period}},
                timeout=15,
            )
            resp.raise_for_status()
            edges = resp.json()["data"]["user"]["clips"]["edges"]
            for edge in edges:
                node = edge["node"]
                end = node["videoOffsetSeconds"]
                if (node.get("video") or {}).get("id") != vod_id or end is None:
                    continue
                # The offset marks where the clip ends
                found[node["slug"]] = {
                    "at": end - node["durationSeconds"] / 2,
                    "end": float(end),
                    "views": node["viewCount"],
                    "title": node.get("title") or "",
                }
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Could not read viewer clips (%s): %s", period, type(exc).__name__)
    return list(found.values())


def top_moments(clips: list[dict], limit: int = 10) -> list[dict]:
    """Clips of one moment are merged and their views added up; the most watched come first."""
    moments: list[dict] = []
    for clip in sorted(clips, key=lambda c: c["views"], reverse=True):
        for moment in moments:
            if abs(moment["at"] - clip["at"]) <= _SAME_MOMENT_SEC:
                moment["views"] += clip["views"]
                break
        else:
            moments.append(dict(clip))
    return sorted(moments, key=lambda m: m["views"], reverse=True)[:limit]


def viewer_moments(login: str, vod_id: str, start_sec: float, end_sec: float, limit: int = 8) -> list[HypeMoment]:
    """The most watched clipped moments between the two times, in the form the pipeline judges."""
    moments = []
    for m in top_moments(fetch_clips(login, vod_id), limit=100):
        peak = max(0.0, m["end"] - _PEAK_BEFORE_END_SEC)
        if m["views"] < _MIN_VIEWS or not start_sec <= peak <= end_sec:
            continue
        moments.append(
            HypeMoment(
                start_time=max(0.0, peak - 20.0),
                end_time=min(end_sec, peak + 15.0),
                peak_time=peak,
                sentiment_score=0.0,
                chat_velocity=0.0,
                composite_score=1.0,
                clip_views=m["views"],
                clip_title=m["title"][:80],
            )
        )
        if len(moments) == limit:
            break
    return moments
