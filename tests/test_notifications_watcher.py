"""Unit tests for Discord notifications and v2.3 Twitch EventSub/IRC live watcher."""
import hashlib
import hmac
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from api.services.notifications import send_discord_clip_webhook
from workers.live_watcher import LiveChatBuffer, verify_eventsub_signature


def test_verify_eventsub_signature_valid_and_invalid():
    secret = "super-secret-eventsub-key"
    message_id = "msg-12345"
    timestamp = "2026-11-30T05:00:00Z"
    body = b'{"subscription":{"type":"stream.online"},"event":{"broadcaster_user_login":"xqc"}}'

    hmac_payload = message_id.encode("utf-8") + timestamp.encode("utf-8") + body
    valid_sig = "sha256=" + hmac.new(secret.encode("utf-8"), hmac_payload, hashlib.sha256).hexdigest()

    assert verify_eventsub_signature(secret, message_id, timestamp, body, valid_sig) is True
    assert verify_eventsub_signature(secret, message_id, timestamp, body, "sha256=deadbeef") is False
    assert verify_eventsub_signature("wrong-secret", message_id, timestamp, body, valid_sig) is False
    assert verify_eventsub_signature(secret, message_id, timestamp, b"tampered", valid_sig) is False
    assert verify_eventsub_signature(secret, message_id, timestamp, body, "invalid-prefix") is False


def test_live_chat_buffer_triggers_on_20_unique_hyped_chatters_and_respects_cooldown():
    buf = LiveChatBuffer()
    base_ts = 1000.0

    # Single chatter spamming 20 times should not trigger (unique < 15)
    for i in range(20):
        buf.add_message("bot_spammer", "KEKW OMEGALUL", ts=base_ts + i * 0.2)
    assert buf.evaluate_spike(now=base_ts + 5.0) is None

    # 20 unique hyped chatters within 30s should trigger
    spike_base = 2000.0
    for i in range(20):
        buf.add_message(f"chatter_{i}", "KEKW OMEGALUL PogU", ts=spike_base + i * 0.5)

    peak_time = buf.evaluate_spike(now=spike_base + 12.0)
    assert peak_time is not None
    assert spike_base - 30.0 <= peak_time <= spike_base + 12.0

    # Within 10-minute (600s) cooldown: another 20 unique hyped chatters must NOT trigger
    cooldown_ts = spike_base + 300.0
    for i in range(20):
        buf.add_message(f"late_chatter_{i}", "LULW ICANT", ts=cooldown_ts + i * 0.5)
    assert buf.evaluate_spike(now=cooldown_ts + 12.0, cooldown_sec=600.0) is None

    # After 10-minute cooldown expires: triggers again
    after_cooldown_ts = spike_base + 620.0
    for i in range(20):
        buf.add_message(f"new_chatter_{i}", "OMEGALUL KEKW", ts=after_cooldown_ts + i * 0.5)
    assert buf.evaluate_spike(now=after_cooldown_ts + 12.0, cooldown_sec=600.0) is not None


@pytest.mark.asyncio
async def test_send_discord_clip_webhook_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 204

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("api.services.notifications.httpx.AsyncClient", return_value=mock_client) as client_cls:
        ok = await send_discord_clip_webhook(
            webhook_url="https://discord.com/api/webhooks/123/abc",
            hook_caption="INSANE CLUTCH",
            score=9.4,
            proof="Chat exploded with 45 KEKW/PogU messages",
            video_url="https://cdn.example.com/clip.mp4",
            thumbnail_url="https://cdn.example.com/thumb.jpg",
            channel="shroud",
        )

    assert ok is True
    client_cls.assert_called_once_with(timeout=10.0)
    mock_client.post.assert_awaited_once()
    call_args = mock_client.post.call_args
    assert call_args.args[0] == "https://discord.com/api/webhooks/123/abc"
    embed = call_args.kwargs["json"]["embeds"][0]
    assert embed["title"] == "INSANE CLUTCH"
    assert embed["description"] == "Chat exploded with 45 KEKW/PogU messages"
    assert embed["url"] == "https://cdn.example.com/clip.mp4"
    assert embed["thumbnail"] == {"url": "https://cdn.example.com/thumb.jpg"}
    assert any(f["name"] == "Viral Score" and f["value"] == "9.4" for f in embed["fields"])


@pytest.mark.asyncio
async def test_send_discord_clip_webhook_failures_return_false():
    # Non-2xx response
    mock_resp = MagicMock()
    mock_resp.status_code = 500
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("api.services.notifications.httpx.AsyncClient", return_value=mock_client):
        ok = await send_discord_clip_webhook(
            webhook_url="https://discord.com/api/webhooks/123/abc",
            hook_caption="Clip",
            score=7.0,
            proof="Proof",
            video_url="https://cdn.example.com/clip.mp4",
        )
    assert ok is False

    # Network exception never crashes caller
    err_client = AsyncMock()
    err_client.post = AsyncMock(side_effect=httpx.ConnectError("network down"))
    err_client.__aenter__ = AsyncMock(return_value=err_client)
    err_client.__aexit__ = AsyncMock(return_value=False)

    with patch("api.services.notifications.httpx.AsyncClient", return_value=err_client):
        ok = await send_discord_clip_webhook(
            webhook_url="https://discord.com/api/webhooks/123/abc",
            hook_caption="Clip",
            score=7.0,
            proof="Proof",
            video_url="https://cdn.example.com/clip.mp4",
        )
    assert ok is False
