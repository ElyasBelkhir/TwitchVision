"""
AI Ranker - Agentic Multimodal Ranking
Uses Google Gemini to rank ALL hype candidates and select the best clips

This is the "agentic" component - AI makes decisions by:
- Comparing multiple clips
- Analyzing audio + video together
- Providing scores and rankings
- Extracting transcriptions
"""
import os
import subprocess
import tempfile
import json
import re
from pathlib import Path
from typing import List, Dict
import time

import google.generativeai as genai

from models import HypeMoment, RankedClip
from config import Config


def ai_rank_all_candidates(
    video_path: str,
    candidates: List[HypeMoment],
    max_candidates: int = None
) -> List[RankedClip]:
    """
    AI evaluates ALL hype candidates and ranks them.

    More agentic than binary verification because AI:
    - Compares multiple clips
    - Provides scores and rankings
    - Analyzes audio + video together
    - Makes selection decisions

    Args:
        video_path: Path to full VOD
        candidates: All hype moments from sentiment analysis
        max_candidates: Max clips to send to AI (defaults to Config.MAX_CANDIDATES_TO_RANK)

    Returns:
        List of RankedClip objects sorted by AI score (best first)
    """
    if not candidates:
        return []

    if max_candidates is None:
        max_candidates = Config.MAX_CANDIDATES_TO_RANK

    # Limit candidates to avoid token/cost explosion
    # Sort by sentiment score * velocity (simple heuristic)
    top_candidates = sorted(
        candidates,
        key=lambda c: c.sentiment_score * c.chat_velocity,
        reverse=True
    )[:max_candidates]

    print(f"🤖 AI analyzing {len(top_candidates)} candidates...")

    # Configure Gemini
    Config.validate()  # Ensure API key is set
    genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

    # Extract clips for AI analysis
    extracted_clips = []
    for i, candidate in enumerate(top_candidates):
        duration = min(candidate.end_time - candidate.start_time, 30)
        clip_path = extract_temp_clip(
            video_path,
            candidate.start_time,
            duration
        )
        extracted_clips.append({
            'id': i,
            'path': clip_path,
            'candidate': candidate
        })

    try:
        # Upload all clips to Gemini
        print(f"   Uploading {len(extracted_clips)} clips to Gemini...")
        video_files = []
        for clip in extracted_clips:
            video_file = genai.upload_file(clip['path'])
            video_files.append(video_file)

        # Wait for all to process
        for video_file in video_files:
            while video_file.state.name == "PROCESSING":
                time.sleep(1)
                video_file = genai.get_file(video_file.name)

            if video_file.state.name == "FAILED":
                raise Exception(f"Gemini video processing failed for {video_file.name}")

        print(f"   Analyzing and ranking clips...")

        # Create ranking prompt
        prompt = create_ranking_prompt(extracted_clips)

        # Call Gemini with ALL clips at once
        model = genai.GenerativeModel(Config.GEMINI_MODEL)
        response = model.generate_content([*video_files, prompt])

        # Parse enhanced rankings
        rankings = parse_ranking_response(response.text)

        # Filter by confidence threshold
        MIN_CONFIDENCE = 70.0
        high_confidence_rankings = [
            r for r in rankings
            if r['confidence'] >= MIN_CONFIDENCE and r['standalone_approved']
        ]

        if not high_confidence_rankings:
            print(f"   ⚠️  No clips met confidence threshold ({MIN_CONFIDENCE}%)")
            # Fall back to all rankings if none pass threshold
            high_confidence_rankings = rankings

        # Create RankedClip objects with enhanced analysis
        ranked_clips = []
        for ranking in high_confidence_rankings:
            clip_data = extracted_clips[ranking['id']]
            ranked_clips.append(RankedClip(
                moment=clip_data['candidate'],

                # Overall scores
                ai_score=ranking['score'],
                confidence=ranking['confidence'],

                # Multi-aspect analysis
                visual_score=ranking['visual_score'],
                audio_score=ranking['audio_score'],
                standalone_approved=ranking['standalone_approved'],
                virality_score=ranking['virality_score'],

                # Content details
                transcription=ranking['transcription'],
                visual_description=ranking['visual_description'],
                funny_moment_timestamp=ranking['funny_moment_timestamp'],

                # Proof requirements
                proof_of_humor=ranking['proof_of_humor'],
                hook_strength=ranking['hook_strength'],
                shareability_reason=ranking['shareability_reason'],

                # Legacy fields
                ai_reasoning=ranking['reasoning'],
                rank=ranking['rank'],
                highlight_timestamp=ranking.get('highlight')
            ))

        # Sort by AI score (best first)
        ranked_clips.sort(key=lambda c: c.ai_score, reverse=True)

        # Update ranks to match sorted order
        for i, clip in enumerate(ranked_clips, 1):
            clip.rank = i

        return ranked_clips

    finally:
        # Cleanup temp files
        for clip in extracted_clips:
            try:
                Path(clip['path']).unlink()
            except:
                pass


