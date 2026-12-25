"""Guests can clip without an account; limits are off by default and switch on by setting."""
import pytest

from api.models_db import Clip, VodCache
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
    _set_vod(monkeypatch, duration=5 * 3600.0)
    resp = await _run(client, guest, 1000000000, vod_duration_seconds=60)
    assert resp.status_code == 403
    # A long live stream only scans the last 30 minutes, so it is allowed
    _set_vod(monkeypatch, duration=5 * 3600.0, is_live=True)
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
async def test_sign_in_keeps_guest_work(test_client):  # noqa: F811
    client, session_factory = test_client
    guest = await _guest(client)
    job_id = (await _run(client, guest, 1000000000)).json()["id"]
    guest_id = (await client.get("/v1/auth/me", headers=guest)).json()["user_id"]
    async with session_factory() as db:
        db.add(
            Clip(job_id=job_id, user_id=guest_id, vod_id="1000000000", start_time=0,
                 end_time=30, duration_seconds=30, r2_key="c.mp4")
        )
        await db.commit()
    login = await client.post("/v1/auth/login", json={"email": "a@example.com"}, headers=guest)
    account = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert [j["id"] for j in (await client.get("/v1/jobs", headers=account)).json()] == [job_id]
    assert len((await client.get("/v1/clips", headers=account)).json()) == 1

    # Signing in from one account to another must not move anything
    await client.post("/v1/auth/login", json={"email": "b@example.com"}, headers=account)
    assert len((await client.get("/v1/clips", headers=account)).json()) == 1


@pytest.mark.asyncio
async def test_guests_cannot_buy_or_auto_clip(test_client):  # noqa: F811
    client, _ = test_client
    guest = await _guest(client)
    watch = await client.post("/v1/watchlist", headers=guest, json={"channel": "tarik"})
    buy = await client.post(
        "/v1/billing/checkout", headers=guest, json={"product_key": "topup_80"}
    )
    assert (watch.status_code, buy.status_code) == (403, 403)


@pytest.mark.asyncio
async def test_old_guest_link_works_when_vod_was_scanned(test_client):  # noqa: F811
    client, session_factory = test_client
    made = (
        await client.post(
            "/v1/jobs/guest", json={"vod_url": "https://www.twitch.tv/videos/1000000000"}
        )
    ).json()
    async with session_factory() as db:
        db.add(VodCache(vod_id="1000000000", hype_summary_json=[{"start_time": 1}]))
        await db.commit()
    resp = await client.get(
        f"/v1/jobs/guest/{made['job_id']}", headers={"X-Guest-Token": made["guest_token"]}
    )
    assert resp.status_code == 200
    assert resp.json()["hype_moments"] == [{"start_time": 1}]
