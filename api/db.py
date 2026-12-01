"""
Async SQLAlchemy database engine and session management.
Supports Neon Postgres (pooled + unpooled with asyncpg & SSL) and local SQLite.
"""
from typing import Any, AsyncGenerator, Dict, Tuple
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from core.config import get_settings


class Base(DeclarativeBase):
    pass


def normalize_asyncpg_url(raw_url: str) -> Tuple[str, Dict[str, Any]]:
    """
    Convert standard Neon `postgresql://...?sslmode=require&channel_binding=require`
    into an `asyncpg`-compatible URL + connect_args.
    """
    if not raw_url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
        return raw_url, {}

    parsed = urlparse(raw_url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    connect_args: Dict[str, Any] = {}

    ssl_modes = query.pop("sslmode", [])
    query.pop("channel_binding", None)
    if ssl_modes and ssl_modes[0] in ("require", "verify-ca", "verify-full"):
        connect_args["ssl"] = "require"

    # PgBouncer transaction pooler (-pooler) requires disabling asyncpg statement cache
    if parsed.hostname and "-pooler" in parsed.hostname:
        connect_args["statement_cache_size"] = 0

    scheme = "postgresql+asyncpg"
    clean_query = urlencode({k: v[0] for k, v in query.items()})
    clean_url = urlunparse(parsed._replace(scheme=scheme, query=clean_query))
    return clean_url, connect_args


def _create_engine(use_unpooled: bool = False):
    settings = get_settings()
    raw_url = (
        settings.DATABASE_URL_UNPOOLED
        if (use_unpooled and settings.DATABASE_URL_UNPOOLED)
        else settings.DATABASE_URL
    )
    url, connect_args = normalize_asyncpg_url(raw_url)

    kwargs: Dict[str, Any] = {"echo": False, "future": True}
    if connect_args:
        kwargs["connect_args"] = connect_args
    if url.startswith("postgresql+asyncpg"):
        kwargs["pool_pre_ping"] = True
        if settings.ENVIRONMENT == "serverless":
            kwargs["poolclass"] = NullPool
        else:
            kwargs["pool_size"] = 5
            kwargs["max_overflow"] = 10

    return create_async_engine(url, **kwargs)


engine = _create_engine(use_unpooled=False)
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def init_db() -> None:
    """Create tables using the direct (unpooled) Neon connection when available."""
    from sqlalchemy import text

    ddl_engine = _create_engine(use_unpooled=True)
    try:
        async with ddl_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            if conn.dialect.name == "postgresql":
                await conn.execute(
                    text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS lookback_minutes INTEGER")
                )
                await conn.execute(
                    text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS target_duration_range VARCHAR(16) DEFAULT '30-60'")
                )
                await conn.execute(
                    text("ALTER TABLE clips ADD COLUMN IF NOT EXISTS caption_style VARCHAR(32) DEFAULT 'bold_yellow'")
                )
                await conn.execute(
                    text("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS guest_session_id VARCHAR(36)")
                )
                await conn.execute(
                    text("ALTER TABLE jobs ALTER COLUMN user_id DROP NOT NULL")
                )
                await conn.execute(
                    text("ALTER TABLE clips ALTER COLUMN user_id DROP NOT NULL")
                )
                await conn.execute(
                    text("ALTER TABLE clips ADD COLUMN IF NOT EXISTS reason TEXT DEFAULT ''")
                )
                await conn.execute(
                    text("ALTER TABLE clips ADD COLUMN IF NOT EXISTS signals_json JSONB")
                )
    finally:
        await ddl_engine.dispose()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
