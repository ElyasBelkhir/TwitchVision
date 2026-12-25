"""
SQLAlchemy ORM models for TwitchVision SaaS:
- User (with cached credit_balance & subscription tier)
- CreditLedger (immutable double-entry audit log)
- VodCache (cached chat & transcript R2 keys by vod_id)
- Job (async pipeline runs + reserved credits)
- Clip (rendered vertical clips + AI metadata + R2 keys)
"""
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class SubscriptionTier(str, Enum):
    GUEST = "guest"  # created on first run, no email or credits
    FREE = "free"
    CREATOR = "creator"
    PRO = "pro"


WATERMARKED_TIERS = (SubscriptionTier.GUEST.value, SubscriptionTier.FREE.value)


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class LedgerEntryType(str, Enum):
    STARTER_GRANT = "starter_grant"
    MONTHLY_GRANT = "monthly_grant"
    TOPUP_PURCHASE = "topup_purchase"
    RESERVE = "reserve"
    REFUND_PARTIAL = "refund_partial"
    REFUND_FULL = "refund_full"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    twitch_user_id: Mapped[Optional[str]] = mapped_column(String(64), unique=True, nullable=True)
    twitch_login: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tier: Mapped[str] = mapped_column(String(32), default=SubscriptionTier.FREE.value)
    credit_balance: Mapped[int] = mapped_column(Integer, default=0)
    stripe_customer_id: Mapped[Optional[str]] = mapped_column(String(128), unique=True, nullable=True)
    stripe_subscription_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    ledger_entries: Mapped[list["CreditLedger"]] = relationship(back_populates="user")
    jobs: Mapped[list["Job"]] = relationship(back_populates="user")


class CreditLedger(Base):
    __tablename__ = "credit_ledger"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_ledger_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    job_id: Mapped[Optional[str]] = mapped_column(ForeignKey("jobs.id"), nullable=True, index=True)
    entry_type: Mapped[str] = mapped_column(String(32))
    delta: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(255), default="")
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    user: Mapped["User"] = relationship(back_populates="ledger_entries")


class VodCache(Base):
    __tablename__ = "vod_cache"

    vod_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(500), default="")
    channel: Mapped[str] = mapped_column(String(120), default="")
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    chat_r2_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    transcript_r2_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    hype_summary_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class SignInLink(Base):
    __tablename__ = "sign_in_links"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class GuestSession(Base):
    __tablename__ = "guest_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    cookie_id: Mapped[str] = mapped_column(String(64), index=True)
    job_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    guest_session_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    vod_id: Mapped[str] = mapped_column(String(64), index=True)
    vod_url: Mapped[str] = mapped_column(String(512))
    vod_duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    preset: Mapped[str] = mapped_column(String(32), default="funniest")
    custom_prompt: Mapped[str] = mapped_column(Text, default="")
    ai_mode: Mapped[str] = mapped_column(String(16), default="standard")
    scan_mode: Mapped[str] = mapped_column(String(32), default="preset_hype")
    max_clips: Mapped[int] = mapped_column(Integer, default=3)
    enable_captions: Mapped[bool] = mapped_column(Boolean, default=True)
    lookback_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_duration_range: Mapped[str] = mapped_column(String(16), default="30-60")
    status: Mapped[str] = mapped_column(String(32), default=JobStatus.QUEUED.value, index=True)
    stage: Mapped[str] = mapped_column(String(64), default="queued")
    progress_percent: Mapped[int] = mapped_column(Integer, default=0)
    credits_reserved: Mapped[int] = mapped_column(Integer, default=0)
    credits_charged: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="jobs")
    clips: Mapped[list["Clip"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class Clip(Base):
    __tablename__ = "clips"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    vod_id: Mapped[str] = mapped_column(String(64), index=True)
    rank: Mapped[int] = mapped_column(Integer, default=1)
    start_time: Mapped[float] = mapped_column(Float)
    end_time: Mapped[float] = mapped_column(Float)
    duration_seconds: Mapped[float] = mapped_column(Float)
    overall_score: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    intent_match_score: Mapped[float] = mapped_column(Float, default=0.0)
    visual_score: Mapped[float] = mapped_column(Float, default=0.0)
    audio_score: Mapped[float] = mapped_column(Float, default=0.0)
    virality_score: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(Text, default="")
    signals_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    hook_caption: Mapped[str] = mapped_column(String(255), default="")
    proof_of_humor: Mapped[str] = mapped_column(Text, default="")
    hook_strength: Mapped[str] = mapped_column(Text, default="")
    transcription: Mapped[str] = mapped_column(Text, default="")
    r2_key: Mapped[str] = mapped_column(String(512))
    thumbnail_r2_key: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    caption_style: Mapped[str] = mapped_column(String(32), default="bold_yellow")
    user_feedback: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # +1 / -1
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    job: Mapped["Job"] = relationship(back_populates="clips")


class ChannelWatch(Base):
    __tablename__ = "channel_watches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    channel_login: Mapped[str] = mapped_column(String(100), index=True)
    preset: Mapped[str] = mapped_column(String(32), default="funniest")
    ai_mode: Mapped[str] = mapped_column(String(16), default="standard")
    max_clips_per_stream: Mapped[int] = mapped_column(Integer, default=3)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=10)
    discord_webhook_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_clipped_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
