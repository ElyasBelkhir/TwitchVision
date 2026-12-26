"""
Discord webhook notification helpers for TwitchVision clips.
"""
import logging
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)


async def send_discord_clip_webhook(
    webhook_url: str,
    hook_caption: str,
    score: float,
    proof: str,
    video_url: str,
    thumbnail_url: Optional[str] = None,
    channel: str = "",
) -> bool:
    """POST a Discord embed for a generated clip. Returns True on 2xx, False on failure."""
    if not webhook_url:
        return False

    title = hook_caption or (f"New Clip from {channel}" if channel else "New TwitchVision Clip")
    fields: list[dict[str, Any]] = [
        {"name": "Score", "value": f"{round(score * 10)}/100", "inline": True},
        {"name": "Video", "value": f"[Watch Clip]({video_url})", "inline": True},
    ]
    if channel:
        fields.append({"name": "Channel", "value": channel, "inline": True})

    embed: dict[str, Any] = {
        "title": title,
        "description": proof,
        "url": video_url,
        "color": 0x9146FF,
        "fields": fields,
    }
    if thumbnail_url:
        embed["thumbnail"] = {"url": thumbnail_url}

    payload = {"embeds": [embed]}

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(webhook_url, json=payload)
        if 200 <= resp.status_code < 300:
            return True
        logger.warning("Discord webhook returned non-2xx status: %s", resp.status_code)
        return False
    except Exception as exc:
        logger.warning("Failed to send Discord webhook: %s", exc)
        return False
