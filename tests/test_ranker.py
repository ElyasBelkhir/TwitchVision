"""Regression tests for AI ranker: ID binding, Gemini file cleanup, and 503 fallback."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.models import (
    AIMode,
    CandidateWindow,
    PromptPreset,
    TranscriptSegment,
    TranscriptWord,
    WebcamQuadrant,
)
from core.ranker import (
    _generate_with_fallback,
    _resolve_trim,
    _SingleClipEvalSchema,
    _webcam_from_eval,
    discover_candidates_from_map,
    peak_window,
    snap_trim_to_words,
    triage_candidates_by_transcript,
    verify_and_rank_clips,
)


def _fake_eval_json(score: float, caption: str) -> str:
    return (
        f'{{"overall_score": {score}, "confidence": 90.0, "intent_match_score": {score}, '
        f'"visual_score": {score}, "audio_score": {score}, "virality_score": {score}, '
        f'"standalone_approved": true, "trim_start_offset_sec": 1.0, "trim_end_offset_sec": 22.0, '
        f'"hook_caption": "{caption}", "funny_moment_timestamp": "0:05", '
        f'"visual_description": "desc", "transcription": "speech", '
        f'"proof_of_humor": "reason for {caption}", "hook_strength": "hook", '
        f'"shareability_reason": "share", "webcam_quadrant": "top_left"}}'
    )


def test_verify_and_rank_binds_candidate_ids_and_cleans_up_files(tmp_path):
    p0 = tmp_path / "proxy_0.mp4"
    p1 = tmp_path / "proxy_1.mp4"
    p0.write_bytes(b"fake0")
    p1.write_bytes(b"fake1")

    c0 = CandidateWindow(
        candidate_id=10, start_time=100.0, end_time=135.0,
        transcript_text="violin broke", proxy_clip_path=str(p0),
    )
    c1 = CandidateWindow(
        candidate_id=25, start_time=500.0, end_time=535.0,
        transcript_text="chair crashed", proxy_clip_path=str(p1),
    )

    deleted_names = []

    def fake_upload(file):
        return SimpleNamespace(name=f"files/{file}", state=SimpleNamespace(name="ACTIVE"))

    def fake_delete(name):
        deleted_names.append(name)

    def fake_generate(model, contents, config):
        prompt_text = contents[1]
        if "violin broke" in prompt_text:
            return SimpleNamespace(text=_fake_eval_json(8.5, "Violin broke"))
        return SimpleNamespace(text=_fake_eval_json(9.2, "Chair crashed"))

    fake_client = MagicMock()
    fake_client.files.upload.side_effect = fake_upload
    fake_client.files.delete.side_effect = fake_delete
    fake_client.models.generate_content.side_effect = fake_generate

    with patch("core.ranker.get_settings", return_value=SimpleNamespace(
        GEMINI_API_KEY="test-key",
        GEMINI_STANDARD_MODEL="gemini-3.5-flash-lite",
        GEMINI_PRO_MODEL="gemini-3.5-flash",
    )), patch("core.ranker.genai.Client", return_value=fake_client):
        ranked = verify_and_rank_clips([c0, c1], preset=PromptPreset.FUNNIEST, ai_mode=AIMode.STANDARD)

    assert len(ranked) == 2
    by_cid = {r.candidate_id: r for r in ranked}
    assert by_cid[10].hook_caption == "Violin broke"
    assert by_cid[25].hook_caption == "Chair crashed"
    assert ranked[0].candidate_id == 25  # higher score ranked first
    # first pass for both, then a second look at both finalists
    assert len(deleted_names) == 4


def test_verify_cleans_up_gemini_file_even_on_error(tmp_path):
    p0 = tmp_path / "proxy_err.mp4"
    p0.write_bytes(b"fake")
    c0 = CandidateWindow(
        candidate_id=1, start_time=0.0, end_time=30.0,
        transcript_text="test", proxy_clip_path=str(p0),
    )

    deleted = []
    fake_client = MagicMock()
    fake_client.files.upload.return_value = SimpleNamespace(
        name="files/err1", state=SimpleNamespace(name="ACTIVE")
    )
    fake_client.files.delete.side_effect = lambda name: deleted.append(name)
    fake_client.models.generate_content.side_effect = RuntimeError("API failure")

    with patch("core.ranker.get_settings", return_value=SimpleNamespace(
        GEMINI_API_KEY="test-key",
        GEMINI_STANDARD_MODEL="gemini-3.5-flash-lite",
        GEMINI_PRO_MODEL="gemini-3.5-flash",
    )), patch("core.ranker.genai.Client", return_value=fake_client):
        try:
            verify_and_rank_clips([c0], preset=PromptPreset.FUNNIEST)
        except RuntimeError:
            pass

    assert deleted == ["files/err1"]


def test_generate_with_fallback_retries_503():
    calls = []

    def fake_gen(model, contents, config):
        calls.append(model)
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("503 UNAVAILABLE")
        return SimpleNamespace(text="ok")

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = fake_gen

    with patch("core.ranker.time.sleep", return_value=None):
        res = _generate_with_fallback(
            client=fake_client,
            primary_model="gemini-3.5-flash-lite",
            contents=["hi"],
            config=MagicMock(),
        )
    assert res.text == "ok"
    assert "gemini-3.1-flash-lite" in calls


def test_triage_candidates_pads_if_fewer_returned():
    cands = [
        CandidateWindow(candidate_id=i, start_time=i * 40.0, end_time=i * 40.0 + 30.0, transcript_text=f"txt {i}")
        for i in range(8)
    ]
    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = SimpleNamespace(text='{"selected_ids": [5, 2]}')

    with patch("core.ranker.get_settings", return_value=SimpleNamespace(
        GEMINI_API_KEY="test-key",
        GEMINI_STANDARD_MODEL="gemini-3.5-flash-lite",
    )), patch("core.ranker.genai.Client", return_value=fake_client):
        picked = triage_candidates_by_transcript(cands, preset=PromptPreset.FUNNIEST, top_k=4)

    assert len(picked) == 4
    assert [c.candidate_id for c in picked[:2]] == [5, 2]


def test_snap_trim_to_words_prevents_mid_word_cuts():
    words = [
        TranscriptWord(word="No", start=101.0, end=101.4),
        TranscriptWord(word="way", start=101.5, end=102.0),
        TranscriptWord(word="bro", start=120.2, end=120.8),
    ]
    # abs_start=101.2 is mid-"No", abs_end=120.5 is mid-"bro"
    s, e = snap_trim_to_words(words, abs_start=101.2, abs_end=120.5)
    assert s == 100.75
    assert e == 121.25

    # Empty words still respects min_dur / max_dur
    s_empty, e_empty = snap_trim_to_words([], abs_start=10.0, abs_end=15.0, min_dur=14.0, max_dur=45.0)
    assert s_empty == 10.0
    assert e_empty == 24.0


def test_verify_populates_react_wide_fields_and_word_timestamps(tmp_path):
    p0 = tmp_path / "proxy_react.mp4"
    p0.write_bytes(b"fake")
    c0 = CandidateWindow(
        candidate_id=7,
        start_time=100.0,
        end_time=135.0,
        transcript_text="watch this",
        words=[TranscriptWord(word="watch", start=102.4, end=102.8)],
        proxy_clip_path=str(p0),
    )

    seen_prompts = []

    def fake_generate(model, contents, config):
        seen_prompts.append(contents[1])
        return SimpleNamespace(
            text=(
                '{"overall_score": 8.0, "confidence": 85.0, "intent_match_score": 8.0, '
                '"visual_score": 8.0, "audio_score": 8.0, "virality_score": 8.0, '
                '"standalone_approved": true, "is_passive_react": true, '
                '"streamer_active_ratio": 0.2, "wide_action": true, '
                '"trim_start_offset_sec": 2.0, "trim_end_offset_sec": 24.0, '
                '"hook_caption": "Wide react", "funny_moment_timestamp": "0:05", '
                '"visual_description": "desc", "transcription": "watch", '
                '"proof_of_humor": "reason", "hook_strength": "hook", '
                '"shareability_reason": "share", "webcam_quadrant": "top_left"}'
            )
        )

    fake_client = MagicMock()
    fake_client.files.upload.return_value = SimpleNamespace(
        name="files/r7", state=SimpleNamespace(name="ACTIVE")
    )
    fake_client.models.generate_content.side_effect = fake_generate

    with patch("core.ranker.get_settings", return_value=SimpleNamespace(
        GEMINI_API_KEY="test-key",
        GEMINI_STANDARD_MODEL="gemini-3.5-flash-lite",
        GEMINI_PRO_MODEL="gemini-3.5-flash",
    )), patch("core.ranker.genai.Client", return_value=fake_client):
        ranked = verify_and_rank_clips([c0], preset=PromptPreset.FUNNIEST, ai_mode=AIMode.STANDARD)

    assert len(ranked) == 1
    assert "[00:02.4] watch" in seen_prompts[0]
    assert ranked[0].is_passive_react is True
    assert ranked[0].streamer_active_ratio == 0.2
    assert ranked[0].wide_action is True


def test_verify_gives_finalists_a_second_look_in_standard_mode(tmp_path):
    cands = []
    for cid, txt in [(1, "border1"), (2, "border2"), (3, "border3"), (4, "passive")]:
        p = tmp_path / f"proxy_{cid}.mp4"
        p.write_bytes(b"fake")
        cands.append(
            CandidateWindow(
                candidate_id=cid,
                start_time=cid * 50.0,
                end_time=cid * 50.0 + 35.0,
                transcript_text=txt,
                proxy_clip_path=str(p),
            )
        )

    model_calls = []

    def fake_generate(model, contents, config):
        prompt = contents[1]
        model_calls.append((model, prompt))
        if model == "gemini-3.5-flash":
            return SimpleNamespace(text=_fake_eval_json(8.8, "Pro upgraded"))
        if "border1" in prompt:
            return SimpleNamespace(text=_fake_eval_json(6.0, "b1"))
        if "border2" in prompt:
            return SimpleNamespace(text=_fake_eval_json(7.0, "b2"))
        if "border3" in prompt:
            return SimpleNamespace(text=_fake_eval_json(6.5, "b3"))
        # passive react should NOT be escalated
        return SimpleNamespace(
            text=(
                '{"overall_score": 6.8, "confidence": 80.0, "intent_match_score": 6.8, '
                '"visual_score": 6.8, "audio_score": 6.8, "virality_score": 6.8, '
                '"standalone_approved": true, "is_passive_react": true, '
                '"streamer_active_ratio": 0.1, "wide_action": false, '
                '"trim_start_offset_sec": 1.0, "trim_end_offset_sec": 22.0, '
                '"hook_caption": "passive", "funny_moment_timestamp": "0:05", '
                '"visual_description": "desc", "transcription": "speech", '
                '"proof_of_humor": "reason", "hook_strength": "hook", '
                '"shareability_reason": "share", "webcam_quadrant": "top_left"}'
            )
        )

    fake_client = MagicMock()
    fake_client.files.upload.return_value = SimpleNamespace(
        name="files/esc", state=SimpleNamespace(name="ACTIVE")
    )
    fake_client.models.generate_content.side_effect = fake_generate

    with patch("core.ranker.get_settings", return_value=SimpleNamespace(
        GEMINI_API_KEY="test-key",
        GEMINI_STANDARD_MODEL="gemini-3.5-flash-lite",
        GEMINI_PRO_MODEL="gemini-3.5-flash",
    )), patch("core.ranker.genai.Client", return_value=fake_client):
        ranked = verify_and_rank_clips(cands, preset=PromptPreset.FUNNIEST, ai_mode=AIMode.STANDARD)

    pro_calls = [p for m, p in model_calls if m == "gemini-3.5-flash"]
    assert len(pro_calls) == 3
    assert all('"passive"' not in p for p in pro_calls)
    for name in ("border1", "border2", "border3"):
        assert any(f'"{name}"' in p for p in pro_calls)
    assert len(ranked) == 4


def _eval(**kwargs):
    base = dict(
        overall_score=8, confidence=90, intent_match_score=8, visual_score=8, audio_score=8,
        virality_score=8, standalone_approved=True, trim_start_offset_sec=0, trim_end_offset_sec=0,
    )
    return _SingleClipEvalSchema(**{**base, **kwargs})


def _words(*spans):
    return [TranscriptWord(word=w, start=a, end=b) for w, a, b in spans]


def test_peak_window_leaves_room_for_setup():
    assert peak_window(100.0, 600.0, "30-60") == (55.0, 118.0)
    assert peak_window(10.0, 600.0, "15-30") == (0.0, 22.0)
    # A replay peak has no chat lag, so it sits in the middle
    assert peak_window(100.0, 600.0, "30-60", is_replay_peak=True) == (68.5, 131.5)


def test_trim_keeps_the_payoff_and_the_asked_for_length():
    cand = CandidateWindow(candidate_id=1, start_time=1000.0, end_time=1063.0)
    # Judge cut off before the payoff: the cut is stretched to include it
    start, end = _resolve_trim(
        cand, _eval(trim_start_offset_sec=5, trim_end_offset_sec=35, payoff_offset_sec=45), "30-60"
    )
    assert start <= 1005.0 and end >= 1046.5
    # Too short for 30-60s: more setup is added
    start, end = _resolve_trim(
        cand, _eval(trim_start_offset_sec=30, trim_end_offset_sec=40, payoff_offset_sec=36), "30-60"
    )
    assert end - start >= 24.0 and end >= 1037.5
    # Unusable cut: built around the payoff, not the start of the window
    start, end = _resolve_trim(cand, _eval(payoff_offset_sec=50), "15-30")
    assert start > 1030.0 and end >= 1051.5


def test_snap_starts_and_ends_on_sentences():
    words = _words(
        ("Okay.", 10.0, 10.4), ("so", 10.5, 10.7), ("watch", 10.8, 11.1), ("this", 11.2, 11.5),
        ("no", 30.0, 30.2), ("way", 30.3, 30.6), ("bro.", 30.7, 31.0), ("anyway", 31.1, 31.6),
    )
    start, end = snap_trim_to_words(words, abs_start=11.0, abs_end=30.25)
    assert start == 10.4  # start of the sentence, not mid-phrase
    assert end == 31.1  # finishes the sentence without running into the next word


def test_webcam_box_is_converted_from_gemini_grid():
    cam = _webcam_from_eval(_eval(webcam_quadrant="top_left", webcam_box_2d=[0, 20, 300, 260]))
    assert (cam.x, cam.y, round(cam.w, 2), cam.h) == (0.02, 0.0, 0.24, 0.3)
    full = _webcam_from_eval(_eval(webcam_quadrant="center_cam", webcam_box_2d=[0, 0, 1000, 1000]))
    assert full.quadrant == WebcamQuadrant.NONE


def test_discovery_reads_the_whole_video_and_drops_repeats():
    segments = [
        TranscriptSegment(start=float(t), end=t + 5.0, text=f"line {t}") for t in range(0, 9000, 30)
    ]
    prompts = []

    def fake_generate(model, contents, config):
        prompts.append(contents)
        start = float(contents.split("from ")[1].split("s to")[0])
        item = (
            f'{{"start_time": {start + 100}, "end_time": {start + 140}, "payoff_time": {start + 130}, '
            f'"match_score": 8, "reason": "r"}}'
        )
        return SimpleNamespace(text=f'{{"candidates": [{item}, {item}]}}')

    client = MagicMock()
    client.models.generate_content.side_effect = fake_generate
    with patch("core.ranker.get_settings", return_value=SimpleNamespace(
        GEMINI_API_KEY="k", GEMINI_STANDARD_MODEL="m"
    )), patch("core.ranker.genai.Client", return_value=client):
        windows = discover_candidates_from_map(
            segments, [], 9000.0, PromptPreset.CUSTOM, "when he talks about chess", max_candidates=16
        )

    assert len(prompts) == 4
    assert any("line 8970" in p for p in prompts)
    assert all("when he talks about chess" in p for p in prompts)
    assert len(windows) == 4  # the repeated proposal in each slice is dropped
