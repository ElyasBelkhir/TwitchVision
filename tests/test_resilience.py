"""Resilience tests for Whisper retries, invalid/muted media guards, and pipeline skipping."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import pytest
from groq import APIStatusError, BadRequestError, RateLimitError

from core.models import (
    AIMode,
    CandidateWindow,
    CaptionStyle,
    ChatMessage,
    HypeMoment,
    PromptPreset,
    RankedClip,
    ScanMode,
    TranscriptSegment,
    TranscriptWord,
    VodMetadata,
)
from core.pipeline import run_clipping_pipeline
from core.ranker import _ProposedInterval, _windows_from_proposals
from core.transcribe import (
    InvalidMediaError,
    TranscriptionQuotaError,
    _transcribe_single_chunk,
    transcribe_audio_file,
)


def _make_httpx_response(status_code: int, headers: dict | None = None) -> httpx.Response:
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/audio/transcriptions")
    return httpx.Response(status_code=status_code, headers=headers or {}, request=req)


def test_transcribe_rejects_tiny_file(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    tiny = tmp_path / "empty.mp3"
    tiny.write_bytes(b"\x00" * 128)

    with pytest.raises(InvalidMediaError):
        transcribe_audio_file(tiny)


def test_transcribe_single_chunk_raises_invalid_media_on_400(tmp_path: Path):
    audio = tmp_path / "muted.mp3"
    audio.write_bytes(b"ID3" + b"\x00" * 2048)

    err = BadRequestError(
        message="Error code: 400 - {'error': {'message': 'could not process file - is it a valid media file?', 'code': 'invalid_media_file'}}",
        response=_make_httpx_response(400),
        body={"error": {"code": "invalid_media_file"}},
    )
    mock_client = MagicMock()
    mock_client.audio.transcriptions.create.side_effect = err

    with pytest.raises(InvalidMediaError):
        _transcribe_single_chunk(mock_client, audio, "whisper-large-v3-turbo", 0.0, "en")


def test_transcribe_single_chunk_retries_on_429(tmp_path: Path, monkeypatch):
    audio = tmp_path / "valid.mp3"
    audio.write_bytes(b"ID3" + b"\x00" * 2048)

    rate_err = RateLimitError(
        message="Rate limit reached",
        response=_make_httpx_response(429, headers={"retry-after": "0"}),
        body={"error": {"code": "rate_limit_exceeded"}},
    )
    ok_resp = SimpleNamespace(
        words=[{"word": "hello", "start": 0.1, "end": 0.5}],
        segments=[{"start": 0.0, "end": 1.0, "text": "hello"}],
    )
    mock_client = MagicMock()
    mock_client.audio.transcriptions.create.side_effect = [rate_err, ok_resp]

    monkeypatch.setattr("core.transcribe.time.sleep", lambda *_args, **_kwargs: None)
    segs = _transcribe_single_chunk(mock_client, audio, "whisper-large-v3-turbo", 10.0, "en")
    assert len(segs) == 1
    assert segs[0].text == "hello"
    assert segs[0].start == 10.0
    assert mock_client.audio.transcriptions.create.call_count == 2


def test_pipeline_skips_muted_transcribe_moment_and_continues(tmp_path: Path):
    meta = VodMetadata(
        vod_id="123456",
        url="https://www.twitch.tv/videos/123456",
        title="Test VOD",
        streamer="tester",
        duration_seconds=3600.0,
        hls_low_url="https://example.com/360p.m3u8",
        hls_high_url="https://example.com/1080p.m3u8",
        audio_url="https://example.com/audio_only.m3u8",
    )
    moments = [
        HypeMoment(
            start_time=100.0,
            end_time=130.0,
            peak_time=115.0,
            peak_score=9.0,
            velocity_zscore=5.0,
            sentiment_score=0.9,
            chat_velocity=15.0,
            top_emotes=["OMEGALUL"],
        ),
        HypeMoment(
            start_time=500.0,
            end_time=530.0,
            peak_time=515.0,
            peak_score=8.0,
            velocity_zscore=4.5,
            sentiment_score=0.85,
            chat_velocity=12.0,
            top_emotes=["KEKW"],
        ),
    ]

    def fake_extract_audio(stream_url, output_path, start_time=None, duration=None):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"ID3" + b"\x00" * 2048)
        return output_path

    def fake_transcribe(audio_path, offset_seconds=0.0, language="en"):
        if offset_seconds < 200.0:
            raise InvalidMediaError("muted segment")
        return [
            TranscriptSegment(
                start=offset_seconds,
                end=offset_seconds + 20.0,
                text="insane clutch",
                words=[TranscriptWord(word="insane", start=offset_seconds + 1.0, end=offset_seconds + 1.5)],
            )
        ]

    def fake_extract_hls(stream_url, output_path, start_time, duration, reencode_low_res=False):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"MP4" + b"\x00" * 2048)
        return output_path

    def fake_verify(candidates, **_kwargs):
        return [
            RankedClip(
                candidate_id=c.candidate_id,
                start_time=c.start_time,
                end_time=c.start_time + 20.0,
                title="Insane Clutch",
                hook_text="INSANE CLUTCH",
                overall_score=8.5,
                confidence=90.0,
                reason="Great moment",
                preset_match=True,
                words=c.words,
            )
            for c in candidates
        ]

    def fake_render(source_video_path, output_path, **_kwargs):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"RENDERED" + b"\x00" * 2048)
        thumb_path = output_path.with_suffix(".jpg")
        thumb_path.write_bytes(b"JPG" + b"\x00" * 128)
        return output_path, thumb_path

    with (
        patch("core.pipeline.fetch_vod_metadata", return_value=meta),
        patch("core.pipeline.download_chat_only", return_value=tmp_path / "chat.json"),
        patch("core.pipeline.fetch_channel_emotes", return_value=set()),
        patch("core.pipeline.analyze_chat_hype", return_value=([], moments)),
        patch("core.pipeline.extract_audio_mp3", side_effect=fake_extract_audio),
        patch("core.pipeline.transcribe_audio_file", side_effect=fake_transcribe),
        patch("core.pipeline.triage_candidates_by_transcript", side_effect=lambda cands, **_kw: cands),
        patch("core.pipeline.extract_hls_segment", side_effect=fake_extract_hls),
        patch("core.pipeline.verify_and_rank_clips", side_effect=fake_verify),
        patch("core.pipeline.render_vertical_clip", side_effect=fake_render),
    ):
        _meta_out, clips, _segs, report = run_clipping_pipeline(
            vod_url_or_id="https://www.twitch.tv/videos/123456",
            output_dir=tmp_path / "out",
            preset=PromptPreset.FUNNIEST,
            ai_mode=AIMode.STANDARD,
            scan_mode=ScanMode.PRESET_HYPE,
            max_clips=1,
            caption_style=CaptionStyle.NONE,
        )

    assert len(clips) == 1
    assert clips[0].clip.candidate_id == 1
    assert clips[0].clip.overall_score == 8.5
    assert report.vod_id == "123456"


def test_described_search_on_long_video_listens_instead_of_transcribing(tmp_path: Path):
    meta = VodMetadata(
        vod_id="123456",
        url="https://www.twitch.tv/videos/123456",
        title="Test VOD",
        streamer="tester",
        duration_seconds=3600.0,
        hls_low_url="https://example.com/360p.m3u8",
        hls_high_url="https://example.com/1080p.m3u8",
        audio_url="https://example.com/audio_only.m3u8",
    )
    moments = [
        HypeMoment(
            start_time=100.0,
            end_time=130.0,
            peak_time=115.0,
            peak_score=9.0,
            velocity_zscore=5.0,
            sentiment_score=0.9,
            chat_velocity=15.0,
            top_emotes=["OMEGALUL"],
        ),
        HypeMoment(
            start_time=500.0,
            end_time=530.0,
            peak_time=515.0,
            peak_score=8.0,
            velocity_zscore=4.5,
            sentiment_score=0.85,
            chat_velocity=12.0,
            top_emotes=["KEKW"],
        ),
    ]

    def fake_extract_audio(stream_url, output_path, start_time=None, duration=None):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"ID3" + b"\x00" * 2048)
        return output_path

    def fake_transcribe(audio_path, offset_seconds=0.0, language="en"):
        if offset_seconds < 200.0:
            raise InvalidMediaError("muted segment")
        return [
            TranscriptSegment(
                start=offset_seconds,
                end=offset_seconds + 20.0,
                text="insane clutch",
                words=[TranscriptWord(word="insane", start=offset_seconds + 1.0, end=offset_seconds + 1.5)],
            )
        ]

    def fake_extract_hls(stream_url, output_path, start_time, duration, reencode_low_res=False):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"MP4" + b"\x00" * 2048)
        return output_path

    def fake_verify(candidates, **_kwargs):
        return [
            RankedClip(
                candidate_id=c.candidate_id,
                start_time=c.start_time,
                end_time=c.start_time + 20.0,
                title="Insane Clutch",
                hook_text="INSANE CLUTCH",
                overall_score=8.5,
                confidence=90.0,
                reason="Great moment",
                preset_match=True,
                intent_match_score=8.0,
                standalone_approved=True,
                words=c.words,
            )
            for c in candidates
        ]

    def fake_render(source_video_path, output_path, **_kwargs):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"RENDERED" + b"\x00" * 2048)
        thumb_path = output_path.with_suffix(".jpg")
        thumb_path.write_bytes(b"JPG" + b"\x00" * 128)
        return output_path, thumb_path

    heard = [CandidateWindow(candidate_id=0, start_time=500.0, end_time=545.0, reason="rage")]

    with (
        patch("core.pipeline.fetch_vod_metadata", return_value=meta),
        patch("core.pipeline.download_chat_only", return_value=tmp_path / "chat.json"),
        patch("core.pipeline.fetch_channel_emotes", return_value=set()),
        patch("core.pipeline.analyze_chat_hype", return_value=([], moments)),
        patch("core.pipeline.extract_audio_mp3", side_effect=fake_extract_audio),
        patch("core.pipeline.split_audio", return_value=[tmp_path / "a.mp3", tmp_path / "b.mp3"]),
        patch("core.pipeline.discover_candidates_from_audio", return_value=heard) as listen,
        patch("core.pipeline.transcribe_audio_file", side_effect=TranscriptionQuotaError("used up")) as groq,
        patch("core.pipeline.extract_hls_segment", side_effect=fake_extract_hls),
        patch("core.pipeline.verify_and_rank_clips", side_effect=fake_verify),
        patch("core.pipeline.render_vertical_clip", side_effect=fake_render),
    ):
        _meta_out, clips, _segs, report = run_clipping_pipeline(
            vod_url_or_id="https://www.twitch.tv/videos/123456",
            output_dir=tmp_path / "out",
            preset=PromptPreset.FUNNIEST,
            custom_prompt="he rages at chat",
            ai_mode=AIMode.STANDARD,
            max_clips=1,
            caption_style=CaptionStyle.NONE,
        )

    assert [path_offset[1] for path_offset in listen.call_args.args[0]] == [0.0, 1800.0]
    # An hour of audio is never sent to Groq, and a used-up allowance still gives a clip
    assert groq.call_count == 1
    assert groq.call_args.args[0].name.startswith("win_")
    assert len(clips) == 1
    assert not report.transcript_covers_video


@pytest.mark.parametrize("status", [413, 429])
def test_used_up_allowance_gives_a_plain_message(tmp_path: Path, status: int):
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"ID3" + b"\x00" * 2048)
    response = _make_httpx_response(status, headers={"retry-after": "1800"})
    cls = RateLimitError if status == 429 else APIStatusError
    client = MagicMock()
    client.audio.transcriptions.create.side_effect = cls(message="limit org_123", response=response, body=None)

    with pytest.raises(TranscriptionQuotaError, match="hourly limit"):
        _transcribe_single_chunk(client, audio, "whisper-large-v3-turbo", 0.0, "en")
    assert client.audio.transcriptions.create.call_count == 1


@pytest.mark.parametrize("listening_fails", [False, True])
def test_run_with_scraps_of_chat_listens_to_the_video(tmp_path: Path, listening_fails: bool):
    meta = VodMetadata(
        vod_id="123456",
        url="https://www.twitch.tv/videos/123456",
        title="Test VOD",
        duration_seconds=3600.0,
        hls_low_url="https://example.com/360p.m3u8",
        audio_url="https://example.com/audio_only.m3u8",
    )
    # Chat for one minute of the hour
    messages = [ChatMessage(timestamp=float(t), username="a", text="KEKW") for t in range(60)]
    moment = HypeMoment(start_time=10.0, end_time=45.0, peak_time=30.0, sentiment_score=0.0, chat_velocity=1.0)
    heard = [CandidateWindow(candidate_id=0, start_time=2000.0, end_time=2040.0, reason="heard")]
    judged: list[CandidateWindow] = []

    def listen(*args, **kwargs):
        if listening_fails:
            raise RuntimeError("out of free allowance")
        return heard

    def verify(candidates, **_kwargs):
        judged.extend(candidates)
        return []

    def media(source, output_path, *args, **kwargs):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"0" * 2048)
        return output_path

    with (
        patch("core.pipeline.fetch_vod_metadata", return_value=meta),
        patch("core.pipeline.download_chat_only", return_value=tmp_path / "chat.json"),
        patch("core.pipeline.analyze_chat_hype", return_value=(messages, [moment])),
        patch("core.pipeline.extract_audio_mp3", side_effect=media),
        patch("core.pipeline.split_audio", return_value=[tmp_path / "slice.mp3"]),
        patch("core.pipeline.discover_candidates_from_audio", side_effect=listen),
        patch("core.pipeline.extract_hls_segment", side_effect=media),
        patch("core.pipeline.verify_and_rank_clips", side_effect=verify),
        # Nothing passes the stand-in judge; only what it was shown matters here
        pytest.raises(RuntimeError, match="No clips"),
    ):
        run_clipping_pipeline(meta.url, output_dir=tmp_path / "out")

    assert [c.start_time for c in judged] == ([0.0] if listening_fails else [2000.0])


@pytest.mark.parametrize("asked,shortest", [("30-60", 34), ("15-30", 24)])
def test_short_moments_get_a_window_long_enough_to_cut_the_asked_length(asked, shortest):
    moment = _ProposedInterval(start_time=500.0, end_time=510.0, payoff_time=508.0, match_score=8.0, reason="x")
    [window] = _windows_from_proposals([moment], 3600.0, 5, asked)
    assert window.end_time - window.start_time >= shortest
    assert window.start_time < 500.0 and window.end_time >= 516.0
