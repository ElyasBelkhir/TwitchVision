import httpx

from core import viewer_clips


def _clip(slug, end, views, video="111", duration=30):
    return {
        "node": {
            "slug": slug,
            "title": f"title {slug}",
            "viewCount": views,
            "videoOffsetSeconds": end,
            "durationSeconds": duration,
            "video": {"id": video},
        }
    }


def _twitch(monkeypatch, edges):
    def post(url, **kwargs):
        body = {"data": {"user": {"clips": {"edges": edges}}}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(viewer_clips.httpx, "post", post)


def test_most_watched_moments_of_this_video(monkeypatch):
    _twitch(
        monkeypatch,
        [
            _clip("a", 500, 40),
            _clip("b", 510, 30),  # the same moment as a
            _clip("c", 2000, 900),
            _clip("d", 3000, 3),  # hardly watched
            _clip("e", 4000, 500, video="222"),
        ],
    )

    moments = viewer_clips.viewer_moments("Streamer", "111", 0.0, 10000.0)

    assert [(m.peak_time, m.clip_views) for m in moments] == [(1990.0, 900), (490.0, 70)]
    assert moments[1].clip_title == "title a"


def test_no_moments_when_twitch_cannot_be_read(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(viewer_clips.httpx, "post", fail)

    assert viewer_clips.viewer_moments("streamer", "111", 0.0, 100.0) == []
