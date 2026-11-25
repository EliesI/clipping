from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from clipfactory.agent.config import AgentConfig, Streamer
from clipfactory.agent.discover import discover, game_span
from clipfactory.db.models import AgentRun, AgentVod, AppUser, Profile, Template, Video, VideoState
from clipfactory.moments.twitch_api import TwitchUnavailable, VodInfo

GAME = "Grand Theft Auto VI"
NOW = datetime(2026, 11, 21, 8, 0, tzinfo=timezone.utc)


def test_game_span_chapter():
    ch = [{"start_time": 0, "end_time": 3600, "title": "Just Chatting"},
          {"start_time": 3600, "end_time": 20000, "title": GAME}]
    assert game_span(ch, None, 20000, GAME) == (3600, 20000)


def test_game_span_longest_block():
    ch = [{"start_time": 0, "end_time": 1000, "title": GAME}, {"start_time": 1000, "end_time": 2000, "title": "x"},
          {"start_time": 2000, "end_time": 9000, "title": GAME}]
    assert game_span(ch, None, 9000, GAME) == (2000, 9000)


def test_game_span_category_without_chapters():
    assert game_span([], GAME, 5000, GAME) == (0, 5000)
    assert game_span(None, GAME, 5000, GAME) == (0, 5000)


def test_game_span_none():
    assert game_span([{"start_time": 0, "end_time": 10, "title": "Just Chatting"}], "Just Chatting", 10, GAME) is None
    assert game_span([], None, 10, GAME) is None


def test_game_span_missing_end_time():
    assert game_span([{"start_time": 100, "title": GAME}], None, 500, GAME) == (100, 500)


class FakeTwitch:
    def __init__(self, vods: dict[str, list[VodInfo] | Exception]):
        self.vods = vods

    def archives(self, login, first=20):
        r = self.vods[login]
        if isinstance(r, Exception):
            raise r
        return r[:first]


def vod(i: int, login="domingo", age_h=10, dur=20000.0) -> VodInfo:
    return VodInfo(str(i), "u", login, f"vod {i}", NOW - timedelta(hours=age_h), dur)


def gta_probe(url):
    return {"duration": 20000, "chapters": [{"start_time": 3600, "end_time": 20000, "title": GAME}]}


@pytest.fixture
def cfg():
    return AgentConfig(owner_email="o@x.fr", game=GAME, streamers=[Streamer(login="domingo", lang="fr")])


@pytest.fixture
def env(session):
    session.add(AppUser(email="o@x.fr", username="owner", unlimited=True))
    session.add(Profile(name="twitch", template=Template(name="classic", config={}),
                        platforms=["tiktok"], rules={}))
    run = AgentRun(deadline_at=NOW + timedelta(hours=3))
    session.add(run)
    session.commit()
    return run


def urls(videos):
    return [v.url for v in videos]


def test_discover_skips_live_vod(session, env, cfg):
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}),
                   lambda u: {**gta_probe(u), "is_live": True}, NOW)
    assert out == []


def old_whole_vod(session, url, state=VideoState.FAILED, passages=0):
    """Vidéo d'une passe d'avant les tranches (rediffusion entière), avec ses passages éventuels."""
    old = AgentRun(state="done", started_at=NOW - timedelta(hours=30), deadline_at=NOW - timedelta(hours=20))
    session.add(old)
    session.flush()
    pid = session.scalar(select(Profile.id))
    v = Video(url=url, profile_id=pid, agent_run_id=old.id, state=state,
              error="échéance de la passe" if state == VideoState.FAILED else None)
    session.add(v)
    session.flush()
    for _ in range(passages):
        session.add(Video(url=url, profile_id=pid, agent_run_id=old.id, parent_id=v.id, passage=True,
                          state=VideoState.DONE))
    session.commit()
    return v


def test_discover_skips_vod_seen_before(session, env, cfg):
    old_whole_vod(session, "https://www.twitch.tv/videos/1", state=VideoState.DONE, passages=2)   # vraiment clippée
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1), vod(2)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/2"]


def test_discover_takes_back_old_vods_never_clipped(session, env, cfg):
    # état de la passe 4 : passes 1 à 3 finies sans rien tirer de leurs rediffusions entières
    old_whole_vod(session, "https://www.twitch.tv/videos/1")                                 # close à l'échéance
    old_whole_vod(session, "https://www.twitch.tv/videos/2", state=VideoState.PREANALYZING)  # jamais analysée
    old_whole_vod(session, "https://www.twitch.tv/videos/3", state=VideoState.DONE)          # sans passage
    for h in (2, 50):
        session.add(AgentRun(state="done", started_at=NOW - timedelta(hours=h), deadline_at=NOW))
    session.commit()
    cfg.vods_per_streamer = 5
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1, age_h=60), vod(2, age_h=30),
                                                              vod(3, age_h=90)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/2", "https://www.twitch.tv/videos/1",
                         "https://www.twitch.tv/videos/3"]
    assert all(v.cursor_s == v.span_start_s for v in out)                    # reprises par tranches depuis le début


