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


@pytest.mark.asyncio
async def test_auth_starter_credits_and_job_reservation(test_client):
    client, session_factory = test_client

    # 1. Signup grants 10 starter credits
    resp = await client.post("/v1/auth/login", json={"email": "creator@example.com"})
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
