import httpx

from clipfactory.moments.twitch_api import ClipInfo, TwitchApi, community_peaks, group_clips, parse_duration


def fake_twitch(req: httpx.Request) -> httpx.Response:
    if req.url.host == "id.twitch.tv":
        return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
    assert req.headers["Authorization"] == "Bearer tok" and req.headers["Client-Id"] == "cid"
    if req.url.path == "/helix/videos":
        return httpx.Response(200, json={"data": [{"id": "42", "user_id": "7", "user_login": "vladede",
            "title": "Rediff", "created_at": "2026-10-01T18:00:00Z", "duration": "3h2m10s"}]})
    if req.url.path == "/helix/clips":
        page = req.url.params.get("after")
        data = ([{"id": "a", "title": "LOL", "view_count": 120, "vod_offset": 600, "duration": 30, "video_id": "42"},
                 {"id": "b", "title": "x", "view_count": 5, "vod_offset": None, "duration": 20, "video_id": "42"}]
                if page is None else
                [{"id": "c", "title": "autre", "view_count": 9, "vod_offset": 50, "duration": 20, "video_id": "41"},
                 {"id": "d", "title": "LOL 2", "view_count": 40, "vod_offset": 610, "duration": 30, "video_id": "42"}])
        return httpx.Response(200, json={"data": data, "pagination": {} if page else {"cursor": "p2"}})
    return httpx.Response(404)


def test_vod_and_its_clips_only():
    api = TwitchApi("cid", "secret", http=httpx.Client(transport=httpx.MockTransport(fake_twitch)))
    vod = api.video("42")
    assert (vod.login, vod.duration_s) == ("vladede", 10930)
    clips = api.clips(vod)
    assert [c.id for c in clips] == ["a", "d"]                  # sans offset ou d'une autre VOD : ignorés
    groups = group_clips(clips)
    assert [(g.t, g.count, g.views) for g in groups] == [(617.5, 2, 160)]   # centre pondéré par les vues
    assert community_peaks(groups)[0].strength == 1.0 and "2 clips" in community_peaks(groups)[0].detail


def test_parse_duration():
    assert parse_duration("1h0m5s") == 3605 and parse_duration("45m") == 2700 and parse_duration("12s") == 12


def test_secret_never_in_url_and_clip_window_ends_after_the_vod():
    seen = []

    def handler(req):
        seen.append(req)
        return fake_twitch(req)
    api = TwitchApi("cid", "s3cret", http=httpx.Client(transport=httpx.MockTransport(handler)))
    api.clips(api.video("42"))
    assert all("s3cret" not in str(r.url) for r in seen)
    ended = [r.url.params["ended_at"] for r in seen if r.url.path == "/helix/clips"][0]
    assert ended.startswith("2026-10-0")                         # fin de VOD + quelques jours, pas « maintenant »
