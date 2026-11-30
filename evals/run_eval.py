#!/usr/bin/env python3
"""
Golden AI Clip Quality Evaluation Harness.

Usage:
  .venv/bin/python evals/run_eval.py               # Fast $0 offline signal + triage check
  .venv/bin/python evals/run_eval.py --live        # Live Gemini text-judge scoring on golden cases
  .venv/bin/python evals/run_eval.py --with-video  # Cache 360p segments & run multimodal video+audio eval
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402
from google import genai  # noqa: E402
from google.genai import types  # noqa: E402
from nltk.sentiment.vader import SentimentIntensityAnalyzer  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from core.config import get_settings  # noqa: E402
from core.hype import score_twitch_message  # noqa: E402
from core.ingest import extract_hls_segment, fetch_vod_metadata  # noqa: E402
from core.models import CandidateWindow, PromptPreset, VodMetadata  # noqa: E402
from core.ranker import _verify_single_candidate, build_intent_prompt  # noqa: E402

CASES_PATH = Path(__file__).parent / "golden_cases.json"
CACHE_DIR = Path(__file__).parent / ".cache"


class _EvalJudgment(BaseModel):
    overall_score: float = Field(ge=0.0, le=10.0)
    standalone_approved: bool
    reason: str


def run_offline_checks(cases: list[dict]) -> int:
    """Verify deterministic hype scoring and speech-presence checks ($0 AI cost)."""
    sia = SentimentIntensityAnalyzer()
    failures = 0

    for c in cases:
        emote_text = " ".join(c.get("top_emotes", []))
        _, emote_score, _ = score_twitch_message(emote_text, sia)
        has_speech = bool(c.get("transcript", "").strip())

        if c["expected_pass"] and not has_speech:
            print(f"[FAIL] {c['id']}: positive golden case missing transcript")
            failures += 1
        elif not c["expected_pass"] and c["id"] == "silent_afk_brb_dud" and has_speech:
            print(f"[FAIL] {c['id']}: silent dud should have empty transcript")
            failures += 1
        else:
            print(
                f"[PASS] {c['id']} (expected_pass={c['expected_pass']}, "
                f"z={c['chat_zscore']}, emote_score={emote_score:.2f})"
            )
    return failures


def run_live_llm_eval(cases: list[dict], min_pass_rate: float = 0.75) -> int:
    """Evaluate Gemini's ability to separate golden positive clips from golden duds."""
    load_dotenv()
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY required for --live eval")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    pos_scores: list[float] = []
    neg_scores: list[float] = []
    pos_passed = 0
    neg_rejected = 0

    for c in cases:
        preset = PromptPreset(c["preset"])
        intent = build_intent_prompt(preset)
        speech = c["transcript"].strip() or "(no speech detected)"
        prompt = f"""Evaluate if this Twitch clip candidate should pass the quality gate.

USER INTENT: {intent}
CHAT SIGNAL: z={c['chat_zscore']}, emotes={c['top_emotes']}
TRANSCRIPT: "{speech}"

Score 0-10 and set standalone_approved=true ONLY if it is genuinely entertaining/funny standalone without needing stream context.
"""
        resp = client.models.generate_content(
            model=settings.GEMINI_STANDARD_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_EvalJudgment,
                temperature=0.1,
            ),
        )
        res = _EvalJudgment.model_validate_json(resp.text)
        passed_gate = res.standalone_approved and res.overall_score >= 6.0

        if c["expected_pass"]:
            pos_scores.append(res.overall_score)
            if passed_gate:
                pos_passed += 1
        else:
            neg_scores.append(res.overall_score)
            if not passed_gate:
                neg_rejected += 1

        status = "OK" if passed_gate == c["expected_pass"] else "MISMATCH"
        print(
            f"[{status}] {c['id']}: expected={c['expected_pass']} | "
            f"got={passed_gate} (score={res.overall_score:.1f}) -> {res.reason}"
        )

    pos_rate = pos_passed / max(1, len(pos_scores))
    neg_rate = neg_rejected / max(1, len(neg_scores))
    avg_pos = sum(pos_scores) / max(1, len(pos_scores))
    avg_neg = sum(neg_scores) / max(1, len(neg_scores))
    separation = avg_pos - avg_neg

    print(
        f"\n=== Golden Eval Summary ===\n"
        f"Positive Pass Rate:      {pos_passed}/{len(pos_scores)} ({pos_rate:.0%})\n"
        f"Negative Rejection Rate: {neg_rejected}/{len(neg_scores)} ({neg_rate:.0%})\n"
        f"Avg Pos vs Neg Score:    {avg_pos:.2f} vs {avg_neg:.2f} (delta={separation:+.2f})"
    )

    if pos_rate < min_pass_rate or neg_rate < min_pass_rate or separation < 2.0:
        return 1
    return 0