def test_discover_window_is_max_vod_age(session, env, cfg):
    session.add(AgentRun(state="done", started_at=NOW - timedelta(hours=2), deadline_at=NOW))   # récente : sans effet
    session.commit()
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1, age_h=20), vod(2, age_h=6 * 24),
                                                              vod(3, age_h=8 * 24)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/1", "https://www.twitch.tv/videos/2"]


def test_discover_limits_per_streamer(session, env, cfg):
    vods = [vod(i, age_h=i) for i in range(1, 6)]
    out = discover(session, env, cfg, FakeTwitch({"domingo": vods}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/1", "https://www.twitch.tv/videos/2"]


def test_discover_adds_followed_vod(session, env, cfg):
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}), gta_probe, NOW)
    session.commit()
    v = session.scalar(select(AgentVod))
    assert out == [v] and v.url == "https://www.twitch.tv/videos/1" and v.title == "vod 1"
    assert (v.span_start_s, v.span_end_s, v.cursor_s, v.duration_s) == (3600, 20000, 3600, 20000)
    assert v.streamer == "domingo" and v.lang == "fr" and not v.done and v.chunk_video_id is None
    assert v.published_at == NOW - timedelta(hours=10)
    assert session.scalar(select(Video.id)) is None                     # tranches lancées par la passe


def test_discover_skips_followed_vod(session, env, cfg):
    session.add(AgentVod(url="https://www.twitch.tv/videos/1", streamer="domingo", lang="fr", duration_s=100,
                         span_start_s=0, span_end_s=100, cursor_s=0))
    session.commit()
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1), vod(2)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/2"]


def test_discover_whole_vod_span(session, env, cfg):
    whole = lambda u: {"duration": 20000, "chapters": [{"start_time": 0, "end_time": 20000, "title": GAME}]}
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}), whole, NOW)
    assert (out[0].span_start_s, out[0].span_end_s) == (0, 20000)


def test_discover_error_does_not_stop_others(session, env):
    cfg = AgentConfig(owner_email="o@x.fr", game=GAME,
                      streamers=[Streamer(login="bad", lang="fr"), Streamer(login="domingo", lang="fr")])
    twitch = FakeTwitch({"bad": TwitchUnavailable("introuvable"), "domingo": [vod(1), vod(2)]})

    def probe(url):
        if url.endswith("/1"):
            raise RuntimeError("sub-only")
        return gta_probe(url)

    out = discover(session, env, cfg, twitch, probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/2"]
    assert env.summary["discover_errors"] == 2


def test_config_load():
    from clipfactory.agent import config
    from pathlib import Path
    c = config.load(Path(__file__).parents[2] / "config")
    assert c.game == GAME and [x.login for x in c.streamers][:2] == ["domingo", "anyme023"]
    assert (c.chunk_minutes, c.chunk_overlap_minutes, c.parallel_chunks, c.min_pass_hours) == (60, 3, 2, 8) and c.deadline is None


def test_discover_skips_short_span(session, env, cfg):
    short = lambda u: {"duration": 20000, "chapters": [{"start_time": 100, "end_time": 400, "title": GAME}]}
    assert discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}), short, NOW) == []


# ---- chaînes YouTube (rediffusions republiées) ----

YT = "https://www.youtube.com/@domingoreplay/videos"


def yt_entry(i: str, title="GTA 6 : braquage", **kw):
    return {"id": i, "url": f"https://www.youtube.com/watch?v={i}", "title": title, **kw}


def yt_url(i: str) -> str:
    return f"https://www.youtube.com/watch?v={i}"


def yt_item(i: str, age_h: float, duration="PT2H13M20S", live="none", title=None):
    """Fiche de l'API YouTube (videos.list) : mise en ligne `age_h` heures avant NOW, 8000 s par défaut."""
    at = (NOW - timedelta(hours=age_h)).strftime("%Y-%m-%dT%H:%M:%SZ")
    snippet = {"publishedAt": at, "liveBroadcastContent": live, **({"title": title} if title else {})}
    return {"id": i, "snippet": snippet, "contentDetails": {"duration": duration}}


