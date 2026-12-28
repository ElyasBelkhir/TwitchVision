import gzip
import json

import pytest

from api.services.chat import pack, parse_upload, unpack
from core.hype import parse_chat_file


def _upload(messages) -> bytes:
    return gzip.compress(json.dumps({"messages": messages}).encode())


def test_uploaded_chat_is_read_like_downloaded_chat(tmp_path):
    path = tmp_path / "chat.json"
    path.write_text(json.dumps(parse_upload(_upload([[5.0, "Ann", "KEKW"], [2.0, "Bo", "hi"]]))))

    messages = parse_chat_file(path)

    assert [(m.timestamp, m.username, m.text) for m in messages] == [(2.0, "Bo", "hi"), (5.0, "Ann", "KEKW")]


def test_stored_chat_only_counts_for_its_own_video():
    stored = pack("111", _upload([[1.0, "a", "b"]]))

    assert len(unpack(stored, "111")) == 1
    assert unpack(stored, "222") is None


@pytest.mark.parametrize("body", [b"not gzip", gzip.compress(b"[]"), gzip.compress(b'{"messages": [[1]]}')])
def test_malformed_upload_is_refused(body):
    with pytest.raises(ValueError):
        parse_upload(body)
