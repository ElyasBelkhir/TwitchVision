"""Guests can clip without an account; limits are off by default and switch on by setting."""
import pytest

from api.models_db import Clip, Job, User
from api.routers.auth import create_access_token
from core.config import get_settings
from tests.test_api_credits import test_client  # noqa: F401


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr("api.routers.jobs._dispatch_worker", lambda _job_id: None)
    _set_vod(monkeypatch)


def _set_vod(monkeypatch, duration=3600.0, is_live=False):
    meta = type("Meta", (), {"duration_seconds": duration, "is_live": is_live})()
    monkeypatch.setattr("api.routers.jobs.fetch_vod_metadata", lambda _url: meta)


async def _guest(client, ip="1.1.1.1"):
    resp = await client.post("/v1/auth/guest", headers={"X-Forwarded-For": ip})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _run(client, headers, vod, **extra):
    return await client.post(
        "/v1/jobs",
        headers=headers,
        json={"vod_url": f"https://www.twitch.tv/videos/{vod}", **extra},
    )


@pytest.mark.asyncio
async def test_guest_runs_are_free_and_unlimited_by_default(test_client):  # noqa: F811
    client, _ = test_client
    guest = await _guest(client)
    for i in range(6):
        resp = await _run(client, guest, 1000000000 + i)
        assert resp.status_code == 201
        assert resp.json()["credits_reserved"] == 0
    assert len((await client.get("/v1/jobs", headers=guest)).json()) == 6

    me = (await client.get("/v1/auth/me", headers=guest)).json()
    assert (me["tier"], me["email"]) == ("guest", "")


@pytest.mark.asyncio
async def test_guest_length_limit_uses_real_duration(test_client, monkeypatch):  # noqa: F811
    client, _ = test_client
    guest = await _guest(client)
    # Suggested streams often run 5 to 14 hours
    _set_vod(monkeypatch, duration=14 * 3600.0)
    assert (await _run(client, guest, 1000000002)).status_code == 201
    # A custom search transcribes the whole video, so it has a lower limit
    resp = await _run(client, guest, 1000000003, custom_prompt="rage", vod_duration_seconds=60)
    assert resp.status_code == 403
    assert "4 hours" in resp.json()["detail"]
    short_window = await _run(
        client, guest, 1000000003, custom_prompt="rage", lookback_minutes=30
    )
    assert short_window.status_code == 201

    _set_vod(monkeypatch, duration=25 * 3600.0)
    resp = await _run(client, guest, 1000000000, vod_duration_seconds=60)
    assert resp.status_code == 403
    # A long live stream only scans the last 30 minutes, so it is allowed
    _set_vod(monkeypatch, duration=25 * 3600.0, is_live=True)
    assert (await _run(client, guest, 1000000001)).status_code == 201


@pytest.mark.asyncio
async def test_unreadable_video_gives_clear_error(test_client, monkeypatch):  # noqa: F811
    client, _ = test_client

    def _fail(_url):
        raise RuntimeError("boom")

    monkeypatch.setattr("api.routers.jobs.fetch_vod_metadata", _fail)
    resp = await _run(client, await _guest(client), 1000000000)
    assert resp.status_code == 502
    assert "boom" not in resp.json()["detail"]


@pytest.mark.asyncio
async def test_per_visitor_limit_survives_new_guest_session(test_client, monkeypatch):  # noqa: F811
    client, _ = test_client
    monkeypatch.setattr(get_settings(), "GUEST_DAILY_RUN_LIMIT", 1)
    first = await _guest(client)
    job = await _run(client, first, 1000000000)
    assert job.status_code == 201
    second = await _guest(client)
    assert (await _run(client, second, 1000000001)).status_code == 429
    assert (await _run(client, await _guest(client, "2.2.2.2"), 1000000001)).status_code == 201
    # A failed or cancelled run gives the try back
    await client.post(f"/v1/jobs/{job.json()['id']}/cancel", headers=first)
    assert (await _run(client, second, 1000000001)).status_code == 201


@pytest.mark.asyncio
async def test_total_guest_limit(test_client, monkeypatch):  # noqa: F811
    client, _ = test_client
    monkeypatch.setattr(get_settings(), "GUEST_TOTAL_DAILY_RUN_LIMIT", 1)
    assert (await _run(client, await _guest(client), 1000000000)).status_code == 201
    other = await _guest(client, "2.2.2.2")
    assert (await _run(client, other, 1000000001)).status_code == 429


@pytest.mark.asyncio
async def test_repeat_submit_returns_the_same_run(test_client):  # noqa: F811
    client, _ = test_client
    guest = await _guest(client)
    first = (await _run(client, guest, 1000000000)).json()["id"]
    assert (await _run(client, guest, 1000000000)).json()["id"] == first


@pytest.mark.asyncio
async def test_browsers_only_see_their_own_clips(test_client):  # noqa: F811
    client, session_factory = test_client
    mine, other = await _guest(client), await _guest(client)
    job_id = (await _run(client, mine, 1000000000)).json()["id"]
    my_id = (await client.get("/v1/auth/me", headers=mine)).json()["user_id"]
    async with session_factory() as db:
        db.add(
            Clip(job_id=job_id, user_id=my_id, vod_id="1000000000", start_time=0,
                 end_time=30, duration_seconds=30, r2_key="c.mp4")
        )
        await db.commit()
    assert len((await client.get("/v1/clips", headers=mine)).json()) == 1
    assert (await client.get("/v1/clips", headers=other)).json() == []
    assert (await client.get(f"/v1/jobs/{job_id}", headers=other)).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("tier", ["free", "creator", "pro"])
async def test_old_account_sessions_no_longer_work(test_client, tier):  # noqa: F811
    client, session_factory = test_client
    async with session_factory() as db:
        user = User(email="old@example.com", tier=tier, credit_balance=999999)
        db.add(user)
        await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}
    for path in ("/v1/auth/me", "/v1/jobs", "/v1/clips"):
        assert (await client.get(path, headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_sign_in_and_account_features_are_gone(test_client):  # noqa: F811
    client, _ = test_client
    guest = await _guest(client)
    for path in (
        "/v1/auth/login",
        "/v1/auth/twitch/callback",
        "/v1/watchlist",
        "/v1/webhooks/twitch-eventsub",
        "/v1/billing/checkout",
    ):
        resp = await client.post(path, headers=guest, json={"email": "a@example.com"})
        assert resp.status_code == 404, path
    assert get_settings().ADMIN_EMAILS == ""


@pytest.mark.asyncio
async def test_old_result_link_moves_into_this_browser(test_client):  # noqa: F811
    client, session_factory = test_client
    async with session_factory() as db:
        job = Job(guest_session_id="old", vod_id="1", vod_url="https://www.twitch.tv/videos/1")
        db.add(job)
        await db.commit()
    guest = await _guest(client)
    url = f"/v1/jobs/guest/{job.id}/claim"
    assert (await client.post(url, headers=guest)).status_code == 403
    token = create_access_token("guest:old")
    assert (await client.post(url, headers={**guest, "X-Guest-Token": token})).status_code == 200
    assert [j["id"] for j in (await client.get("/v1/jobs", headers=guest)).json()] == [job.id]
