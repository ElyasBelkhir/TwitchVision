"""Unit tests for Twitch-native hype detection."""
import json
from pathlib import Path

from core.hype import analyze_chat_hype, detect_hype_moments, score_twitch_message
from core.models import ChatMessage
from nltk.sentiment.vader import SentimentIntensityAnalyzer


def test_twitch_emote_scoring():
    sia = SentimentIntensityAnalyzer()
    _, emote_score, matched = score_twitch_message("OMEGALUL KEKW NOOOOO???", sia)
    assert emote_score >= 0.8
    assert "OMEGALUL" in matched
    assert "KEKW" in matched


def test_detect_hype_moments_zscore_and_lag_offset():
    messages = []
    # Quiet baseline: 1 msg every 5s from 0s to 300s
    for t in range(0, 300, 5):
        messages.append(ChatMessage(timestamp=float(t), username=f"user_{t}", text="hello"))

    # Massive hype spike at t=150s..165s with 30 unique chatters
    for i in range(30):
        messages.append(
            ChatMessage(
                timestamp=150.0 + (i % 15),
                username=f"chatter_{i}",
                text="KEKW OMEGALUL ICANT",
                sentiment=0.0,
                emote_score=0.95,
            )
        )

    moments = detect_hype_moments(messages, vod_duration=300.0)
    assert len(moments) >= 1
    top = moments[0]
    assert 145.0 <= top.peak_time <= 170.0
    # Reaction-lag lookback should start ~20s before peak
    assert top.start_time < 145.0
    assert top.end_time > 160.0
    assert "KEKW" in top.top_emotes or "OMEGALUL" in top.top_emotes


def test_analyze_chat_hype_from_json(tmp_path: Path):
    chat_file = tmp_path / "verbose_chat.json"
    entries = []
    for t in range(0, 120, 4):
        entries.append({
            "contentOffsetSeconds": t,
            "commenter": {"displayName": f"base_{t}"},
            "message": {"fragments": [{"text": "chill stream"}]},
        })
    for i in range(25):
        entries.append({
            "contentOffsetSeconds": 60 + (i % 10),
            "commenter": {"displayName": f"hyped_{i}"},
            "message": {"fragments": [{"text": "PogU KEKW"}]},
        })
    chat_file.write_text(json.dumps(entries), encoding="utf-8")

    msgs, moments = analyze_chat_hype(chat_file, vod_duration=120.0)
    assert len(msgs) == len(entries)
    assert len(moments) >= 1
