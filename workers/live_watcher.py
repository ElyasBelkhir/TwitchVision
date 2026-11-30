"""
v2.3 Live Stream Watcher: Twitch EventSub HMAC verification & anonymous IRC hype detector.
"""
import asyncio
import hashlib
import hmac
import inspect
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Optional

import numpy as np
import websockets
from nltk.sentiment.vader import SentimentIntensityAnalyzer

from core.hype import score_twitch_message

logger = logging.getLogger(__name__)

TWITCH_IRC_WS_URL = "wss://irc-ws.chat.twitch.tv:443"
HLS_FLUSH_DELAY_SEC = 45.0
_PRIVMSG_RE = re.compile(r"^:([^!\s]+)![^\s]+ PRIVMSG #[^\s]+ :(.*)$")


def verify_eventsub_signature(
    secret: str,
    message_id: str,
    timestamp: str,
    body: bytes,
    signature_header: str,
) -> bool:
    """Verify Twitch EventSub HMAC-SHA256 signature (`sha256=<hex>`)."""
    if not secret or not message_id or not timestamp or not signature_header:
        return False
    if not signature_header.startswith("sha256="):
        return False

    hmac_message = message_id.encode("utf-8") + timestamp.encode("utf-8") + body
    digest = hmac.new(secret.encode("utf-8"), hmac_message, hashlib.sha256).hexdigest()
    expected = f"sha256={digest}"
    return hmac.compare_digest(expected, signature_header)


@dataclass(slots=True)
class _BufferedMessage:
    ts: float
    username: str
    text: str
    vader: float
    emote_score: float


class LiveChatBuffer:
    """Rolling 30s Twitch IRC chat buffer for real-time hype spike detection."""

    def __init__(self, window_sec: float = 30.0, history_sec: float = 600.0) -> None:
        self.window_sec = window_sec
        self.history_sec = history_sec
        self._sia = SentimentIntensityAnalyzer()
        self._messages: Deque[_BufferedMessage] = deque()
        self._last_trigger_ts: Optional[float] = None

    def add_message(self, username: str, text: str, ts: float) -> None:
        """Score and buffer an incoming IRC chat message."""
        cleaned = text.strip()
        if not cleaned:
            return
        vader, emote_score, _ = score_twitch_message(cleaned, self._sia)
        self._messages.append(
            _BufferedMessage(
                ts=ts,
                username=username.lower(),
                text=cleaned,
                vader=vader,
                emote_score=emote_score,
            )
        )
        self._prune(ts)

    def _prune(self, now: float) -> None:
        cutoff = now - self.history_sec
        while self._messages and self._messages[0].ts < cutoff:
            self._messages.popleft()

    def evaluate_spike(
        self,
        now: float,
        cooldown_sec: float = 600.0,
        min_unique: int = 15,
        min_zscore: float = 4.0,
    ) -> Optional[float]:
        """Evaluate the current 30s window and return peak_time if a hype spike is detected."""
        if self._last_trigger_ts is not None and (now - self._last_trigger_ts) < cooldown_sec:
            return None

        self._prune(now)

        window_start = now - self.window_sec
        window_msgs = [m for m in self._messages if window_start <= m.ts <= now]
        if not window_msgs:
            return None

        unique_chatters = {m.username for m in window_msgs}
        if len(unique_chatters) < min_unique:
            return None

        # Require genuine hype/reaction signal rather than flat chatter
        avg_emote = float(np.mean([m.emote_score for m in window_msgs]))
        avg_pos_vader = float(np.mean([max(m.vader, 0.0) for m in window_msgs]))
        if avg_emote <= 0.0 and avg_pos_vader <= 0.05:
            return None

        # Compute rolling 30s window counts over the history span for baseline median/MAD
        num_windows = max(1, int(self.history_sec // self.window_sec))
        counts = np.zeros(num_windows, dtype=float)
        history_start = now - num_windows * self.window_sec
        for m in self._messages:
            if m.ts < history_start or m.ts > now:
                continue
            idx = min(num_windows - 1, max(0, int((m.ts - history_start) // self.window_sec)))
            counts[idx] += 1.0

        current_rate = float(len(window_msgs)) / self.window_sec
        median_count = float(np.median(counts))
        mad = float(np.median(np.abs(counts - median_count))) or 1.0
        zscore = (float(len(window_msgs)) - median_count) / (1.4826 * mad)

        # Boost effective z-score slightly by emote density so reaction bursts trigger reliably
        effective_zscore = zscore * (1.0 + 0.25 * avg_emote)
        if effective_zscore < min_zscore or current_rate <= 0.0:
            return None

        # Locate the 5s sub-bucket with the highest weighted hype inside the 30s window
        sub_bucket_sec = 5.0
        sub_count = max(1, int(self.window_sec // sub_bucket_sec))
        sub_scores = np.zeros(sub_count, dtype=float)
        for m in window_msgs:
            s_idx = min(sub_count - 1, max(0, int((m.ts - window_start) // sub_bucket_sec)))
            sub_scores[s_idx] += 1.0 + m.emote_score

        peak_idx = int(np.argmax(sub_scores))
        peak_time = window_start + peak_idx * sub_bucket_sec + (sub_bucket_sec / 2.0)

        self._last_trigger_ts = now
        return peak_time


async def _invoke_on_spike_after_delay(
    channel: str,
    peak_time: float,
    on_spike: Callable[[str, float], Any],
    stop_event: asyncio.Event,
    delay_sec: float = HLS_FLUSH_DELAY_SEC,
) -> None:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=delay_sec)
        return
    except asyncio.TimeoutError:
        pass

    if stop_event.is_set():
        return

    try:
        result = on_spike(channel, peak_time)
        if inspect.isawaitable(result):
            await result
    except Exception as exc:
        logger.warning("on_spike callback failed for #%s: %s", channel, exc)


async def watch_channel_irc(
    channel: str,
    on_spike: Callable[[str, float], Any],
    stop_event: asyncio.Event,
) -> None:
    """Connect anonymously to Twitch IRC WebSocket and watch a channel for hype spikes."""
    clean_channel = channel.lstrip("#").lower()
    buffer = LiveChatBuffer()
    pending_tasks: set[asyncio.Task[Any]] = set()

    try:
        while not stop_event.is_set():
            try:
                async with websockets.connect(TWITCH_IRC_WS_URL) as ws:
                    await ws.send("NICK justinfan12345\r\n")
                    await ws.send(f"JOIN #{clean_channel}\r\n")

                    while not stop_event.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue

                        if isinstance(raw, bytes):
                            raw = raw.decode("utf-8", errors="replace")

                        for line in raw.splitlines():
                            if line.startswith("PING"):
                                pong = line.replace("PING", "PONG", 1)
                                await ws.send(f"{pong}\r\n")
                                continue

                            match = _PRIVMSG_RE.match(line)
                            if not match:
                                continue

                            username, text = match.groups()
                            now = time.time()
                            buffer.add_message(username, text, now)
                            peak_time = buffer.evaluate_spike(now)
                            if peak_time is not None:
                                task = asyncio.create_task(
                                    _invoke_on_spike_after_delay(
                                        clean_channel, peak_time, on_spike, stop_event
                                    )
                                )
                                pending_tasks.add(task)
                                task.add_done_callback(pending_tasks.discard)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if stop_event.is_set():
                    break
                logger.warning("IRC watcher error for #%s: %s", clean_channel, exc)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass
    finally:
        for task in list(pending_tasks):
            task.cancel()
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)
