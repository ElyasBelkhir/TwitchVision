"""
Score the chat-based moment picking against the clips viewers made of the same stream.
Viewer clips are only the measure: the app itself never picks from them.

    python -m evals.viewer_clips --data workdir/eval 2969723826 ...

For each video it downloads (and keeps) the chat and the viewer clips, then reports how many of
the most watched clipped moments fall inside the windows chat alone would pick. No AI calls.
"""
import argparse
import json
import logging
from pathlib import Path

import httpx

from core.config import get_settings
from core.hype import analyze_chat_hype
from core.ingest import TWITCH_PUBLIC_CLIENT_ID, download_chat_only, fetch_channel_emotes
from core.ranker import peak_window

_VIDEO = "query($id: ID!) { video(id: $id) { lengthSeconds owner { login } } }"


logger = logging.getLogger(__name__)

# Only the first page can be read (Twitch refuses the next one), so several periods are combined
_PERIODS = ("LAST_DAY", "LAST_WEEK", "LAST_MONTH", "ALL_TIME")
_QUERY = (
    "query($login: String!, $period: ClipsPeriod!) { user(login: $login) { clips(first: 100,"
    " criteria: {period: $period}) { edges { node { slug title viewCount videoOffsetSeconds"
    " durationSeconds video { id } } } } } }"
)
_SAME_MOMENT_SEC = 60.0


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


def score(windows: list[tuple[float, float]], moments: list[dict]) -> dict:
    hit = [m for m in moments if any(start <= m["at"] <= end for start, end in windows)]
    total = sum(m["views"] for m in moments) or 1
    return {"found": len(hit), "of": len(moments), "views_found": sum(m["views"] for m in hit) / total}


def load(vod_id: str, data: Path) -> dict:
    """Chat path, length, emotes and viewer clips for a video, kept on disk after the first time."""
    meta_path = data / f"{vod_id}_meta.json"
    if meta_path.exists():
        return json.loads(meta_path.read_text())
    resp = httpx.post(
        "https://gql.twitch.tv/gql",
        headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID},
        json={"query": _VIDEO, "variables": {"id": vod_id}},
        timeout=30,
    )
    video = resp.raise_for_status().json()["data"]["video"]
    login, length = video["owner"]["login"], float(video["lengthSeconds"])
    chat = data / f"{vod_id}_chat.json"
    if not chat.exists():
        chat = download_chat_only(vod_id, data, vod_duration=length)
    meta = {
        "login": login,
        "length": length,
        "chat": str(chat),
        "emotes": sorted(fetch_channel_emotes(login)),
        "clips": fetch_clips(login, vod_id),
    }
    meta_path.write_text(json.dumps(meta))
    return meta


def windows_for(meta: dict) -> list[tuple[float, float]]:
    """The stretches the app would show the judge, as the pipeline builds them."""
    _, hype = analyze_chat_hype(Path(meta["chat"]), meta["length"], extra_comedy_emotes=set(meta["emotes"]))
    return [
        peak_window(m.peak_time, meta["length"], "30-60")
        for m in hype[: get_settings().MAX_CANDIDATE_WINDOWS]
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("vods", nargs="+")
    parser.add_argument("--data", type=Path, default=Path("workdir/eval"))
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    for vod_id in args.vods:
        meta = load(vod_id, args.data)
        result = score(windows_for(meta), top_moments(meta["clips"]))
        print(
            f"{meta['login']:14} {vod_id}: {result['found']}/{result['of']} top moments, "
            f"{result['views_found']:.0%} of their views ({len(meta['clips'])} viewer clips)"
        )


if __name__ == "__main__":
    main()