def yt_api(ages: dict[str, float], calls: list | None = None, **extra):
    """Fausse API YouTube : fiches des identifiants demandés présents dans `ages`."""
    def details(ids):
        if calls is not None:
            calls.append(list(ids))
        return {i: yt_item(i, ages[i], **extra) for i in ids if i in ages}
    return details


def no_probe(url):
    raise AssertionError(f"vidéo lue par yt-dlp : {url}")


@pytest.fixture
def yt_cfg():
    return AgentConfig(owner_email="o@x.fr", game=GAME,
                       streamers=[Streamer(login="domingo", lang="fr", youtube=YT)])


def test_gta_title():
    from clipfactory.agent.discover import gta_title
    for t in ("GTA 6 RP", "gta vi : le braquage", "[GTA] soirée", "Grand Theft Auto VI", "GTA6 enfin"):
        assert gta_title(t), t
    for t in ("Minecraft hardcore", "Fortnite", "Agta", "Just chatting"):
        assert not gta_title(t), t


def test_discover_youtube_channel(session, env, yt_cfg):
    calls, api_calls = [], []

    def uploads(url):
        calls.append(url)
        return [yt_entry("a"), yt_entry("b", title="Minecraft avec les potes")]

    def twitch_never(*a):
        raise AssertionError("Twitch interrogé pour une source YouTube")

    tw = FakeTwitch({})
    tw.archives = twitch_never
    out = discover(session, env, yt_cfg, tw, no_probe, NOW, uploads=uploads, youtube=yt_api({"a": 5}, api_calls))
    session.commit()
    assert calls == [YT] and urls(out) == [yt_url("a")]
    assert api_calls == [["a"]]                    # une requête pour la chaîne, titres hors GTA écartés avant
    v = out[0]
    assert v.streamer == "domingo" and v.lang == "fr" and v.published_at == NOW - timedelta(hours=5)
    assert (v.span_start_s, v.span_end_s) == (0, 8000) and v.duration_s == 8000 and v.title == "GTA 6 : braquage"


def test_discover_youtube_window_from_api(session, env, yt_cfg):
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW,
                   uploads=lambda u: [yt_entry("a"), yt_entry("b"), yt_entry("c")],
                   youtube=yt_api({"a": 10, "b": 200, "c": 5}))
    assert urls(out) == [yt_url("a"), yt_url("c")]


def test_discover_youtube_skips_live_and_upcoming(session, env, yt_cfg):
    calls = []
    api = yt_api({"a": 1, "b": 1, "c": 1}, calls)

    def details(ids):
        found = api(ids)
        found["b"] = yt_item("b", 1, live="live")
        found["c"] = yt_item("c", 1, duration="P0D")          # direct fini, pas encore traité
        return found

    entries = [yt_entry("u", live_status="is_upcoming"), yt_entry("a"), yt_entry("b"), yt_entry("c")]
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW, uploads=lambda u: entries, youtube=details)
    assert urls(out) == [yt_url("a")] and calls == [["a", "b", "c"]]


def test_discover_youtube_skips_missing_video(session, env, yt_cfg):
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW,
                   uploads=lambda u: [yt_entry("a"), yt_entry("b")], youtube=yt_api({"b": 1}))
    assert urls(out) == [yt_url("b")] and "discover_errors" not in (env.summary or {})


def test_discover_youtube_dedup(session, env, yt_cfg):
    session.add(AgentVod(url=yt_url("a"), streamer="domingo", lang="fr", duration_s=100, span_start_s=0,
                         span_end_s=100, cursor_s=0))
    session.commit()
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW,
                   uploads=lambda u: [yt_entry("a"), yt_entry("b")], youtube=yt_api({"a": 1, "b": 2}))
    assert urls(out) == [yt_url("b")]


def test_discover_youtube_limits_per_streamer(session, env, yt_cfg):
    ids = "abcde"
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW,
                   uploads=lambda u: [yt_entry(i) for i in ids], youtube=yt_api({i: 1 for i in ids}))
    assert urls(out) == [yt_url("a"), yt_url("b")]


def test_discover_youtube_skips_short(session, env, yt_cfg):
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW,
                   uploads=lambda u: [yt_entry("a")], youtube=yt_api({"a": 1}, duration="PT5M"))
    assert out == []


