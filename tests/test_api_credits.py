"""API & Atomic Credit Ledger tests using isolated async SQLite DB."""
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from api.db import Base, get_db
from api.main import create_app
from api.models_db import CreditLedger, LedgerEntryType, User
from api.services.credits import (
    InsufficientCreditsError,
    TierLimitExceededError,
    grant_credits,
    refund_credits,
    reserve_credits,
    validate_tier_limits,
)
from core.models import AIMode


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
async def test_credit_ledger_blocks_overspending_and_refunds_once(test_client):
    _, session_factory = test_client
    async with session_factory() as db:
        user = User(email="creator@example.com", tier="free")
        db.add(user)
        await db.commit()
        for _ in range(2):  # same key, so granted once
            await grant_credits(
                db, user.id, 10, LedgerEntryType.STARTER_GRANT, "Starter", idempotency_key="s"
            )
        assert await reserve_credits(db, user.id, 7, "job1") == 3
        with pytest.raises(InsufficientCreditsError):
            await reserve_credits(db, user.id, 7, "job2")
        for _ in range(2):
            assert await refund_credits(db, user.id, "job1", 7, full_refund=True) == 10
        entries = await db.scalar(select(func.count(CreditLedger.id)))
        assert entries == 3  # grant, reserve, refund


def test_pro_quality_is_not_available_to_guests():
    with pytest.raises(TierLimitExceededError):
        validate_tier_limits("guest", 3600, 3, AIMode.PRO)
