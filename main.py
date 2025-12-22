#!/usr/bin/env python3
"""
TwitchVision - AI-Powered TikTok Clip Generator from Twitch VODs

Automates the creation of vertical TikToks from Twitch VODs using:
- Twitch-Archiver for downloads
- NLTK/VADER for chat sentiment analysis
- Google Gemini for multimodal AI ranking
- FFmpeg for vertical 9:16 crop
"""
import sys
from pathlib import Path
from dotenv import load_dotenv

from pipeline.download import download_vod
from pipeline.sentiment import analyze_chat_sentiment
from pipeline.ai_ranker import ai_rank_all_candidates
from pipeline.render import render_vertical_clip
from models import ClipResult
from config import Config


def main():
    """Main entry point for TwitchVision CLI"""
    load_dotenv()

    if len(sys.argv) < 2:
        print("Usage: python main.py <VOD_URL>")
        print("\nExample:")
        print("  python main.py https://www.twitch.tv/videos/1234567890")
        print("  python main.py 1234567890")
        print("\nRequirements:")
        print("  - GEMINI_API_KEY environment variable must be set")
        print("  - ffmpeg and ffprobe must be installed")
        print("  - twitch-archiver must be installed")
        sys.exit(1)

    vod_url = sys.argv[1]

    # Validate configuration
    try:
        Config.validate()
    except ValueError as e:
        print(f"❌ Configuration error: {e}")
        print("\nPlease set GEMINI_API_KEY in your .env file or environment:")
        print("  export GEMINI_API_KEY='your-api-key-here'")
        sys.exit(1)

    print("=" * 70)
    print("🎬 TwitchVision - AI TikTok Clip Generator")
    print("=" * 70)
    print(f"📺 Processing VOD: {vod_url}\n")

    try:
        print("🚀 Starting pipeline...\n")
        print("=" * 70)

        # 1. Download VOD and chat
        video_path, chat_path, duration = download_vod(vod_url)

        # 2. Sentiment analysis
        hype_candidates = analyze_chat_sentiment(chat_path, duration)

        if not hype_candidates:
            print("❌ No hype moments detected in chat")
            print("\n💡 Try a VOD with more active chat interaction")
            sys.exit(1)

        # Display top candidate info
        top = hype_candidates[0]
        print(f"⭐ Top candidate: {top.start_time:.1f}s - {top.end_time:.1f}s")
        print(f"   Sentiment: {top.sentiment_score:.3f}, "
              f"Velocity: {top.chat_velocity:.2f} msg/s, "
              f"Score: {top.sentiment_score * 0.4 + min(top.chat_velocity / 5.0, 1.0) * 0.4 + top.peak_sentiment * 0.2:.3f}\n")

        # 3. AI ranks ALL candidates (agentic component)
        ranked_clips = ai_rank_all_candidates(video_path, hype_candidates)

        if not ranked_clips:
            print("❌ AI could not rank any clips")
            sys.exit(1)

        # Display enhanced AI rankings with proof
        print(f"\n📊 AI Rankings (Multi-Aspect Analysis):")
        for i, clip in enumerate(ranked_clips[:3], 1):
            print(f"\n  🏆 Clip #{i} - Overall Score: {clip.ai_score:.1f}/10 (Confidence: {clip.confidence:.0f}%)")
            print(f"      Time: {clip.moment.start_time:.0f}s - {clip.moment.end_time:.0f}s")
            print(f"      Standalone: {'✅ APPROVED' if clip.standalone_approved else '❌ REJECTED'}")
            print(f"\n      📊 Aspect Scores:")
            print(f"         Visual: {clip.visual_score:.1f}/10")
            print(f"         Audio: {clip.audio_score:.1f}/10")
            print(f"         Virality: {clip.virality_score:.1f}/10")
            if clip.funny_moment_timestamp:
                print(f"\n      🎯 Key Moment: {clip.funny_moment_timestamp}")
            if clip.visual_description:
                desc = clip.visual_description[:100] + '...' if len(clip.visual_description) > 100 else clip.visual_description
                print(f"      👁️  Visual: {desc}")
            if clip.transcription:
                quote = clip.transcription[:80] + '...' if len(clip.transcription) > 80 else clip.transcription
                print(f"      💬 Audio: \"{quote}\"")

        # 4. Render top 3 clips (only high-confidence ones)
        clips_to_render = [c for c in ranked_clips[:3] if c.confidence >= 70]
        if not clips_to_render:
            print(f"\n⚠️  No clips met 70% confidence threshold, rendering top {min(len(ranked_clips), 3)} anyway...")
            clips_to_render = ranked_clips[:3]

        print(f"\n🎬 Rendering {len(clips_to_render)} high-confidence clip{'s' if len(clips_to_render) > 1 else ''}...")
        final_clips = []
        for i, clip in enumerate(clips_to_render, 1):
            output_filename = f"clip_{i}_score_{clip.ai_score:.1f}_conf_{clip.confidence:.0f}.mp4"
            output_path = render_vertical_clip(
                video_path,
                clip.moment,
                output_filename,
                duration
            )
            final_clips.append(ClipResult(path=output_path, clip=clip))

        # Success summary
        print("=" * 70)
        print(f"\n✅ SUCCESS! Generated {len(final_clips)} TikTok clip{'s' if len(final_clips) > 1 else ''}\n")

        for i, result in enumerate(final_clips, 1):
            clip = result.clip
            print(f"📁 Clip #{i} Details:")
            print(f"   File: {Path(result.path).name}")
            print(f"   Duration: {clip.moment.end_time - clip.moment.start_time:.1f}s")
            print(f"   Format: {Config.OUTPUT_WIDTH}x{Config.OUTPUT_HEIGHT} (9:16 vertical)\n")

            print(f"📊 Multi-Aspect Analysis:")
            print(f"   Overall Score: {clip.ai_score:.1f}/10")
            print(f"   Confidence: {clip.confidence:.0f}%")
            print(f"   Visual Score: {clip.visual_score:.1f}/10")
            print(f"   Audio Score: {clip.audio_score:.1f}/10")
            print(f"   Virality Score: {clip.virality_score:.1f}/10")
            print(f"   Standalone: {'✅ Approved' if clip.standalone_approved else '❌ Rejected'}\n")

            print(f"📈 Chat Metrics:")
            print(f"   Sentiment Score: {clip.moment.sentiment_score:.3f} (-1 to 1)")
            print(f"   Chat Velocity: {clip.moment.chat_velocity:.2f} msgs/sec")
            print(f"   Peak Sentiment: {clip.moment.peak_sentiment:.3f}")
            print(f"   Message Count: {clip.moment.message_count}\n")

            print(f"🎯 Proof Requirements:")
            if clip.funny_moment_timestamp:
                print(f"   Key Moment: {clip.funny_moment_timestamp}")
            if clip.visual_description:
                print(f"   👁️  What's Happening: {clip.visual_description}")
            if clip.transcription:
                print(f"   💬 What's Being Said: \"{clip.transcription}\"")
            if clip.proof_of_humor:
                print(f"   😂 Why It's Funny: {clip.proof_of_humor}")
            if clip.hook_strength:
                print(f"   🪝 Hook (First 3s): {clip.hook_strength}")
            if clip.shareability_reason:
                print(f"   🔄 Why Shareable: {clip.shareability_reason}")
            print()

            if i < len(final_clips):
                print("-" * 70 + "\n")

        print("\n🎉 Ready to upload to TikTok!")
        print("=" * 70)

    except KeyboardInterrupt:
        print("\n⚠️  Interrupted by user")
        sys.exit(130)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