def test_discover_youtube_channel_error_isolated(session, env):
    cfg = AgentConfig(owner_email="o@x.fr", game=GAME,
                      streamers=[Streamer(login="jltomy", lang="fr", youtube="https://www.youtube.com/@x/videos"),
                                 Streamer(login="kamet0", lang="fr", youtube="https://www.youtube.com/@k/videos"),
                                 Streamer(login="domingo", lang="fr", youtube=YT)])

    def uploads(url):
        if url == "https://www.youtube.com/@x/videos":
            raise RuntimeError("chaîne introuvable")
        return [yt_entry("k")] if "@k" in url else [yt_entry("b")]

    def details(ids):
        if ids == ["k"]:
            raise RuntimeError("API YouTube indisponible")
        return yt_api({"b": 1})(ids)

    out = discover(session, env, cfg, FakeTwitch({}), no_probe, NOW, uploads=uploads, youtube=details)
    assert urls(out) == [yt_url("b")] and env.summary["discover_errors"] == 2


def test_discover_youtube_without_api_key(session, env, monkeypatch):
    from types import SimpleNamespace
    from clipfactory import settings
    monkeypatch.setattr(settings, "get_settings", lambda: SimpleNamespace(youtube_api_key=""))
    cfg = AgentConfig(owner_email="o@x.fr", game=GAME,
                      streamers=[Streamer(login="domingo", lang="fr", youtube=YT), Streamer(login="anyme023", lang="fr")])

    def uploads(url):
        raise AssertionError("chaîne lue sans clé d'API")

    out = discover(session, env, cfg, FakeTwitch({"anyme023": [vod(7, login="anyme023")]}), gta_probe, NOW,
                   uploads=uploads)
    assert urls(out) == ["https://www.twitch.tv/videos/7"] and env.summary["discover_errors"] == 1


def test_youtube_api_details_uses_key(monkeypatch):
    from clipfactory.agent.discover import youtube_api_details
    from clipfactory.api import videos
    seen = []
    monkeypatch.setattr(videos, "youtube_api_items", lambda ids, key: seen.append((ids, key)) or [yt_item("a", 1)])
    assert list(youtube_api_details("K")(["a", "b"])) == ["a"] and seen == [(["a", "b"], "K")]
    assert youtube_api_details("K")([]) == {} and len(seen) == 1


def test_discover_mixes_twitch_and_youtube(session, env):
    cfg = AgentConfig(owner_email="o@x.fr", game=GAME,
                      streamers=[Streamer(login="domingo", lang="fr", youtube=YT), Streamer(login="anyme023", lang="fr")])
    out = discover(session, env, cfg, FakeTwitch({"anyme023": [vod(7, login="anyme023")]}), gta_probe, NOW,
                   uploads=lambda u: [yt_entry("a")], youtube=yt_api({"a": 1}))
    assert urls(out) == [yt_url("a"), "https://www.twitch.tv/videos/7"]


def test_config_youtube_sources():
    from clipfactory.agent import config
    from pathlib import Path
    c = {x.login: x for x in config.load(Path(__file__).parents[2] / "config").streamers}
    assert c["domingo"].youtube == "https://www.youtube.com/@domingoreplay/videos"
    assert c["jltomy"].youtube == "https://www.youtube.com/@JLTomyLive/videos"
    assert c["kamet0"].youtube == "https://www.youtube.com/@KametoYTB/videos"
    assert c["anyme023"].youtube is None and c["kaicenat"].youtube is None


def test_youtube_uploads_flat(monkeypatch):
    from clipfactory.agent import discover as mod
    seen = {}

    class FakeYDL:
        def __init__(self, opts):
            seen.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download):
            seen["url"] = url
            return {"_type": "playlist", "entries": [yt_entry("a"), None, {"title": "sans id"}]}

    monkeypatch.setattr(mod.yt_dlp, "YoutubeDL", FakeYDL)
    assert [e["id"] for e in mod.youtube_uploads(YT)] == ["a"]
    assert seen["extract_flat"] and seen["playlistend"] == 15 and seen["url"] == YT
    assert "proxy" not in seen and "cookiefile" not in seen     # le VPS lit la liste sans proxy ni cookies


def test_discover_youtube_exclude_titles(session, env, yt_cfg):
    yt_cfg.exclude_titles = ["Rob Run"]
    entries = [yt_entry("a", title="C'EST GTA VI AVANT L'HEURE ! (ROB RUN ft. X)"), yt_entry("b")]
    out = discover(session, env, yt_cfg, FakeTwitch({}), no_probe, NOW, uploads=lambda u: entries,
                   youtube=yt_api({"a": 1, "b": 1}))
    assert urls(out) == [yt_url("b")]


def test_config_exclude_titles():
    from clipfactory.agent import config
    from pathlib import Path
    assert "rob run" in config.load(Path(__file__).parents[2] / "config").exclude_titles
