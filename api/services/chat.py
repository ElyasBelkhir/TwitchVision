"""
Chat replay read by the visitor's browser. Twitch gives the clipping server only a small part
of a chat, so the browser reads it and uploads it before starting a run.
"""
import gzip
import io
import json
import zlib
from typing import Optional

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_JSON_BYTES = 80 * 1024 * 1024


def chat_key(user_id: str) -> str:
    # One file per visitor, replaced each run, so uploads can't pile up
    return f"chat/{user_id}/latest.json.gz"


def parse_upload(body: bytes) -> list[dict]:
    """The uploaded messages in the form the chat analysis reads. Raises ValueError if malformed."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as f:
            raw = f.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES:
            raise ValueError("Chat is too large")
        lines = json.loads(raw)["messages"]
        return [
            {
                "contentOffsetSeconds": float(at),
                "commenter": {"displayName": str(user)},
                "message": {"fragments": [{"text": str(text)}]},
            }
            for at, user, text in lines
        ]
    except (OSError, EOFError, zlib.error, KeyError, TypeError) as exc:
        raise ValueError("Chat could not be read") from exc


def pack(video_id: str, body: bytes) -> bytes:
    """The stored form: the upload together with the video it belongs to."""
    return video_id.encode() + b"\n" + body


def unpack(stored: bytes, video_id: str) -> Optional[list[dict]]:
    """The messages, if the stored chat is this video's."""
    owner, _, body = stored.partition(b"\n")
    return parse_upload(body) if owner == video_id.encode() else None
