"""
Sentiment Analysis Pipeline
Uses NLTK VADER to analyze Twitch chat and detect hype moments
"""
import json
import nltk
from nltk.sentiment.vader import SentimentIntensityAnalyzer
import numpy as np
from typing import List
from pathlib import Path

from models import ChatMessage, HypeMoment
from config import Config


# Download VADER lexicon on first import
try:
    nltk.data.find('sentiment/vader_lexicon.zip')
except LookupError:
    nltk.download('vader_lexicon', quiet=True)


def analyze_chat_sentiment(chat_path: str, vod_duration: float) -> List[HypeMoment]:
    """
    Analyzes Twitch chat sentiment to detect hype moments.

    This is the main entry point for sentiment analysis. It parses chat,
    runs VADER sentiment analysis, and detects hype spikes.

    Args:
        chat_path: Path to chat JSON file
        vod_duration: Total VOD duration in seconds

    Returns:
        List of HypeMoment objects ranked by hype score
    """
    # Initialize VADER sentiment analyzer
    sia = SentimentIntensityAnalyzer()

    # Parse chat JSON with sentiment
    messages = parse_chat_file(chat_path, sia)

    print(f"📊 Analyzed {len(messages)} chat messages")

    # Detect hype moments using sliding window algorithm
    hype_moments = detect_sentiment_spikes(
        messages=messages,
        window_size=Config.SENTIMENT_WINDOW_SIZE,
        step_size=Config.SENTIMENT_STEP_SIZE,
        min_messages=Config.MIN_MESSAGES_PER_WINDOW,
        sentiment_threshold=Config.SENTIMENT_THRESHOLD,
        min_velocity=Config.MIN_CHAT_VELOCITY,
        vod_duration=vod_duration
    )

    print(f"🎯 Found {len(hype_moments)} hype moments")

    if not hype_moments:
        return []

    # Sort by hype score (best first)
    hype_moments.sort(key=lambda m: calculate_hype_score(m), reverse=True)

    return hype_moments


def parse_chat_file(chat_path: str, sia: SentimentIntensityAnalyzer) -> List[ChatMessage]:
    """
    Parses Twitch chat JSON and calculates sentiment for each message.

    The verbose_chat.json format from twitch-archiver has structure:
    [
        {
            "contentOffsetSeconds": float,
            "commenter": {"displayName": str},
            "message": {"fragments": [{"text": str}]}
        },
        ...
    ]

    Args:
        chat_path: Path to chat JSON file
        sia: VADER SentimentIntensityAnalyzer instance

    Returns:
        List of ChatMessage objects with sentiment scores
    """
    with open(chat_path, 'r', encoding='utf-8') as f:
        chat_data = json.load(f)

    messages = []

    # chat_data is a list of comment objects
    comments = chat_data if isinstance(chat_data, list) else chat_data.get('comments', [])

    for msg in comments:
        try:
            # Extract timestamp (contentOffsetSeconds in verbose_chat.json)
            timestamp = msg.get('contentOffsetSeconds', msg.get('content_offset_seconds', 0))

            # Extract username
            commenter = msg.get('commenter', {})
            username = commenter.get('displayName', commenter.get('display_name', 'Unknown'))

            # Extract message text from fragments
            message_obj = msg.get('message', {})
            fragments = message_obj.get('fragments', [])

            # Concatenate all fragment texts
            if fragments:
                text = ' '.join(frag.get('text', '') for frag in fragments)
            else:
                # Fallback for simpler formats
                text = message_obj.get('body', '')

            # Skip empty messages
            if not text or not text.strip():
                continue

            # Calculate sentiment using VADER
            sentiment_scores = sia.polarity_scores(text)
            sentiment = sentiment_scores['compound']  # -1 to 1

            messages.append(ChatMessage(
                timestamp=float(timestamp),
                username=username,
                text=text,
                sentiment=sentiment
            ))

        except Exception as e:
            # Skip malformed messages
            continue

    # Sort by timestamp to ensure chronological order
    messages.sort(key=lambda m: m.timestamp)

    return messages


