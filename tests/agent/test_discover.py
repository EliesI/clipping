from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from clipfactory.agent.config import AgentConfig, AgentConfigError, Streamer
from clipfactory.agent.discover import discover, game_span
from clipfactory.db.models import AgentRun, AppUser, Profile, Task, TaskKind, Template, Video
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
    return AgentConfig(owner_email="o@x.fr", game=GAME, streamers=[Streamer(login="domingo", lang="fr")],
                       slots=["12:00"])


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


def test_discover_skips_vod_seen_before(session, env, cfg):
    old = AgentRun(deadline_at=NOW)
    session.add(old)
    session.flush()
    session.add(Video(url="https://www.twitch.tv/videos/1", profile_id=session.scalar(select(Profile.id)),
                      agent_run_id=old.id))
    session.commit()
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1), vod(2)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/2"]


def test_discover_window_since_last_done_run(session, env, cfg):
    session.add(AgentRun(state="done", started_at=NOW - timedelta(hours=12), deadline_at=NOW))
    session.commit()
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1, age_h=2), vod(2, age_h=20), vod(3, age_h=40)]}), gta_probe, NOW)
    # 24 h de marge avant le lancement de la dernière passe : la rediff 2 (en direct lors de la passe) reste éligible
    assert urls(out) == ["https://www.twitch.tv/videos/1", "https://www.twitch.tv/videos/2"]


def test_discover_window_first_run(session, env, cfg):
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1, age_h=60), vod(2, age_h=80)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/1"]


def test_discover_limits_per_streamer(session, env, cfg):
    vods = [vod(i, age_h=i) for i in range(1, 6)]
    out = discover(session, env, cfg, FakeTwitch({"domingo": vods}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/1", "https://www.twitch.tv/videos/2"]


def test_discover_sets_range_and_mark(session, env, cfg):
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}), gta_probe, NOW)
    session.commit()
    v = out[0]
    assert (v.range_start_s, v.range_end_s) == (3600, 20000)
    assert v.agent_run_id == env.id and v.language == "fr" and v.kind == "gaming"
    assert v.owner_id == session.scalar(select(AppUser.id))
    assert session.scalar(select(Task).where(Task.video_id == v.id)).kind == TaskKind.PREANALYZE


def test_discover_whole_vod_has_no_range(session, env, cfg):
    whole = lambda u: {"duration": 20000, "chapters": [{"start_time": 0, "end_time": 20000, "title": GAME}]}
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}), whole, NOW)
    assert out[0].range_start_s is None and out[0].range_end_s is None


def test_discover_error_does_not_stop_others(session, env):
    cfg = AgentConfig(owner_email="o@x.fr", game=GAME, slots=["12:00"],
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
    assert c.game == GAME and [x.login for x in c.streamers][:2] == ["domingo", "anyme023"] and c.slots[0] == "12:00"


def test_discover_owner_missing(session, env, cfg):
    cfg.owner_email = "absent@x.fr"
    with pytest.raises(AgentConfigError):
        discover(session, env, cfg, FakeTwitch({"domingo": []}), gta_probe, NOW)


def test_discover_profile_missing(session, env, cfg):
    session.delete(session.scalar(select(Profile)))
    session.commit()
    with pytest.raises(AgentConfigError):
        discover(session, env, cfg, FakeTwitch({"domingo": []}), gta_probe, NOW)


def test_discover_create_failure_isolated(session, env, cfg, monkeypatch):
    from clipfactory.agent import discover as mod
    from clipfactory.credits import InsufficientCredits
    real = mod.create_video

    def flaky(*a, **kw):
        if kw["url"].endswith("/1"):
            raise InsufficientCredits(1, 0, "minutes")
        return real(*a, **kw)

    monkeypatch.setattr(mod, "create_video", flaky)
    out = discover(session, env, cfg, FakeTwitch({"domingo": [vod(1), vod(2)]}), gta_probe, NOW)
    assert urls(out) == ["https://www.twitch.tv/videos/2"]
    assert env.summary["discover_errors"] == 1


def test_discover_skips_short_span(session, env, cfg):
    short = lambda u: {"duration": 20000, "chapters": [{"start_time": 100, "end_time": 400, "title": GAME}]}
    assert discover(session, env, cfg, FakeTwitch({"domingo": [vod(1)]}), short, NOW) == []
