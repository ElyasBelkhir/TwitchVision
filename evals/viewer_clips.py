"""
Score the chat-based moment picking against the clips viewers made of the same stream.

    python -m evals.viewer_clips --data workdir/eval 2969723826 ...

For each video it downloads (and keeps) the chat and the viewer clips, then reports how many of
the most watched clipped moments fall inside the windows chat alone would pick. No AI calls.
"""
import argparse
import json
from pathlib import Path

import httpx

from core.config import get_settings
from core.hype import analyze_chat_hype
from core.ingest import TWITCH_PUBLIC_CLIENT_ID, download_chat_only, fetch_channel_emotes
from core.ranker import peak_window
from core.viewer_clips import fetch_clips, top_moments

_VIDEO = "query($id: ID!) { video(id: $id) { lengthSeconds owner { login } } }"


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
