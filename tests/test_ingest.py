"""Unit tests for live channel URL parsing and VOD resolution."""
from unittest.mock import MagicMock, patch

import pytest

from core.ingest import VodAccessError, extract_channel_login, resolve_live_channel_vod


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
