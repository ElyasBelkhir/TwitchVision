"""
Data models for TwitchVision pipeline
Contains all dataclasses used throughout the system
"""
from dataclasses import dataclass
from typing import Optional


@dataclass
class ChatMessage:
    """Individual chat message with sentiment"""
    timestamp: float        # Seconds from VOD start
    username: str           # Twitch username
    text: str              # Message content
    sentiment: float       # VADER sentiment score (-1 to 1)


@dataclass
class HypeMoment:
    """Sentiment-detected candidate moment from chat analysis"""
    start_time: float       # Seconds from VOD start
    end_time: float         # Seconds from VOD start
    sentiment_score: float  # Average sentiment in window (-1 to 1)
    chat_velocity: float    # Messages per second
    peak_sentiment: float   # Highest sentiment in window
    message_count: int      # Total messages in window


@dataclass
class RankedClip:
    """AI-ranked clip with multi-aspect analysis and proof requirements"""
    moment: HypeMoment              # Original hype moment data

    # Overall scores
    ai_score: float                 # 1-10 overall score from AI
    confidence: float               # 0-100% confidence in this clip

    # Multi-aspect analysis
    visual_score: float             # 1-10 visual entertainment score
    audio_score: float              # 1-10 audio quality score
    standalone_approved: bool       # Can viewer understand without context?
    virality_score: float           # 1-10 viral potential score

    # Content details
    transcription: str              # Audio content (what was said)
    visual_description: str         # What's happening on screen
    funny_moment_timestamp: Optional[str] = None  # Exact moment (e.g., "0:05")

    # Proof requirements (force AI to justify)
    proof_of_humor: str = ""        # Specific evidence of why it's funny
    hook_strength: str = ""         # What grabs attention in first 3 seconds
    shareability_reason: str = ""   # Why someone would share this

    # Legacy fields
    ai_reasoning: str = ""          # Overall reasoning
    rank: int = 0                   # 1 = best, 2 = second best, etc.
    highlight_timestamp: Optional[str] = None  # Deprecated, use funny_moment_timestamp


@dataclass
class ClipResult:
    """Final exported clip with metadata"""
    path: str              # Path to rendered video file
    clip: RankedClip       # Associated ranked clip data
