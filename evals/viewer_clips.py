"""
Score the moment picking against the clips viewers made of the same stream.

    python -m evals.viewer_clips --data /tmp/evaldata 2969723826 ...

For each video it downloads (and keeps) the chat and the viewer clips, then reports how many of
the most watched clipped moments fall inside the windows the app would judge. No AI calls.
"""
import argparse
import json
from pathlib import Path

import httpx

from core.config import get_settings
from core.hype import analyze_chat_hype
from core.ingest import TWITCH_PUBLIC_CLIENT_ID, download_chat_only, fetch_channel_emotes
from core.ranker import peak_window

_GQL = "https://gql.twitch.tv/gql"
# Only the first page can be read (Twitch refuses the next one), so two periods are combined
_CLIPS = (
    "query($login: String!, $period: ClipsPeriod!) { user(login: $login) { clips(first: 100,"
    " criteria: {period: $period}) { edges { node { slug viewCount videoOffsetSeconds durationSeconds"
    " video { id } } } } } }"
)
_PERIODS = ("LAST_DAY", "LAST_WEEK", "LAST_MONTH")
_VIDEO = "query($id: ID!) { video(id: $id) { lengthSeconds owner { login } } }"
TOP_MOMENTS = 10
SAME_MOMENT_SEC = 60


def _gql(query: str, variables: dict) -> dict:
    resp = httpx.post(
        _GQL, headers={"Client-ID": TWITCH_PUBLIC_CLIENT_ID}, json={"query": query, "variables": variables}, timeout=30
    )
    resp.raise_for_status()
    return resp.json()["data"]


def fetch_clips(login: str, vod_id: str) -> list[dict]:
    """The streamer's most watched viewer clips that were cut from this video."""
    found: dict[str, dict] = {}
    for period in _PERIODS:
        for edge in _gql(_CLIPS, {"login": login, "period": period})["user"]["clips"]["edges"]:
            node = edge["node"]
            if (node.get("video") or {}).get("id") == vod_id and node["videoOffsetSeconds"] is not None:
                found[node["slug"]] = {
                    # the offset marks where the clip ends, so its middle is half a length earlier
                    "at": node["videoOffsetSeconds"] - node["durationSeconds"] / 2, "views": node["viewCount"]
                }
    return list(found.values())


def top_moments(clips: list[dict], limit: int = TOP_MOMENTS) -> list[dict]:
    """Clips of one moment are merged and their views added up; the most watched come first."""
    moments: list[dict] = []
    for clip in sorted(clips, key=lambda c: c["views"], reverse=True):
        for moment in moments:
            if abs(moment["at"] - clip["at"]) <= SAME_MOMENT_SEC:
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
    video = _gql(_VIDEO, {"id": vod_id})["video"]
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