def detect_sentiment_spikes(
    messages: List[ChatMessage],
    window_size: int = 30,
    step_size: int = 5,
    min_messages: int = 15,
    sentiment_threshold: float = 0.3,
    min_velocity: float = 0.5,
    vod_duration: float = None
) -> List[HypeMoment]:
    """
    Sliding window algorithm to detect sentiment spikes in chat.

    Strategy:
    1. Create overlapping windows (window_size seconds, step_size apart)
    2. For each window, calculate:
       - Average sentiment (mean of VADER compound scores)
       - Message velocity (messages per second)
       - Peak sentiment (highest individual message)
       - Total message count
    3. Filter windows by thresholds (sentiment, velocity, message count)
    4. Merge overlapping/adjacent windows
    5. Return ranked hype moments

    Args:
        messages: List of ChatMessage objects
        window_size: Window duration in seconds (default: 30)
        step_size: Seconds between window starts (default: 5)
        min_messages: Minimum messages required in window (default: 15)
        sentiment_threshold: Minimum average sentiment (default: 0.3)
        min_velocity: Minimum messages/second (default: 0.5)
        vod_duration: Total VOD duration in seconds

    Returns:
        List of merged and ranked HypeMoment objects
    """
    if not messages or not vod_duration:
        return []

    hype_moments = []

    # Slide window across VOD timeline
    start_time = 0
    while start_time + window_size <= vod_duration:
        end_time = start_time + window_size

        # Get messages in current window
        window_messages = [
            m for m in messages
            if start_time <= m.timestamp < end_time
        ]

        # Check minimum activity threshold
        if len(window_messages) < min_messages:
            start_time += step_size
            continue

        # Calculate window metrics
        sentiments = [m.sentiment for m in window_messages]
        avg_sentiment = np.mean(sentiments)
        peak_sentiment = np.max(sentiments)
        chat_velocity = len(window_messages) / window_size

        # Filter by thresholds (positive sentiment + active chat)
        if avg_sentiment >= sentiment_threshold and chat_velocity >= min_velocity:
            hype_moments.append(HypeMoment(
                start_time=start_time,
                end_time=end_time,
                sentiment_score=avg_sentiment,
                chat_velocity=chat_velocity,
                peak_sentiment=peak_sentiment,
                message_count=len(window_messages)
            ))

        start_time += step_size

    # Merge overlapping windows to avoid duplicate clips
    merged_moments = merge_overlapping_windows(hype_moments)

    return merged_moments


def merge_overlapping_windows(moments: List[HypeMoment]) -> List[HypeMoment]:
    """
    Merges overlapping or adjacent hype moments.

    When the sliding window finds multiple overlapping high-sentiment periods,
    this combines them into single continuous moments.

    Strategy:
    - Sort by start time
    - If moments overlap or are within 5 seconds, merge them
    - When merging: extend time range, average sentiments, max velocity/peak

    Args:
        moments: List of potentially overlapping HypeMoment objects

    Returns:
        List of merged HypeMoment objects
    """
    if not moments:
        return []

    # Sort by start time
    sorted_moments = sorted(moments, key=lambda m: m.start_time)
    merged = [sorted_moments[0]]

    for current in sorted_moments[1:]:
        last = merged[-1]

        # Check if overlapping or adjacent (within 5 seconds)
        if current.start_time <= last.end_time + 5:
            # Merge: extend end time, combine metrics
            merged[-1] = HypeMoment(
                start_time=last.start_time,
                end_time=max(last.end_time, current.end_time),
                sentiment_score=(last.sentiment_score + current.sentiment_score) / 2,
                chat_velocity=max(last.chat_velocity, current.chat_velocity),  # Keep highest
                peak_sentiment=max(last.peak_sentiment, current.peak_sentiment),
                message_count=last.message_count + current.message_count
            )
        else:
            # No overlap, add as separate moment
            merged.append(current)

    return merged


def calculate_hype_score(moment: HypeMoment) -> float:
    """
    Calculates composite hype score for ranking moments.

    Formula:
        score = (sentiment * w1) + (velocity_normalized * w2) + (peak * w3)

    Where:
        w1 = SCORE_SENTIMENT_WEIGHT (0.4)
        w2 = SCORE_VELOCITY_WEIGHT (0.4)
        w3 = SCORE_PEAK_WEIGHT (0.2)

    Velocity normalization: Divide by MAX_VELOCITY_NORM (5.0 msgs/sec)
    to scale it to 0-1 range comparable with sentiment.

    Args:
        moment: HypeMoment to score

    Returns:
        Composite score (higher = better candidate)
    """
    # Normalize velocity (cap at 1.0)
    velocity_normalized = min(moment.chat_velocity / Config.MAX_VELOCITY_NORM, 1.0)

    # Weighted composite score
    score = (
        moment.sentiment_score * Config.SCORE_SENTIMENT_WEIGHT +
        velocity_normalized * Config.SCORE_VELOCITY_WEIGHT +
        moment.peak_sentiment * Config.SCORE_PEAK_WEIGHT
    )

    return score
