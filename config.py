"""
Configuration for TwitchVision
Contains all tunable parameters for the pipeline
"""
import os
from pathlib import Path


class Config:
    # Paths
    DOWNLOAD_DIR = Path("./downloads")
    OUTPUT_DIR = Path("./output")

    # Sentiment Detection Thresholds
    SENTIMENT_WINDOW_SIZE = 30  # seconds
    SENTIMENT_STEP_SIZE = 5     # seconds between window starts
    MIN_MESSAGES_PER_WINDOW = 15
    SENTIMENT_THRESHOLD = 0.2   # VADER compound score (-1 to 1)
    MIN_CHAT_VELOCITY = 0.5     # messages/second

    # Clip Duration
    MIN_CLIP_DURATION = 15      # seconds
    MAX_CLIP_DURATION = 30      # seconds

    # Video Output Settings
    OUTPUT_WIDTH = 1080         # TikTok vertical width
    OUTPUT_HEIGHT = 1920        # TikTok vertical height
    VIDEO_BITRATE = "5M"        # High quality for TikTok
    AUDIO_BITRATE = "128k"
    FFMPEG_PRESET = "medium"    # encoding speed vs compression

    # Gemini Settings
    GEMINI_MODEL = "gemini-2.5-flash"
    MAX_CANDIDATES_TO_RANK = 10  # Max clips to send to AI for ranking

    # Hype Score Weights (should sum to 1.0)
    SCORE_SENTIMENT_WEIGHT = 0.4
    SCORE_VELOCITY_WEIGHT = 0.4
    SCORE_PEAK_WEIGHT = 0.2

    # Chat velocity normalization (msgs/sec considered "very high")
    MAX_VELOCITY_NORM = 5.0

    @classmethod
    def validate(cls):
        """Validate required configuration"""
        # Check environment variable directly (after .env is loaded)
        if not os.getenv("GEMINI_API_KEY"):
            raise ValueError(
                "GEMINI_API_KEY not set in environment. "
                "Please set it in .env or export it."
            )

        # Create directories if they don't exist
        cls.DOWNLOAD_DIR.mkdir(exist_ok=True)
        cls.OUTPUT_DIR.mkdir(exist_ok=True)
