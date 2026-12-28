import json
from unittest.mock import MagicMock, patch

import httpx

from core.ingest import _fetch_chat_slice, download_chat_only


def _reply(times, status=200):
    edges = [{"node": {"id": str(t), "contentOffsetSeconds": t}} for t in times]
    body = [{"data": {"video": {"comments": {"edges": edges, "pageInfo": {"hasNextPage": False}}}}}]
    return MagicMock(status_code=status, json=MagicMock(return_value=body))


def _clients(replies):
    """A factory of one-request clients, answering with `replies` in order."""
    client = MagicMock()
    client.__enter__.return_value = client
    client.post.side_effect = replies
    return MagicMock(return_value=client)


def test_reading_goes_on_past_a_false_last_page_and_a_refused_request():
    new_client = _clients([
        _reply([1, 5]),
        _reply([], status=429),
        httpx.ReadTimeout("slow"),
        _reply([]),
        _reply([200, 250]),
        _reply([]),
        _reply([]),
        _reply([]),
        _reply([]),
    ])
    with patch("core.ingest.time.sleep"):
        nodes = _fetch_chat_slice(new_client, "1", 0, 600)
    assert new_client.call_count == 9
    assert [n["contentOffsetSeconds"] for n in nodes] == [1, 5, 200, 250]


def test_a_part_that_keeps_failing_keeps_what_was_read():
    new_client = _clients([_reply([1, 5])] + [_reply([], status=403)] * 4)
    with patch("core.ingest.time.sleep"):
        assert len(_fetch_chat_slice(new_client, "1", 0, 600)) == 2


def test_a_server_answered_only_at_round_offsets_still_reads_the_whole_video(tmp_path):
    def page(client, vod_id, offset):
        if offset % 30:
            return [], "{}"
        return [{"node": {"id": str(offset), "contentOffsetSeconds": offset}}], ""

    with patch("core.ingest._fetch_chat_page", side_effect=page):
        path = download_chat_only("1", tmp_path, vod_duration=3600)
    assert len(json.loads(path.read_text())) == 120
