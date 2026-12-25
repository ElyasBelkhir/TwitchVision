"""Unit tests for live channel URL parsing and VOD resolution."""
from unittest.mock import MagicMock, patch

import pytest

from core.hype import detect_youtube_heatmap_moments
from core.ingest import (
    VodAccessError,
    extract_channel_login,
    extract_vod_id,
    extract_youtube_id,
    is_youtube_url,
    normalize_vod_url,
    parse_vtt_subtitles,
    resolve_live_channel_vod,
)


def test_extract_channel_login():
    assert extract_channel_login("https://www.twitch.tv/tarik") == "tarik"
    assert extract_channel_login("https://twitch.tv/JasonTheWeen?filter=archives") == "jasontheween"
    assert extract_channel_login("@StableRonaldo") == "stableronaldo"
    assert extract_channel_login("https://www.twitch.tv/videos/2943572196") is None
    assert extract_channel_login("2943572196") is None


def test_resolve_live_channel_vod_online():
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "data": {
            "user": {
                "id": "123",
                "stream": {"id": "stream1"},
                "videos": {"edges": [{"node": {"id": "999888777", "lengthSeconds": 1800}}]},
            }
        }
    }
    fake_client = MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.post.return_value = fake_resp

    with patch("core.ingest.httpx.Client", return_value=fake_client):
        vod_id, is_live = resolve_live_channel_vod("tarik")

    assert vod_id == "999888777"
    assert is_live is True


def test_resolve_live_channel_vod_offline_raises():
    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "data": {"user": {"id": "123", "stream": None, "videos": {"edges": []}}}
    }
    fake_client = MagicMock()
    fake_client.__enter__.return_value = fake_client
    fake_client.post.return_value = fake_resp

    with patch("core.ingest.httpx.Client", return_value=fake_client):
        with pytest.raises(VodAccessError, match="offline"):
            resolve_live_channel_vod("tarik")


def test_is_youtube_url_and_extract_youtube_id():
    assert is_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert is_youtube_url("https://youtube.com/watch?v=dQw4w9WgXcQ&t=42s") is True
    assert is_youtube_url("https://youtu.be/dQw4w9WgXcQ?t=10") is True
    assert is_youtube_url("https://www.youtube.com/live/abcDEF12345?feature=share") is True
    assert is_youtube_url("https://www.twitch.tv/videos/2943572196") is False
    assert is_youtube_url("not a url") is False

    assert extract_youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_youtube_id("https://www.youtube.com/live/abcDEF12345") == "abcDEF12345"
    assert extract_youtube_id("https://www.twitch.tv/tarik") is None

    assert extract_vod_id("https://youtu.be/dQw4w9WgXcQ") == "yt_dQw4w9WgXcQ"
    assert normalize_vod_url("yt_dQw4w9WgXcQ") == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert normalize_vod_url("https://www.youtube.com/live/abcDEF12345") == "https://www.youtube.com/watch?v=abcDEF12345"


def test_parse_vtt_subtitles(tmp_path):
    vtt_file = tmp_path / "sample.en.vtt"
    vtt_file.write_text(
        "WEBVTT\n"
        "Kind: captions\n"
        "Language: en\n\n"
        "00:00:01.000 --> 00:00:03.500 align:start position:0%\n"
        "Hello <00:00:01.500><c>world</c>\n\n"
        "00:00:03.500 --> 00:00:06.000\n"
        "Hello world\n\n"
        "01:02.250 --> 01:05.750\n"
        "Second &amp; third\n"
        "line here\n",
        encoding="utf-8",
    )

    segments = parse_vtt_subtitles(vtt_file)
    assert len(segments) == 2
    assert segments[0].start == pytest.approx(1.0)
    assert segments[0].end == pytest.approx(6.0)
    assert segments[0].text == "Hello world"
    assert segments[1].start == pytest.approx(62.25)
    assert segments[1].end == pytest.approx(65.75)
    assert segments[1].text == "Second & third line here"


def test_detect_youtube_heatmap_moments():
    heatmap = [
        {"start_time": 90.0, "end_time": 110.0, "value": 0.95},  # peak 100.0
        {"start_time": 130.0, "end_time": 150.0, "value": 0.80},  # peak 140.0 (within 180s of 100.0 -> suppressed)
        {"start_time": 490.0, "end_time": 510.0, "value": 0.70},  # peak 500.0 (kept)
        {"start_time": 0.0, "end_time": 10.0, "value": 0.0},  # zero -> ignored
    ]
    moments = detect_youtube_heatmap_moments(heatmap, vod_duration=600.0, min_spacing_sec=180.0)
    assert len(moments) == 2
    assert moments[0].peak_time == pytest.approx(100.0)
    assert moments[0].start_time == pytest.approx(85.0)
    assert moments[0].end_time == pytest.approx(120.0)
    assert moments[0].composite_score == pytest.approx(0.95)
    assert moments[1].peak_time == pytest.approx(500.0)
    assert moments[1].start_time == pytest.approx(485.0)
    assert moments[1].end_time == pytest.approx(520.0)


def test_parse_vtt_drops_rolling_repeats(tmp_path):
    vtt = tmp_path / "roll.en.vtt"
    vtt.write_text(
        "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nfirst line\n\n"
        "00:00:03.000 --> 00:00:05.000\nfirst line\nsecond line\n",
        encoding="utf-8",
    )
    assert [s.text for s in parse_vtt_subtitles(vtt)] == ["first line", "second line"]
