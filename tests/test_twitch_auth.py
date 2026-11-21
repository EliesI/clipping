import base64

import pytest
import yt_dlp

from clipfactory import twitch_auth
from clipfactory.db.models import AgentRun, Task, TaskKind, Video
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from tests.helpers import make_test_video

VOD = "https://www.twitch.tv/videos/123"
YT = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
SECRET = b"# Netscape HTTP Cookie File\n.twitch.tv\tTRUE\t/\tTRUE\t0\tauth-token\tsecret-jeton\n"


@pytest.fixture
def cookies(monkeypatch):
    monkeypatch.setenv("CF_TWITCH_COOKIES_B64", base64.b64encode(SECRET).decode())
    monkeypatch.delenv("CF_YOUTUBE_COOKIES_B64", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeYDL:
    """yt-dlp factice : garde les options de chaque appel."""
    seen: list[dict] = []

    def __init__(self, opts):
        FakeYDL.seen.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download):
        return {"title": "t", "url": "https://example.com/x.m3u8"}

    def prepare_filename(self, info):
        return "x"


@pytest.fixture
def ydl(monkeypatch):
    FakeYDL.seen = []
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL.seen


def test_options_only_when_allowed_for_twitch_with_cookies(cookies):
    opts = twitch_auth.ydl_opts(VOD, allowed=True)
    assert open(opts["cookiefile"], "rb").read() == SECRET
    assert twitch_auth.ydl_opts(VOD, allowed=True) == opts            # fichier réutilisé
    assert twitch_auth.ydl_opts(VOD, allowed=False) == {}
    assert twitch_auth.ydl_opts(YT, allowed=True) == {}
    assert twitch_auth.ydl_opts("https://twitch.tv.evil.com/videos/1", allowed=True) == {}
    assert twitch_auth.ydl_opts(None, allowed=True) == {}


def test_no_options_without_cookies(monkeypatch):
    monkeypatch.setenv("CF_TWITCH_COOKIES_B64", "")
    get_settings.cache_clear()
    assert twitch_auth.ydl_opts(VOD, allowed=True) == {}


def test_use_switches_the_worker_flag():
    assert not twitch_auth.active()
    twitch_auth.use(True)
    try:
        assert twitch_auth.active()
    finally:
        twitch_auth.use(False)
    assert not twitch_auth.active()


def test_probe_url_uses_cookies_only_for_the_agent(cookies, ydl):
    from clipfactory.api.videos import probe_url
    probe_url(VOD)
    probe_url(VOD, twitch_auth=True)
    assert "cookiefile" not in ydl[0] and "cookiefile" in ydl[1]


def _agent_run(session):
    run = AgentRun(deadline_at=utcnow())
    session.add(run)
    session.flush()
    return run


@pytest.mark.video
@pytest.mark.parametrize("agent", [True, False])
def test_ingest_uses_cookies_only_for_agent_videos(monkeypatch, session, profile, data_dir, store, cookies, agent):
    from clipfactory.pipeline import ingest as ingest_mod
    seen = []

    class YDL(FakeYDL):
        def __init__(self, opts):
            seen.append(opts)
            self.dest = opts["outtmpl"].replace("dl.%(ext)s", "dl.mp4")

        def extract_info(self, url, download):
            from pathlib import Path
            out = make_test_video(Path(self.dest))
            return {"requested_downloads": [{"filepath": str(out)}], "title": "t"}

    monkeypatch.setattr(ingest_mod.yt_dlp, "YoutubeDL", YDL)
    v = Video(url=VOD, profile_id=profile.id, agent_run_id=_agent_run(session).id if agent else None)
    session.add(v)
    session.commit()
    ingest_mod.ingest(session, enqueue(session, TaskKind.INGEST, video_id=v.id))
    assert ("cookiefile" in seen[0]) is agent


@pytest.mark.parametrize("agent", [True, False])
def test_twitch_section_uses_cookies_only_when_allowed(monkeypatch, tmp_path, cookies, ydl, agent):
    from clipfactory.pipeline import ingest as ingest_mod

    class Stop(Exception):
        pass

    def no_network(*a, **kw):
        raise Stop
    monkeypatch.setattr(ingest_mod.httpx, "Client", no_network)
    with pytest.raises(Stop):
        ingest_mod.twitch_section(VOD, tmp_path, (0.0, 10.0), twitch_auth=agent)
    assert ("cookiefile" in ydl[0]) is agent


@pytest.mark.parametrize("agent", [True, False])
def test_preanalyze_inputs_carry_the_flag_never_the_cookies(session, profile, cookies, agent):
    from clipfactory.pipeline import preanalyze
    from clipfactory.pipeline.steps import roundtrip
    v = Video(url=VOD, profile_id=profile.id, agent_run_id=_agent_run(session).id if agent else None)
    session.add(v)
    session.flush()
    t = Task(kind="preanalyze", video_id=v.id)
    session.add(t)
    session.flush()
    inputs = roundtrip(preanalyze.build_inputs(session, t))
    assert inputs["twitch_auth"] is agent
    text = repr(inputs)
    assert "secret-jeton" not in text and get_settings().twitch_cookies_b64 not in text


@pytest.mark.parametrize("agent", [True, False])
def test_preanalyze_compute_applies_the_flag_and_resets_it(monkeypatch, tmp_path, agent):
    from clipfactory.pipeline import preanalyze
    seen = []

    def fake_detect(*a, **kw):
        seen.append(twitch_auth.active())
        raise RuntimeError("arrêt")
    monkeypatch.setattr(preanalyze, "detect", fake_detect)
    inputs = {"video_id": 1, "url": VOD, "source_path": None, "upload": False, "window": None, "youtube": None,
              "kind": "gaming", "title": "t", "twitch_auth": agent}
    with pytest.raises(RuntimeError):
        preanalyze.compute(inputs, None)
    assert seen == [agent] and not twitch_auth.active()


@pytest.mark.parametrize("agent", [True, False])
def test_worker_downloads_follow_the_flag(monkeypatch, tmp_path, cookies, ydl, agent):
    from clipfactory.moments import audio, kills
    monkeypatch.setattr(audio, "download_hls", lambda url, dest: dest)
    twitch_auth.use(agent)
    try:
        audio.download_audio(VOD, tmp_path / "a.m4a")
        kills.twitch_stream(VOD)
        kills.download_video(VOD, tmp_path / "v.mp4")
    finally:
        twitch_auth.use(False)
    assert [("cookiefile" in o) for o in ydl] == [agent] * 3