def extract_temp_clip(
    video_path: str,
    start_time: float,
    duration: float
) -> str:
    """
    Extracts a temporary clip for Gemini to analyze.

    Uses FFmpeg to extract the exact time range without re-encoding
    (stream copy for speed).

    Args:
        video_path: Path to full VOD
        start_time: Start time in seconds
        duration: Duration in seconds

    Returns:
        Path to temporary clip file
    """
    # Create temp file
    temp_file = tempfile.NamedTemporaryFile(
        suffix='.mp4',
        delete=False,
        dir=Config.DOWNLOAD_DIR  # Use download dir to ensure space
    )
    temp_path = temp_file.name
    temp_file.close()

    # FFmpeg command: extract without re-encoding (fast)
    cmd = [
        "ffmpeg",
        "-y",  # Overwrite
        "-ss", str(start_time),
        "-i", video_path,
        "-t", str(duration),
        "-c", "copy",  # Stream copy (fast, no re-encode)
        "-avoid_negative_ts", "1",
        temp_path
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        raise Exception(f"FFmpeg clip extraction failed: {result.stderr}")

    return temp_path


def create_ranking_prompt(clips: List[Dict]) -> str:
    """
    Enhanced prompt with multi-aspect analysis and proof requirements.

    - Force AI to prove its reasoning with specific evidence
    - Multi-aspect scoring (visual, audio, standalone, virality)
    - Confidence scoring with minimum threshold
    - Timestamp citations for funny moments
    """
    prompt = f"""You are an expert TikTok clip curator with a critical eye for viral content.

TASK: Analyze {len(clips)} video clips with RIGOROUS multi-aspect evaluation.

⚠️ CRITICAL REQUIREMENT: You must PROVE your analysis with specific evidence.
Do not say "this is funny" - SHOW ME the exact moment and explain WHY.

CLIP METADATA:
"""

    for clip in clips:
        c = clip['candidate']
        duration = c.end_time - c.start_time
        prompt += f"""
Clip {clip['id']}:
- Duration: {duration:.1f}s
- Chat sentiment: {c.sentiment_score:.2f} (-1 to 1)
- Chat velocity: {c.chat_velocity:.1f} msgs/sec
- Peak sentiment: {c.peak_sentiment:.2f}
- Messages: {c.message_count}
"""

    prompt += """

ANALYSIS FRAMEWORK (for EACH clip):

1️⃣ VISUAL ANALYSIS (Score 1-10):
   - What's happening on screen? Be specific.
   - Describe the exact moment that's entertaining
   - Is there visual comedy, epic fail, or impressive play?
   - PROOF: Cite timestamp (MM:SS) of key visual moment

2️⃣ AUDIO ANALYSIS (Score 1-10):
   - Transcribe key dialogue/reactions (what's actually being SAID)
   - Does audio enhance or detract from visual?
   - Is there genuine laughter, excitement, or comedic delivery?
   - PROOF: Quote the specific funny/engaging line

3️⃣ STANDALONE CHECK (APPROVED/REJECTED):
   - Can a random TikTok user understand this WITHOUT context?
   - Is there an "inside joke" or "you had to be there" moment?
   - Does chat reaction match what's visible/audible?
   - PROOF: Explain why it IS or ISN'T self-contained

4️⃣ VIRALITY PREDICTION (Score 1-10):
   - Hook Strength: What grabs attention in first 3 seconds?
   - Shareability: Why would someone share this with friends?
   - TikTok Algorithm: Does this fit viral patterns?
   - PROOF: Cite specific shareable element

5️⃣ FINAL CONFIDENCE (0-100%):
   - Would YOU personally share this on TikTok?
   - How certain are you this will get views?
   - Overall score: Average of visual + audio + virality scores

RESPONSE FORMAT (JSON):
{
  "rankings": [
    {
      "id": 0,
      "rank": 1,
      "overall_score": 9.2,
      "confidence": 95,
      "visual_score": 9.5,
      "visual_description": "At 0:05, streamer's character falls off cliff in slow motion while he yells 'NOOOO'",
      "funny_moment_timestamp": "0:05",
      "audio_score": 9.0,
      "transcription": "NOOOO! I literally just said don't fall! Chat, I'm so done!",
      "standalone_approved": true,
      "standalone_reasoning": "Self-contained fail moment - viewer sees fall + hears reaction, needs no context",
      "virality_score": 9.0,
      "hook_strength": "Immediate visual of character falling grabs attention in first frame",
      "shareability_reason": "Relatable gaming fail with perfect timing between action and reaction",
      "proof_of_humor": "Comedic irony: says 'don't fall' then immediately falls. Timing is perfect."
    }
  ]
}

SCORING RUBRIC:
- 1-3: Not shareable, boring, or context-dependent
- 4-6: Decent but lacks viral elements
- 7-8: Good clip with clear entertainment value
- 9-10: Exceptional - would definitely go viral

⚠️ MINIMUM THRESHOLD: Only approve clips with:
- confidence ≥ 70%
- standalone_approved = true
- overall_score ≥ 7.0

CRITICAL RULES:
✓ Rank ALL clips (include every clip ID 0 through """ + str(len(clips)-1) + """)
✓ Be CRITICAL - most clips are NOT viral material
✓ PROVE every claim with specific timestamps/quotes/examples
✓ Transcribe actual dialogue, not summaries
✓ Cite exact timestamps in MM:SS format (e.g., "0:05" not "5 seconds")
✓ Reject context-dependent clips immediately

Provide ONLY the JSON response, no other text:"""

    return prompt


def parse_ranking_response(response_text: str) -> List[Dict]:
    """
    Parse AI's enhanced JSON ranking response with multi-aspect analysis.

    Returns list of dicts with all enhanced fields:
    - id, rank, overall_score, confidence
    - visual_score, visual_description, funny_moment_timestamp
    - audio_score, transcription
    - standalone_approved, standalone_reasoning
    - virality_score, hook_strength, shareability_reason, proof_of_humor
    """
    # Try to extract JSON from response
    json_match = re.search(r'```json\s*(\{.*?\})\s*```', response_text, re.DOTALL)
    if json_match:
        json_text = json_match.group(1)
    else:
        # Try to extract JSON block without markdown formatting
        json_match = re.search(r'(\{.*"rankings".*?\})', response_text, re.DOTALL)
        if json_match:
            json_text = json_match.group(1)
        else:
            # Fallback: try entire response
            json_text = response_text.strip()

    try:
        data = json.loads(json_text)
        rankings = data.get('rankings', [])

        # Validate and extract enhanced fields
        validated_rankings = []
        for r in rankings:
            # Required fields for enhanced analysis
            required_fields = ['id', 'overall_score', 'confidence']
            if not all(key in r for key in required_fields):
                continue

            # Build validated ranking with all enhanced fields
            validated = {
                'id': r['id'],
                'rank': r.get('rank', 0),
                'score': float(r.get('overall_score', r.get('score', 5.0))),  # Fallback to old 'score' field
                'confidence': float(r.get('confidence', 50.0)),

                # Visual analysis
                'visual_score': float(r.get('visual_score', 5.0)),
                'visual_description': r.get('visual_description', ''),
                'funny_moment_timestamp': r.get('funny_moment_timestamp'),

                # Audio analysis
                'audio_score': float(r.get('audio_score', 5.0)),
                'transcription': r.get('transcription', ''),

                # Standalone check
                'standalone_approved': r.get('standalone_approved', True),
                'standalone_reasoning': r.get('standalone_reasoning', ''),

                # Virality prediction
                'virality_score': float(r.get('virality_score', 5.0)),
                'hook_strength': r.get('hook_strength', ''),
                'shareability_reason': r.get('shareability_reason', ''),
                'proof_of_humor': r.get('proof_of_humor', ''),

                # Legacy fields for backward compatibility
                'reasoning': r.get('proof_of_humor', r.get('reasoning', '')),
                'highlight': r.get('funny_moment_timestamp', r.get('highlight'))
            }

            validated_rankings.append(validated)

        return validated_rankings

    except json.JSONDecodeError as e:
        # Fallback: basic parsing if JSON fails
        return parse_ranking_fallback(response_text)


def parse_ranking_fallback(response_text: str) -> List[Dict]:
    """
    Fallback parser if JSON parsing fails.

    Looks for patterns like:
    Clip 0: Score 9.5/10
    Reasoning: ...

    Returns basic rankings with whatever data can be extracted.
    """
    rankings = []
    lines = response_text.split('\n')

    current_clip = None
    for line in lines:
        # Look for clip ID
        clip_match = re.search(r'Clip\s+(\d+)', line, re.IGNORECASE)
        if clip_match:
            current_clip = {
                'id': int(clip_match.group(1)),
                'rank': 0,
                'score': 5.0,
                'reasoning': '',
                'transcription': ''
            }
            rankings.append(current_clip)

        # Look for score
        if current_clip:
            score_match = re.search(r'Score[:\s]+(\d+\.?\d*)', line, re.IGNORECASE)
            if score_match:
                current_clip['score'] = float(score_match.group(1))

            # Look for reasoning
            reason_match = re.search(r'Reasoning[:\s]+(.*)', line, re.IGNORECASE)
            if reason_match:
                current_clip['reasoning'] = reason_match.group(1).strip()

    # Assign ranks based on scores
    rankings.sort(key=lambda r: r['score'], reverse=True)
    for i, r in enumerate(rankings, 1):
        r['rank'] = i

    return rankings
