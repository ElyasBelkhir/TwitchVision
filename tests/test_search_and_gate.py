"""Streamer search ranking and the clip quality gate."""
from api.routers.vods import _channel_logins, _match_tier
from core.models import RankedClip
from core.pipeline import _distinct, _passes_quality_gate


def test_search_tries_the_typed_name_and_suggestions():
    data = {
        "searchUsers": {"edges": []},
        "searchSuggestions": {"edges": [{"node": {"text": "Jynxzi"}}, {"node": {"text": "グランド"}}]},
        "joined": {"edges": [{"node": {"text": "jynxzi"}}]},
    }
    assert _channel_logins(data, "jynxi") == ["jynxi", "jynxzi"]
    assert _match_tier("jynxzi", "jynxi") == 1
    assert _match_tier("caseoh_", "caseoh") == 2
    assert _match_tier("kaicenat", "adinros") == 0


def _clip(cid, start, overall, intent, passive=False):
    return RankedClip(
        candidate_id=cid, start_time=start, end_time=start + 30, overall_score=overall,
        confidence=80, intent_match_score=intent, is_passive_react=passive,
    )


def test_custom_search_gate_follows_the_request():
    quiet_match = _clip(1, 0, overall=5.0, intent=9.0)
    loud_miss = _clip(2, 100, overall=9.0, intent=2.0)
    assert _passes_quality_gate(quiet_match, 6.0, 65.0, custom_search=True)
    assert not _passes_quality_gate(loud_miss, 6.0, 65.0, custom_search=True)
    assert _passes_quality_gate(loud_miss, 6.0, 65.0)


def test_same_moment_is_not_clipped_twice():
    clips = [_clip(1, 0, 9, 9), _clip(2, 10, 8, 8), _clip(3, 200, 7, 7)]
    assert [c.candidate_id for c in _distinct(clips, 3)] == [1, 3]
