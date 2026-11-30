#!/usr/bin/env python3
"""
Updated TwitchVision CLI using the cost-optimized core/ pipeline.
"""
import argparse
from pathlib import Path

from dotenv import load_dotenv

from core.models import AIMode, PipelineProgress, PromptPreset, ScanMode
from core.pipeline import run_clipping_pipeline


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="TwitchVision - AI Clip Generator")
    parser.add_argument("vod", help="Twitch VOD URL or numeric VOD ID")
    parser.add_argument(
        "--preset",
        choices=[p.value for p in PromptPreset],
        default=PromptPreset.FUNNIEST.value,
    )
    parser.add_argument("--prompt", default="", help="Custom freeform clipping prompt")
    parser.add_argument(
        "--ai-mode",
        choices=[m.value for m in AIMode],
        default=AIMode.STANDARD.value,
    )
    parser.add_argument(
        "--scan-mode",
        choices=[s.value for s in ScanMode],
        default=ScanMode.PRESET_HYPE.value,
    )
    parser.add_argument("--max-clips", type=int, default=3)
    parser.add_argument("--no-captions", action="store_true")
    parser.add_argument("--lookback-minutes", type=int, default=None, help="Scan only last N minutes (great for live streams)")
    parser.add_argument("--output-dir", default=None, help="Custom output directory")
    args = parser.parse_args()

    def on_progress(p: PipelineProgress) -> None:
        print(f"[{p.percent:3d}%] {p.stage}: {p.message}")

    meta, results, _, eval_report = run_clipping_pipeline(
        vod_url_or_id=args.vod,
        preset=PromptPreset(args.preset),
        custom_prompt=args.prompt,
        ai_mode=AIMode(args.ai_mode),
        scan_mode=ScanMode(args.scan_mode),
        max_clips=args.max_clips,
        enable_captions=not args.no_captions,
        lookback_minutes=args.lookback_minutes,
        output_dir=Path(args.output_dir) if args.output_dir else None,
        progress_cb=on_progress,
    )

    print(
        f"\nEval Summary: verified={eval_report.candidates_evaluated}, "
        f"passed_gate={eval_report.clips_passed_gate}, "
        f"avg_score={eval_report.avg_selected_score}/10, "
        f"avg_conf={eval_report.avg_selected_confidence}%"
    )
    print(f"Done! VOD '{meta.title}' -> {len(results)} clips:")
    for item in results:
        print(
            f"  #{item.clip.rank} [{item.clip.overall_score:.1f}/10 | conf={item.clip.confidence:.0f}%] "
            f"{item.local_path} ({item.duration_seconds:.1f}s) - {item.clip.hook_caption}"
        )
        if item.clip.proof_of_humor:
            print(f"      Why: {item.clip.proof_of_humor}")


if __name__ == "__main__":
    main()