def run_video_eval(cases: list[dict], min_pass_rate: float = 0.75) -> int:
    """Cache 360p golden segments under evals/.cache/ and run _verify_single_candidate."""
    load_dotenv()
    settings = get_settings()
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY required for --with-video eval")

    video_cases = [c for c in cases if "start_time" in c and "end_time" in c]
    if not video_cases:
        print("[SKIP] No golden cases define start_time/end_time for --with-video eval.")
        return 0

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    vod_meta_cache: dict[str, VodMetadata] = {}
    pos_scores: list[float] = []
    neg_scores: list[float] = []
    pos_passed = 0
    neg_rejected = 0

    for idx, c in enumerate(video_cases):
        start_time = float(c["start_time"])
        end_time = float(c["end_time"])
        duration = max(5.0, end_time - start_time)
        vod_id = str(c["vod_id"])
        cache_path = CACHE_DIR / f"{c['id']}_{vod_id}_{int(start_time)}_{int(end_time)}_360p.mp4"

        if not cache_path.exists():
            if vod_id not in vod_meta_cache:
                vod_meta_cache[vod_id] = fetch_vod_metadata(vod_id)
            meta = vod_meta_cache[vod_id]
            stream_url = meta.hls_low_url or meta.hls_high_url
            if not stream_url:
                raise RuntimeError(f"No HLS stream URL available for VOD {vod_id}")
            extract_hls_segment(
                stream_url=stream_url,
                output_path=cache_path,
                start_time=start_time,
                duration=duration,
                reencode_low_res=True,
            )

        preset = PromptPreset(c["preset"])
        intent = build_intent_prompt(preset)
        cand = CandidateWindow(
            candidate_id=idx,
            start_time=start_time,
            end_time=end_time,
            reason=c.get("notes", "golden video eval"),
            transcript_text=c.get("transcript", ""),
            proxy_clip_path=str(cache_path),
        )
        ranked = _verify_single_candidate(
            cand=cand,
            intent=intent,
            model_name=settings.GEMINI_STANDARD_MODEL,
            api_key=settings.GEMINI_API_KEY,
        )
        score = ranked.overall_score if ranked else 0.0
        passed_gate = bool(ranked and ranked.standalone_approved and score >= 6.0)
        reason = ranked.proof_of_humor if ranked else "no result"

        if c["expected_pass"]:
            pos_scores.append(score)
            if passed_gate:
                pos_passed += 1
        else:
            neg_scores.append(score)
            if not passed_gate:
                neg_rejected += 1

        status = "OK" if passed_gate == c["expected_pass"] else "MISMATCH"
        print(
            f"[{status}] {c['id']} (video): expected={c['expected_pass']} | "
            f"got={passed_gate} (score={score:.1f}) -> {reason}"
        )

    pos_rate = pos_passed / max(1, len(pos_scores))
    neg_rate = neg_rejected / max(1, len(neg_scores))
    avg_pos = sum(pos_scores) / max(1, len(pos_scores))
    avg_neg = sum(neg_scores) / max(1, len(neg_scores))
    separation = avg_pos - avg_neg

    print(
        f"\n=== Golden Video Eval Summary ===\n"
        f"Positive Pass Rate:      {pos_passed}/{len(pos_scores)} ({pos_rate:.0%})\n"
        f"Negative Rejection Rate: {neg_rejected}/{len(neg_scores)} ({neg_rate:.0%})\n"
        f"Avg Pos vs Neg Score:    {avg_pos:.2f} vs {avg_neg:.2f} (delta={separation:+.2f})"
    )

    if pos_scores and pos_rate < min_pass_rate:
        return 1
    if neg_scores and neg_rate < min_pass_rate:
        return 1
    if pos_scores and neg_scores and separation < 2.0:
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TwitchVision Golden AI Eval Harness")
    parser.add_argument("--live", action="store_true", help="Run live Gemini scoring on golden cases")
    parser.add_argument(
        "--with-video",
        action="store_true",
        help="Cache 360p golden segments and run _verify_single_candidate on real video+audio",
    )
    args = parser.parse_args()

    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if args.with_video:
        return run_video_eval(cases)
    if args.live:
        return run_live_llm_eval(cases)
    return run_offline_checks(cases)


if __name__ == "__main__":
    raise SystemExit(main())
