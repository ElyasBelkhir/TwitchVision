"""The clip file for the phone share menu, and links that save instead of play."""
import pytest

from api.models_db import Clip, Job
from api.routers.clips import _file_name
from api.services.storage import R2Storage
from tests.test_api_credits import test_client  # noqa: F401


@pytest.mark.asyncio
async def test_only_the_owner_gets_the_clip_file(test_client, monkeypatch):  # noqa: F811
    client, session_factory = test_client
    monkeypatch.setattr(R2Storage, "stream", lambda self, key: (iter([b"mp4-", b"bytes"]), 9))

    guests = []
    for ip in ("1.1.1.1", "2.2.2.2"):
        guest = (await client.post("/v1/auth/guest", headers={"X-Forwarded-For": ip})).json()
        guests.append((guest["user_id"], {"Authorization": f"Bearer {guest['access_token']}"}))
    (owner_id, owner), (_, other) = guests

    async with session_factory() as db:
        job = Job(user_id=owner_id, vod_id="1", vod_url="https://www.twitch.tv/videos/1")
        db.add(job)
        await db.flush()
        clip = Clip(
            job_id=job.id, user_id=owner_id, vod_id="1", rank=1, start_time=0.0,
            end_time=20.0, duration_seconds=20.0, r2_key="clips/a.mp4",
        )
        db.add(clip)
        await db.commit()
        path = f"/v1/clips/{clip.id}/file"

    resp = await client.get(path, headers=owner)
    assert (resp.status_code, resp.content) == (200, b"mp4-bytes")
    assert resp.headers["content-type"] == "video/mp4"
    assert (await client.get(path, headers=other)).status_code == 404
    assert (await client.get(path)).status_code == 401


def test_download_link_saves_the_file():
    import boto3

    storage = R2Storage()
    storage._client = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="a", aws_secret_access_key="b"
    )
    assert "attachment" not in storage.presigned_url("a.mp4")
    assert "attachment" in storage.presigned_url("a.mp4", download_name="x.mp4")
    assert _file_name('Bad "name"\r\n', 2) == "Bad_name_clip_2.mp4"
    assert _file_name(None, 1) == "clip_1.mp4"
