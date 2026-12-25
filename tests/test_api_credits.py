"""API & Atomic Credit Ledger tests using isolated async SQLite DB."""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from api.db import Base, get_db
from api.main import create_app
from api.services.credits import refund_credits


@pytest_asyncio.fixture
async def test_client(tmp_path):
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"
    engine = create_async_engine(db_url, future=True)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    app = create_app()

    async def override_get_db():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_db] = override_get_db

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, session_factory

    await engine.dispose()


async def sign_in(client, monkeypatch, email, headers=None):
    """Request a link, then open it, as a person would from their inbox."""
    links = []
    monkeypatch.setattr("api.routers.auth.send_sign_in_email", lambda _to, link: links.append(link))
    assert (await client.post("/v1/auth/login", json={"email": email})).status_code == 202
    token = links[0].split("#token=")[1]
    return await client.post("/v1/auth/login/verify", json={"token": token}, headers=headers)


@pytest.mark.asyncio
async def test_auth_starter_credits_and_job_reservation(test_client, monkeypatch):
    monkeypatch.setattr("api.routers.jobs._dispatch_worker", lambda _job_id: None)
    client, session_factory = test_client

    # 1. Signup grants 10 starter credits
    resp = await sign_in(client, monkeypatch, "creator@example.com")
    assert resp.status_code == 200
    data = resp.json()
    assert data["credit_balance"] == 10
    assert data["tier"] == "free"
    token = data["access_token"]
    user_id = data["user_id"]
    headers = {"Authorization": f"Bearer {token}"}

    # 2. Pro AI mode is blocked on free tier (403)
    pro_resp = await client.post(
        "/v1/jobs",
        headers=headers,
        json={
            "vod_url": "https://www.twitch.tv/videos/1234567890",
            "vod_duration_seconds": 3600,
            "ai_mode": "pro",
            "max_clips": 3,
        },
    )
    assert pro_resp.status_code == 403

    # 3. Valid 1h Preset job reserves 1 + 3*2 = 7 credits (leaving 3)
    job_resp = await client.post(
        "/v1/jobs",
        headers=headers,
        json={
            "vod_url": "https://www.twitch.tv/videos/1234567890",
            "vod_duration_seconds": 3600,
            "ai_mode": "standard",
            "scan_mode": "preset_hype",
            "max_clips": 3,
        },
    )
    assert job_resp.status_code == 201
    job = job_resp.json()
    assert job["credits_reserved"] == 7

    me_resp = await client.get("/v1/auth/me", headers=headers)
    assert me_resp.json()["credit_balance"] == 3

    # 3.5. Idempotency: resubmitting the exact same active job returns the existing job without double-charging
    dup_resp = await client.post(
        "/v1/jobs",
        headers=headers,
        json={
            "vod_url": "https://www.twitch.tv/videos/1234567890",
            "vod_duration_seconds": 3600,
            "ai_mode": "standard",
            "scan_mode": "preset_hype",
            "max_clips": 3,
        },
    )
    assert dup_resp.status_code == 201
    assert dup_resp.json()["id"] == job["id"]
    me_after_dup = await client.get("/v1/auth/me", headers=headers)
    assert me_after_dup.json()["credit_balance"] == 3

    # 4. Second distinct job requiring 7 credits fails with 402 Insufficient Credits
    fail_resp = await client.post(
        "/v1/jobs",
        headers=headers,
        json={
            "vod_url": "https://www.twitch.tv/videos/9999999999",
            "vod_duration_seconds": 3600,
            "ai_mode": "standard",
            "scan_mode": "preset_hype",
            "max_clips": 3,
        },
    )
    assert fail_resp.status_code == 402

    # 5. Refund idempotency test
    async with session_factory() as db:
        bal1 = await refund_credits(db, user_id, job["id"], 7, full_refund=True, description="Test refund")
        bal2 = await refund_credits(db, user_id, job["id"], 7, full_refund=True, description="Duplicate refund")
        assert bal1 == 10
        assert bal2 == 10

    ledger_resp = await client.get("/v1/billing/ledger", headers=headers)
    assert ledger_resp.status_code == 200
    assert ledger_resp.json()["credit_balance"] == 10
    assert len(ledger_resp.json()["entries"]) == 3  # starter_grant, reserve, refund_full


@pytest.mark.asyncio
async def test_guest_preview_rate_limit_gating_and_claim(test_client, monkeypatch):
    from api.models_db import Clip, JobStatus

    client, session_factory = test_client

    monkeypatch.setattr("api.routers.jobs._dispatch_worker", lambda _job_id: None)
    # Avoid live Twitch network call during metadata check
    monkeypatch.setattr(
        "api.routers.jobs.fetch_vod_metadata",
        lambda _url: type("Meta", (), {"duration_seconds": 3600.0, "is_live": False})(),
    )

    # 1. Guest creates a preview job
    g_resp = await client.post(
        "/v1/jobs/guest",
        json={
            "vod_url": "https://www.twitch.tv/videos/1234567890",
            "guest_cookie_id": "cookie_abc",
        },
    )
    assert g_resp.status_code == 200
    g_data = g_resp.json()
    job_id = g_data["job_id"]
    guest_token = g_data["guest_token"]

    # 2. Second guest request from same IP/cookie within 24h returns 429
    g_resp2 = await client.post(
        "/v1/jobs/guest",
        json={
            "vod_url": "https://www.twitch.tv/videos/9876543210",
            "guest_cookie_id": "cookie_abc",
        },
    )
    assert g_resp2.status_code == 429

    # Seed 5 completed clips on the guest job
    async with session_factory() as db:
        from sqlalchemy import select

        from api.models_db import Job

        j = (await db.execute(select(Job).where(Job.id == job_id))).scalar_one()
        j.status = JobStatus.COMPLETED.value
        j.stage = "complete"
        j.progress_percent = 100
        for rank in range(1, 6):
            db.add(
                Clip(
                    job_id=job_id,
                    user_id=None,
                    vod_id="1234567890",
                    rank=rank,
                    start_time=rank * 100.0,
                    end_time=rank * 100.0 + 30.0,
                    duration_seconds=30.0,
                    overall_score=9.5 - rank * 0.4,
                    reason=f"Chat {6 - rank}x baseline",
                    r2_key=f"clips/guest/{job_id}/clip_{rank}.mp4",
                )
            )
        await db.commit()

    # 3. Guest view unlocks top 3 clips and locks 4+
    res_guest = await client.get(
        f"/v1/jobs/guest/{job_id}",
        headers={"X-Guest-Token": guest_token},
    )
    assert res_guest.status_code == 200
    clips_guest = res_guest.json()["clips"]
    assert len(clips_guest) == 5
    assert [c["locked"] for c in clips_guest] == [False, False, False, True, True]
    assert clips_guest[0]["video_url"] is not None
    assert clips_guest[3]["video_url"] is None

    # 4. Sign in and claim the guest job -> all 5 clips unlocked, no second charge
    auth_resp = await sign_in(client, monkeypatch, "guest-claimer@example.com")
    assert auth_resp.status_code == 200
    user_token = auth_resp.json()["access_token"]
    claim_resp = await client.post(
        f"/v1/jobs/guest/{job_id}/claim",
        headers={
            "Authorization": f"Bearer {user_token}",
            "X-Guest-Token": guest_token,
        },
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["claimed"] is True

    res_owner = await client.get(
        f"/v1/jobs/guest/{job_id}",
        headers={"Authorization": f"Bearer {user_token}"},
    )
    assert res_owner.status_code == 200
    assert res_owner.json()["is_owner"] is True
    assert all(not c["locked"] for c in res_owner.json()["clips"])
