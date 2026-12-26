from pathlib import Path
from unittest.mock import MagicMock, patch

from core.models import CandidateWindow, PromptPreset, RankedClip, TranscriptWord
from core.ranker import attach_words, discover_candidates_from_audio, verify_and_rank_clips


def _clip(cid: int, start: float = 100.0) -> RankedClip:
    return RankedClip(
        candidate_id=cid, start_time=start, end_time=start + 30.0, title="t", hook_text="h",
        overall_score=8.0, confidence=90.0, reason="r", preset_match=True, standalone_approved=True,
    )


def test_listening_turns_clock_times_into_video_times(tmp_path: Path):
    client = MagicMock()
    client.files.upload.return_value = MagicMock(state=None)
    reply = MagicMock(text='{"moments": [{"start": "02:00", "end": "02:40", "payoff": "02:30", '
                           '"match_score": 9, "reason": "rage"}, {"start": "99:00", "end": "99:30", "reason": "x"}]}')
    with (
        patch("core.ranker.get_settings", return_value=MagicMock(GEMINI_API_KEY="k", GEMINI_STANDARD_MODEL="m")),
        patch("core.ranker.genai.Client", return_value=client),
        patch("core.ranker._generate_with_fallback", return_value=reply),
    ):
        found = discover_candidates_from_audio(
            [(tmp_path / "a.mp3", 1800.0)], 1800, [], 7200.0, PromptPreset.FUNNIEST, custom_prompt="he rages",
        )
    assert len(found) == 1
    assert found[0].start_time == 1800 + 120 - 6
    assert found[0].end_time == 1800 + 160 + 6
    client.files.delete.assert_called_once()


def test_only_finalists_are_transcribed_and_muted_ones_drop_out():
    cands = [CandidateWindow(candidate_id=i, start_time=100.0 * i, end_time=100.0 * i + 40) for i in range(8)]
    asked: list[int] = []

    def add_words(batch):
        asked.extend(c.candidate_id for c in batch)
        return [c for c in batch if c.candidate_id != 0]

    def judge(cand, *_args, **_kwargs):
        return _clip(cand.candidate_id, cand.start_time)

    with (
        patch("core.ranker.get_settings", return_value=MagicMock(GEMINI_API_KEY="k")),
        patch("core.ranker._verify_single_candidate", side_effect=judge),
    ):
        ranked = verify_and_rank_clips(cands, preset=PromptPreset.FUNNIEST, max_clips=3, add_words=add_words)

    assert len(asked) == 4
    assert 0 not in [r.candidate_id for r in ranked]


def test_chosen_clip_gets_caption_words_inside_its_cuts():
    words = [TranscriptWord(word=f"w{i}.", start=100.0 + i, end=100.5 + i) for i in range(45)]
    cand = CandidateWindow(candidate_id=1, start_time=100.0, end_time=145.0, words=words)
    clip = _clip(1, start=105.0)
    attach_words(clip, cand, "30-60")
    assert clip.words
    assert cand.start_time <= clip.start_time < clip.end_time <= cand.end_time
