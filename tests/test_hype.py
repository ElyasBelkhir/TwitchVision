"""Unit tests for Twitch-native hype detection."""
import json
from pathlib import Path

from nltk.sentiment.vader import SentimentIntensityAnalyzer

from core import hype
from core.hype import (
    analyze_audio_energy,
    analyze_chat_hype,
    detect_hype_moments,
    score_twitch_message,
)
from core.ingest import fetch_channel_emotes
from core.models import ChatMessage


def test_twitch_emote_scoring():
    sia = SentimentIntensityAnalyzer()
    _, emote_score, matched = score_twitch_message("OMEGALUL KEKW NOOOOO???", sia)
    assert emote_score >= 0.8
    assert "OMEGALUL" in matched
    assert "KEKW" in matched


def test_modern_slang_and_emoji_scoring():
    sia = SentimentIntensityAnalyzer()
    _, lo_score, lo_matched = score_twitch_message("LOOOOL LO 😭😭", sia)
    assert lo_score >= 0.8
    assert "LO" in lo_matched

    _, skull_score, _ = score_twitch_message("NAHHH 💀💀", sia)
    assert skull_score >= 0.7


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


def test_min_spacing_nms_filtering():
    messages = []
    for t in range(0, 700, 5):
        messages.append(ChatMessage(timestamp=float(t), username=f"base_{t}", text="chill"))

    # Strong peak at t=150s
    for i in range(40):
        messages.append(
            ChatMessage(
                timestamp=150.0 + (i % 10),
                username=f"strong_{i}",
                text="KEKW OMEGALUL",
                emote_score=0.95,
            )
        )

    # Weaker peak at t=210s (60s later: outside overlap merge window, inside 180s NMS window)
    for i in range(20):
        messages.append(
            ChatMessage(
                timestamp=210.0 + (i % 10),
                username=f"weak_{i}",
                text="wow nice",
                emote_score=0.2,
            )
        )

    # Another peak at t=450s (>= 180s away from t=150s)
    for i in range(25):
        messages.append(
            ChatMessage(
                timestamp=450.0 + (i % 10),
                username=f"far_{i}",
                text="KEKW LULW",
                emote_score=0.85,
            )
        )

    nms_moments = detect_hype_moments(messages, vod_duration=700.0, min_spacing_sec=180.0)
    assert len(nms_moments) == 2
    assert 145.0 <= nms_moments[0].peak_time <= 165.0
    assert 445.0 <= nms_moments[1].peak_time <= 465.0
    assert abs(nms_moments[0].peak_time - nms_moments[1].peak_time) >= 180.0

    # Disabling NMS returns all 3 peaks
    unfiltered = detect_hype_moments(messages, vod_duration=700.0, min_spacing_sec=0.0)
    assert len(unfiltered) == 3

    # Short VOD (< 600s) skips NMS even when min_spacing_sec=180
    short_msgs = [m for m in messages if m.timestamp < 400.0]
    short_moments = detect_hype_moments(short_msgs, vod_duration=400.0, min_spacing_sec=180.0)
    assert len(short_moments) == 2


def test_min_spacing_nms_30s_apart():
    messages = []
    for t in range(0, 700, 5):
        messages.append(ChatMessage(timestamp=float(t), username=f"base_{t}", text="ok"))

    for i in range(40):
        messages.append(
            ChatMessage(
                timestamp=150.0 + (i % 5),
                username=f"p1_{i}",
                text="KEKW OMEGALUL",
                emote_score=0.95,
            )
        )
    for i in range(20):
        messages.append(
            ChatMessage(
                timestamp=180.0 + (i % 5),
                username=f"p2_{i}",
                text="hello",
                emote_score=0.1,
            )
        )

    moments = detect_hype_moments(messages, vod_duration=700.0, min_spacing_sec=180.0)
    assert len(moments) == 1
    assert 145.0 <= moments[0].peak_time <= 160.0


def test_extra_comedy_emotes_boosting(tmp_path: Path):
    messages = []
    for t in range(0, 200, 5):
        messages.append(ChatMessage(timestamp=float(t), username=f"base_{t}", text="ok"))

    for i in range(25):
        messages.append(
            ChatMessage(
                timestamp=100.0 + (i % 10),
                username=f"chatter_{i}",
                text="CAUGHT",
                emote_score=0.0,
            )
        )

    base_moments = detect_hype_moments(messages, vod_duration=200.0)
    boosted_moments = detect_hype_moments(
        messages,
        vod_duration=200.0,
        extra_comedy_emotes={"caught"},
    )
    assert len(base_moments) == 1
    assert len(boosted_moments) == 1
    assert boosted_moments[0].composite_score > base_moments[0].composite_score
    assert "CAUGHT" in boosted_moments[0].top_emotes

    # Also verify analyze_chat_hype passes extra_comedy_emotes through
    chat_file = tmp_path / "custom_emote_chat.json"
    entries = [
        {
            "contentOffsetSeconds": t,
            "commenter": {"displayName": f"base_{t}"},
            "message": {"fragments": [{"text": "ok"}]},
        }
        for t in range(0, 120, 4)
    ] + [
        {
            "contentOffsetSeconds": 60 + (i % 10),
            "commenter": {"displayName": f"hyped_{i}"},
            "message": {"fragments": [{"text": "CAUGHT"}]},
        }
        for i in range(25)
    ]
    chat_file.write_text(json.dumps(entries), encoding="utf-8")

    _, json_base = analyze_chat_hype(chat_file, vod_duration=120.0)
    _, json_boosted = analyze_chat_hype(
        chat_file, vod_duration=120.0, extra_comedy_emotes={"CAUGHT"}
    )
    assert json_boosted[0].composite_score > json_base[0].composite_score
    assert "CAUGHT" in json_boosted[0].top_emotes


def test_analyze_audio_energy_and_fetch_emotes_graceful(tmp_path: Path, monkeypatch):
    assert analyze_audio_energy(tmp_path / "missing.mp3") == []

    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    monkeypatch.setattr("core.ingest.httpx.Client", boom)
    assert fetch_channel_emotes("some_channel") == set()
    assert fetch_channel_emotes("") == set()


def test_word_list_download_retries_after_a_failure(monkeypatch):
    def _missing(_path):
        raise LookupError

    results = iter([False, False, True])
    monkeypatch.setattr("core.hype.nltk.data.find", _missing)
    monkeypatch.setattr("core.hype.nltk.download", lambda *_a, **_k: next(results))
    monkeypatch.setattr("core.hype.time.sleep", lambda _s: None)
    hype._ensure_vader_lexicon()
    assert next(results, None) is None  # stopped on the third, successful try
