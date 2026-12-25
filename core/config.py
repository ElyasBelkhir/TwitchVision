"""
Centralized environment-driven configuration for TwitchVision Core, API, and Workers.
"""
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    APP_NAME: str = "TwitchVision"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # Paths (local temp / dev fallback)
    WORKDIR: Path = Path("./workdir")
    OUTPUT_DIR: Path = Path("./output")

    # AI & Transcription Keys
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""

    # AI Model Routing
    GEMINI_STANDARD_MODEL: str = "gemini-3.5-flash-lite"
    GEMINI_PRO_MODEL: str = "gemini-3.5-flash"
    GEMINI_ULTRA_MODEL: str = "gemini-3.5-flash"
    GROQ_WHISPER_MODEL: str = "whisper-large-v3-turbo"

    # Twitch
    TWITCH_OAUTH_TOKEN: Optional[str] = None
    TWITCH_CLIENT_ID: Optional[str] = None
    TWITCH_CLIENT_SECRET: Optional[str] = None
    TWITCH_REDIRECT_URI: str = "http://localhost:3000/auth/callback"
    TWITCH_EVENTSUB_SECRET: Optional[str] = None
    YOUTUBE_COOKIES_B64: Optional[str] = None

    # Database & Redis
    DATABASE_URL: str = "sqlite+aiosqlite:///./twitchvision.db"
    DATABASE_URL_UNPOOLED: Optional[str] = None
    REDIS_URL: Optional[str] = None

    # Cloudflare R2 (S3-compatible)
    R2_ENDPOINT_URL: Optional[str] = None
    R2_ACCESS_KEY_ID: Optional[str] = None
    R2_SECRET_ACCESS_KEY: Optional[str] = None
    R2_BUCKET_NAME: str = "twitchvision-media"
    R2_PRESIGNED_TTL_SECONDS: int = 3600

    # Auth & Bot Protection
    JWT_SECRET_KEY: str = "change-me-in-production-dev-secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7
    TURNSTILE_SECRET_KEY: Optional[str] = None

    # Sign-in email (any SMTP provider)
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    EMAIL_FROM: Optional[str] = None

    # Stripe Billing
    STRIPE_SECRET_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None
    STRIPE_PRICE_CREATOR_MONTHLY: Optional[str] = None
    STRIPE_PRICE_PRO_MONTHLY: Optional[str] = None
    STRIPE_PRICE_TOPUP_80: Optional[str] = None
    STRIPE_PRICE_TOPUP_250: Optional[str] = None
    FRONTEND_URL: str = "http://localhost:3000"

    # Hype Detection & Windowing
    HYPE_WINDOW_SIZE_SEC: int = 20
    HYPE_STEP_SIZE_SEC: int = 5
    REACTION_LOOKBACK_SEC: float = 20.0
    REACTION_LOOKAHEAD_SEC: float = 15.0
    MIN_MESSAGES_PER_WINDOW: int = 8
    MAX_CANDIDATE_WINDOWS: int = 12
    MAX_MULTIMODAL_CANDIDATES: int = 6

    # Clip Render Settings
    MIN_CLIP_DURATION: float = 15.0
    MAX_CLIP_DURATION: float = 45.0
    OUTPUT_WIDTH: int = 1080
    OUTPUT_HEIGHT: int = 1920
    FFMPEG_PRESET: str = "veryfast"
    FFMPEG_CRF: int = 20
    AUDIO_BITRATE: str = "128k"

    # Guardrails
    # Guest runs per rolling 24h. 0 = unlimited.
    GUEST_DAILY_RUN_LIMIT: int = 0  # per visitor (matched by IP)
    GUEST_TOTAL_DAILY_RUN_LIMIT: int = 0  # all guests together
    GUEST_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 90
    CACHE_TTL_HOURS: int = 72
    ADMIN_EMAILS: str = ""  # comma-separated; set in the environment, never here


def is_admin_email(email: str) -> bool:
    """Return True if email is in ADMIN_EMAILS (unlimited credits & Pro access)."""
    raw = get_settings().ADMIN_EMAILS or ""
    allowed = {e.strip().lower() for e in raw.split(",") if e.strip()}
    return email.strip().lower() in allowed


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
