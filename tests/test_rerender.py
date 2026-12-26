"""Re-renders report their progress and failures, and keep corrected captions."""
import pytest

from api.models_db import Clip, Job
from api.routers import clips as clips_router
from core.captions import merge_captions
from core.models import TranscriptWord
from tests.test_api_credits import test_client  # noqa: F401


def _word(word, start):
    return TranscriptWord(word=word, start=start, end=start + 0.5)


def test_corrected_words_are_kept_and_only_new_footage_is_transcribed():
    stored = {"start": 10.0, "end": 20.0, "words": [_word("teh", 11).model_dump()]}
    edited = [_word("the", 11).model_dump()]

    def never():
        raise AssertionError("a shorter cut needs no transcription")

    words, block = merge_captions(stored, edited, 12.0, 18.0, never)
    assert [w.word for w in words] == ["the"]
    assert (block["start"], block["end"]) == (10.0, 20.0)

    fresh = [_word("before", 6), _word("again", 11), _word("after", 22)]
    words, block = merge_captions(block, None, 5.0, 25.0, lambda: fresh)
    assert [w.word for w in words] == ["before", "the", "after"]
    assert (block["start"], block["end"]) == (5.0, 25.0)


@pytest.mark.asyncio
async def test_rerender_status_and_retry(test_client, monkeypatch):  # noqa: F811
    client, session_factory = test_client
    sent = []
    monkeypatch.setattr(clips_router, "_dispatch_rerender", lambda *args: sent.append(args))

    guest = (await client.post("/v1/auth/guest")).json()
    auth = {"Authorization": f"Bearer {guest['access_token']}"}
    async with session_factory() as db:
        job = Job(user_id=guest["user_id"], vod_id="1", vod_url="https://www.twitch.tv/videos/1")
        db.add(job)
        await db.flush()
        clip = Clip(
            job_id=job.id, user_id=guest["user_id"], vod_id="1", rank=1, start_time=0.0,
            end_time=20.0, duration_seconds=20.0, r2_key="clips/a.mp4",
        )
        db.add(clip)
        await db.commit()
        path = f"/v1/clips/{clip.id}/rerender"

    body = {"start_time": 2, "end_time": 18, "captions": [{"word": "hi", "start": 3, "end": 4}]}
    assert (await client.post(path, json=body, headers=auth)).status_code == 200
    (listed,) = (await client.get("/v1/clips", headers=auth)).json()
    assert listed["render"]["status"] == "rendering"
    assert listed["render"]["request"]["captions"][0]["word"] == "hi"
    # The old video stays described by its old times until the new one exists
    assert (listed["start_time"], listed["end_time"]) == (0.0, 20.0)
    assert (await client.post(path, json=body, headers=auth)).status_code == 409
    assert len(sent) == 1

    def broken(*args):
        raise RuntimeError("worker unreachable")

    async with session_factory() as db:
        row = await db.get(Clip, listed["id"])
        row.signals_json = {}
        await db.commit()
    monkeypatch.setattr(clips_router, "_dispatch_rerender", broken)
    assert (await client.post(path, json=body, headers=auth)).status_code == 502
    (listed,) = (await client.get("/v1/clips", headers=auth)).json()
    assert listed["render"]["status"] == "failed"
