"""
Pydantic data models for the TwitchVision clipping pipeline.
"""
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class PromptPreset(str, Enum):
    FUNNIEST = "funniest"
    HYPE_PLAYS = "hype_plays"
    RAGE_FAILS = "rage_fails"
    STORIES_TAKES = "stories_takes"
    CUSTOM = "custom"


class AIMode(str, Enum):
    STANDARD = "standard"
    PRO = "pro"


class ScanMode(str, Enum):
    PRESET_HYPE = "preset_hype"
    DEEP_FREEFORM = "deep_freeform"


class CaptionStyle(str, Enum):
    BOLD_YELLOW = "bold_yellow"
    CLEAN_WHITE = "clean_white"
    NONE = "none"


class ClipLengthRange(str, Enum):
    SHORT = "15-30"
    BALANCED = "30-60"
    STORY = "60-90"


class WebcamQuadrant(str, Enum):
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"
    CENTER_CAM = "center_cam"
    NONE = "none"


class VodMetadata(BaseModel):
    vod_id: str
    url: str
    title: str = ""
    channel: str = ""
    duration_seconds: float
    is_live: bool = False
    source: str = "twitch"
    hls_low_url: Optional[str] = None
    hls_high_url: Optional[str] = None
    audio_url: Optional[str] = None


class ChatMessage(BaseModel):
    timestamp: float
    username: str
    text: str
    sentiment: float = 0.0
    emote_score: float = 0.0


class HypeMoment(BaseModel):
    start_time: float
    end_time: float
    peak_time: float
    sentiment_score: float
    emote_score: float = 0.0
    chat_velocity: float
    velocity_zscore: float = 0.0
    unique_chatter_ratio: float = 1.0
    peak_sentiment: float = 0.0
    message_count: int = 0
    top_emotes: List[str] = Field(default_factory=list)
    sample_messages: List[str] = Field(default_factory=list)
    audio_rms_db: Optional[float] = None
    # Set when viewers clipped this moment
    clip_views: int = 0
    clip_title: str = ""
    composite_score: float = 0.0


class TranscriptWord(BaseModel):
    word: str
    start: float
    end: float


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: List[TranscriptWord] = Field(default_factory=list)


class WebcamRegion(BaseModel):
    quadrant: WebcamQuadrant = WebcamQuadrant.NONE
    # Normalized 0..1 bounding box [x, y, width, height] if detected
    x: Optional[float] = None
    y: Optional[float] = None
    w: Optional[float] = None
    h: Optional[float] = None


class CandidateWindow(BaseModel):
    candidate_id: int
    start_time: float
    end_time: float
    reason: str = ""
    hype_moment: Optional[HypeMoment] = None
    transcript_text: str = ""
    words: List[TranscriptWord] = Field(default_factory=list)
    proxy_clip_path: Optional[str] = None


class RankedClip(BaseModel):
    candidate_id: int
    rank: int = 0
    start_time: float
    end_time: float
    overall_score: float = Field(ge=0.0, le=10.0)
    confidence: float = Field(ge=0.0, le=100.0)
    intent_match_score: float = Field(default=0.0, ge=0.0, le=10.0)
    visual_score: float = Field(default=0.0, ge=0.0, le=10.0)
    audio_score: float = Field(default=0.0, ge=0.0, le=10.0)
    virality_score: float = Field(default=0.0, ge=0.0, le=10.0)
    standalone_approved: bool = True
    is_passive_react: bool = False
    streamer_active_ratio: float = 1.0
    wide_action: bool = False
    hook_caption: str = ""
    funny_moment_timestamp: Optional[str] = None
    visual_description: str = ""
    transcription: str = ""
    proof_of_humor: str = ""
    hook_strength: str = ""
    shareability_reason: str = ""
    webcam: WebcamRegion = Field(default_factory=WebcamRegion)
    words: List[TranscriptWord] = Field(default_factory=list)
    # Where the clip peaks, in seconds of the source video
    payoff_time: Optional[float] = None
    chat_peak_time: Optional[float] = None
    replay_peak_time: Optional[float] = None
    chat_emotes: List[str] = Field(default_factory=list)


class ClipResult(BaseModel):
    clip: RankedClip
    local_path: str
    thumbnail_path: Optional[str] = None
    duration_seconds: float
    file_size_bytes: int
    r2_key: Optional[str] = None
    thumbnail_r2_key: Optional[str] = None


class CandidateEvalRecord(BaseModel):
    candidate_id: int
    start_time: float
    end_time: float
    peak_time: Optional[float] = None
    chat_zscore: float = 0.0
    top_emotes: List[str] = Field(default_factory=list)
    transcript_text: str = ""
    overall_score: Optional[float] = None
    confidence: Optional[float] = None
    intent_match_score: Optional[float] = None
    standalone_approved: Optional[bool] = None
    proof_of_humor: str = ""
    decision: str = "pending"  # selected | rejected_by_gate | not_verified


class PipelineEvalReport(BaseModel):
    vod_id: str
    vod_title: str
    preset: str
    custom_prompt: str = ""
    ai_mode: str
    total_chat_messages: int = 0
    total_hype_moments: int = 0
    candidates_evaluated: int = 0
    clips_passed_gate: int = 0
    avg_selected_score: float = 0.0
    avg_selected_confidence: float = 0.0
    # False when only parts of the video were transcribed, so the transcript must not be reused
    transcript_covers_video: bool = False
    candidates: List[CandidateEvalRecord] = Field(default_factory=list)


class PipelineProgress(BaseModel):
    stage: str
    percent: int = Field(ge=0, le=100)
    message: str
