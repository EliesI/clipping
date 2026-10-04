import base64

from clipfactory import youtube_auth
from clipfactory.db.models import EmailOutbox, TaskKind
from clipfactory.queue import enqueue, fail
from clipfactory.settings import get_settings

YT = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
COOKIES = base64.b64encode(b"# Netscape HTTP Cookie File\n").decode()


def test_options_only_for_youtube_when_cookies(monkeypatch):
    monkeypatch.setenv("CF_YOUTUBE_COOKIES_B64", "")
    assert youtube_auth.ydl_opts(YT) == {} and not youtube_auth.enabled()
    monkeypatch.setenv("CF_YOUTUBE_COOKIES_B64", COOKIES)
    monkeypatch.setenv("CF_YOUTUBE_PROXY", "http://u:p@1.2.3.4:5")
    get_settings.cache_clear()
    opts = youtube_auth.ydl_opts(YT)
    assert opts["proxy"] == "http://u:p@1.2.3.4:5" and open(opts["cookiefile"]).read().startswith("# Netscape")
    assert youtube_auth.ydl_opts("https://www.twitch.tv/videos/1") == {}
    assert youtube_auth.for_inputs("https://www.twitch.tv/videos/1") is None


def test_inputs_override_settings(monkeypatch):
    monkeypatch.setenv("CF_YOUTUBE_COOKIES_B64", "")
    get_settings.cache_clear()
    youtube_auth.use({"proxy": "", "cookies_b64": COOKIES})
    try:
        assert "cookiefile" in youtube_auth.ydl_opts(YT) and "proxy" not in youtube_auth.ydl_opts(YT)
    finally:
        youtube_auth.use(None)
    assert youtube_auth.ydl_opts(YT) == {}


def test_blocked_messages():
    assert youtube_auth.is_blocked("ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies")
    assert youtube_auth.is_blocked("The provided YouTube account cookies are no longer valid")
    assert not youtube_auth.is_blocked("Sign in to confirm your age")
    assert not youtube_auth.is_blocked("Video unavailable")


def test_failed_task_blocked_by_youtube_alerts_admin(sf, video, monkeypatch):
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@example.com")
    get_settings.cache_clear()
    with sf() as s:
        t = enqueue(s, TaskKind.INGEST, video_id=video.id)
        t.attempts = 1
        fail(s, t, "DownloadError: Sign in to confirm you’re not a bot", permanent=False)
        fail(s, t, "DownloadError: Sign in to confirm you’re not a bot", permanent=False)   # une alerte par heure
        s.commit()
        mails = s.query(EmailOutbox).filter(EmailOutbox.template == "admin_alert").all()
        assert [m.context["kind"] for m in mails] == ["youtube_blocked"]
        assert "yt-cookies" in mails[0].context["text"]


def test_alert_also_goes_to_telegram(sf, monkeypatch):
    from clipfactory import alerts
    sent = []
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("CF_TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("CF_TELEGRAM_CHAT_ID", "42")
    get_settings.cache_clear()

    class Resp:
        def raise_for_status(self):
            pass
    monkeypatch.setattr(alerts.httpx, "post", lambda url, **kw: sent.append((url, kw["json"])) or Resp())
    with sf() as s:
        assert alerts.admin_alert(s, "youtube_blocked", "bloqué")
        assert not alerts.admin_alert(s, "youtube_blocked", "bloqué")     # une fois par heure, Telegram compris
    assert len(sent) == 1 and sent[0][1]["chat_id"] == "42" and "bloqué" in sent[0][1]["text"]
