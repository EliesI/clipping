"""Publications TikTok (spec 2026-10-13) : règles avant envoi, jetons renouvelés, boucle d'envoi (immédiat, programmé,
reprise après interruption, échecs), avec un faux TikTok."""
from datetime import datetime, timedelta, timezone

import pytest

from clipfactory import secretbox, social, tiktok
from clipfactory.db.models import AppUser, Clip, EmailOutbox, Moment, Render, SocialAccount, SocialPost, Template, Video
from clipfactory.settings import get_settings

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc)
CREATOR = tiktok.Creator(nickname="Sly", username="sly", avatar_url=None,
                         privacy_options=["MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"], comment_disabled=False,
                         duet_disabled=True, stitch_disabled=False, max_duration_s=600)


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("CF_TIKTOK_CLIENT_KEY", "cle")
    monkeypatch.setenv("CF_TIKTOK_CLIENT_SECRET", "secret")
    monkeypatch.setenv("CF_TOKEN_KEY", secretbox.new_key())
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeTikTok:
    def __init__(self, monkeypatch):
        self.calls, self.statuses, self.fail_init, self.fail_upload = [], [], None, None
        self.creator = CREATOR
        monkeypatch.setattr(tiktok, "creator_info", lambda t, **kw: self._log("creator", t) or self.creator)
        monkeypatch.setattr(tiktok, "init_upload", self.init)
        monkeypatch.setattr(tiktok, "upload", self.upload)
        monkeypatch.setattr(tiktok, "status", self.status)
        monkeypatch.setattr(tiktok, "refresh", self.refresh)
        monkeypatch.setattr(tiktok, "revoke", lambda *a: self._log("revoke"))

    def _log(self, *what):
        self.calls.append(what)

    def init(self, token, size, *, post_info):
        self._log("init", token, size, post_info)
        if self.fail_init:
            raise self.fail_init
        return "pub-1", "https://upload"

    def upload(self, url, path):
        self._log("upload", url, path.read_bytes())
        if self.fail_upload:
            raise self.fail_upload

    def status(self, token, publish_id):
        self._log("status", publish_id)
        return self.statuses.pop(0)

    def refresh(self, refresh_token, key, secret):
        self._log("refresh", refresh_token)
        return tiktok.Tokens("acces-2", "renouv-2", "open-1", 86400, 31536000, "user.info.basic")


@pytest.fixture
def fake(monkeypatch):
    return FakeTikTok(monkeypatch)


@pytest.fixture
def world(sf, profile, store, keys):
    """Compte avec un clip rendu (fichier dans le stockage) et un compte TikTok relié."""
    with sf() as s:
        u = AppUser(email="sly@ex.fr", username="sly", locale="fr")
        s.add(u)
        s.flush()
        v = Video(url="https://x.y/v", profile_id=profile.id, owner_id=u.id, state="done", title="Vidéo")
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=20, score=8, hook="", reason="", title_idea="Le moment",
                   flags=[], selected=True, prompt_version="select/v1")
        c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=20.0, state="approved")
        s.add(c)
        s.flush()
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=c.id, template_id=tpl.id, path=f"clips/{c.id}/rendu.mp4", duration_s=20.0,
                     size_bytes=11))
        store.put_bytes(f"clips/{c.id}/rendu.mp4", b"video-rendu")
        acc = SocialAccount(user_id=u.id, platform="tiktok", external_id="open-1", display_name="Sly",
                            access_token=secretbox.seal("acces-1"), refresh_token=secretbox.seal("renouv-1"),
                            access_expires_at=NOW + timedelta(hours=20), refresh_expires_at=NOW + timedelta(days=300),
                            scopes="", status="ok")
        s.add(acc)
        s.commit()
        return {"user": u.id, "clip": c.id, "account": acc.id}


def _post(sf, world, **kw):
    req = social.PostRequest(**{"mode": "direct", "caption": "Le moment #fyp", "privacy": "SELF_ONLY", **kw})
    with sf() as s:
        post = social.create_post(s, s.get(AppUser, world["user"]), s.get(Clip, world["clip"]),
                                  s.get(SocialAccount, world["account"]), req, CREATOR, 20.0, now=NOW)
        s.commit()
        return post.id


def _run(sf, at=NOW):
    return social.step(sf, now_fn=lambda: at)


def _get(sf, post_id) -> SocialPost:
    with sf() as s:
        return s.get(SocialPost, post_id)


# ------------------------------------------------------------------------------------------------ règles

def test_rules_privacy_required_and_branded_never_private():
    base = dict(mode="direct", caption="x")
    with pytest.raises(social.PostRefused, match="qui peut voir"):
        social.check_request(social.PostRequest(**base), CREATOR, 20, NOW)
    with pytest.raises(social.PostRefused) as e:
        social.check_request(social.PostRequest(**base, privacy="SELF_ONLY", brand_content=True), CREATOR, 20, NOW)
    assert e.value.code == "branded_private"
    with pytest.raises(social.PostRefused) as e:
        social.check_request(social.PostRequest(**base, privacy="PUBLIC_TO_EVERYONE"), CREATOR, 20, NOW)
    assert e.value.code == "privacy"
    with pytest.raises(social.PostRefused) as e:
        social.check_request(social.PostRequest(**base, privacy="SELF_ONLY", allow_duet=True), CREATOR, 20, NOW)
    assert e.value.code == "interaction"
    assert social.check_request(social.PostRequest(mode="draft"), CREATOR, 20, NOW) == NOW


def test_rules_duration_caption_and_schedule_window():
    ok = dict(mode="direct", privacy="SELF_ONLY")
    with pytest.raises(social.PostRefused) as e:
        social.check_request(social.PostRequest(**ok), CREATOR, 700, NOW)
    assert e.value.code == "too_long"
    with pytest.raises(social.PostRefused) as e:
        social.check_request(social.PostRequest(**ok, caption="😀" * 1101), CREATOR, 20, NOW)   # 2 202 unités UTF-16
    assert e.value.code == "caption_too_long"
    for delta in (timedelta(minutes=2), timedelta(days=31)):
        with pytest.raises(social.PostRefused) as e:
            social.check_request(social.PostRequest(**ok, scheduled_at=NOW + delta), CREATOR, 20, NOW)
        assert e.value.code == "schedule"
    at = NOW + timedelta(days=2)
    assert social.check_request(social.PostRequest(**ok, scheduled_at=at), CREATOR, 20, NOW) == at


def test_one_active_post_per_clip_and_cancel(sf, world):
    post_id = _post(sf, world, scheduled_at=NOW + timedelta(hours=3))
    with pytest.raises(social.PostRefused) as e:
        _post(sf, world)
    assert e.value.code == "already"
    with sf() as s:
        social.cancel(s.get(SocialPost, post_id))
        s.commit()
    _post(sf, world)


def test_access_list_and_all(sf, world, keys):
    with sf() as s:
        user = s.get(AppUser, world["user"])
        assert not social.can_use(s, user)
        social.set_access(s, f"{user.id},99")
        assert social.can_use(s, user)
        social.set_access(s, "all")
        assert social.can_use(s, user)


# ------------------------------------------------------------------------------------------------- envoi

def test_immediate_direct_post_is_sent_then_published(sf, world, fake):
    post_id = _post(sf, world)
    assert _run(sf)
    p = _get(sf, post_id)
    assert p.state == "processing" and p.publish_id == "pub-1" and p.attempts == 1
    init = next(c for c in fake.calls if c[0] == "init")
    assert init[1] == "acces-1" and init[2] == 11
    assert init[3] == {"title": "Le moment #fyp", "privacy_level": "SELF_ONLY", "disable_comment": True,
                       "disable_duet": True, "disable_stitch": True, "brand_content_toggle": False,
                       "brand_organic_toggle": False}
    assert ("upload", "https://upload", b"video-rendu") in fake.calls
    fake.statuses = [tiktok.Status("PROCESSING_UPLOAD", None, None)]
    assert _run(sf, NOW + timedelta(seconds=10))
    assert _get(sf, post_id).state == "processing"
    fake.statuses = [tiktok.Status("PUBLISH_COMPLETE", None, "7311")]
    assert _run(sf, NOW + timedelta(seconds=30))
    p = _get(sf, post_id)
    assert p.state == "published" and p.post_id == "7311" and p.error is None
    assert not _run(sf, NOW + timedelta(minutes=5))


def test_draft_goes_to_inbox_without_post_info(sf, world, fake):
    post_id = _post(sf, world, mode="draft", privacy=None)
    _run(sf)
    init = next(c for c in fake.calls if c[0] == "init")
    assert init[3] is None and not any(c[0] == "creator" for c in fake.calls)
    fake.statuses = [tiktok.Status("SEND_TO_USER_INBOX", None, None)]
    _run(sf, NOW + timedelta(seconds=10))
    assert _get(sf, post_id).state == "inbox"


def test_scheduled_post_waits_for_its_time(sf, world, fake):
    post_id = _post(sf, world, scheduled_at=NOW + timedelta(hours=2))
    assert not _run(sf, NOW + timedelta(hours=1))
    assert _get(sf, post_id).state == "scheduled"
    assert _run(sf, NOW + timedelta(hours=2, seconds=1))
    assert _get(sf, post_id).state == "processing"


def test_network_errors_retry_then_fail_with_email_when_scheduled(sf, world, fake):
    post_id = _post(sf, world, scheduled_at=NOW + timedelta(hours=1))
    fake.fail_upload = tiktok.TikTokError("envoi du fichier : réseau (ConnectError)", retry=True)
    at = NOW + timedelta(hours=1)
    _run(sf, at)
    p = _get(sf, post_id)
    assert p.state == "scheduled" and p.scheduled_at == at + timedelta(minutes=1) and p.publish_id is None
    _run(sf, at + timedelta(minutes=1))
    assert _get(sf, post_id).scheduled_at == at + timedelta(minutes=6)
    _run(sf, at + timedelta(minutes=6))
    p = _get(sf, post_id)
    assert p.state == "failed" and "réseau" in p.error and p.attempts == 3
    with sf() as s:
        mails = s.query(EmailOutbox).all()
    assert [m.template for m in mails] == ["tiktok_failed"] and mails[0].to_email == "sly@ex.fr"


def test_refused_by_tiktok_fails_at_once_without_email_when_immediate(sf, world, fake):
    post_id = _post(sf, world)
    fake.fail_init = tiktok.TikTokError("début de la publication refusé (HTTP 403, spam_risk_too_many_posts)")
    _run(sf)
    p = _get(sf, post_id)
    assert p.state == "failed" and "spam_risk" in p.error
    with sf() as s:
        assert s.query(EmailOutbox).count() == 0


def test_privacy_no_longer_allowed_at_send_time(sf, world, fake):
    post_id = _post(sf, world, privacy="MUTUAL_FOLLOW_FRIENDS")
    fake.creator = tiktok.Creator(**{**CREATOR.__dict__, "privacy_options": ["SELF_ONLY"]})
    _run(sf)
    p = _get(sf, post_id)
    assert p.state == "failed" and "confidentialité" in p.error
    assert not any(c[0] == "init" for c in fake.calls)


def test_expired_access_token_is_refreshed_and_kept(sf, world, fake):
    with sf() as s:
        s.get(SocialAccount, world["account"]).access_expires_at = NOW + timedelta(minutes=2)
        s.commit()
    _post(sf, world)
    _run(sf)
    assert ("refresh", "renouv-1") in fake.calls
    assert next(c for c in fake.calls if c[0] == "init")[1] == "acces-2"
    with sf() as s:
        acc = s.get(SocialAccount, world["account"])
        assert secretbox.open_(acc.access_token) == "acces-2" and acc.access_expires_at > NOW + timedelta(hours=20)


def test_refused_refresh_marks_account_to_reconnect(sf, world, fake, monkeypatch):
    with sf() as s:
        s.get(SocialAccount, world["account"]).access_expires_at = NOW - timedelta(minutes=1)
        s.commit()

    def refused(*a):
        raise tiktok.TikTokError("renouvellement du jeton refusé (HTTP 400, invalid_grant)", auth=True)
    monkeypatch.setattr(tiktok, "refresh", refused)
    post_id = _post(sf, world)
    _run(sf)
    assert _get(sf, post_id).state == "failed" and "reconnecter" in _get(sf, post_id).error
    with sf() as s:
        assert s.get(SocialAccount, world["account"]).status == "reconnect"


def test_interrupted_send_is_resumed_from_tiktok_status(sf, world, fake):
    """Bail expiré (worker redémarré) : TikTok a déjà la publication → état relu, pas de second envoi."""
    post_id = _post(sf, world)
    with sf() as s:
        p = s.get(SocialPost, post_id)
        p.state, p.locked_until, p.publish_id, p.attempts = "sending", NOW - timedelta(seconds=1), "pub-0", 1
        s.commit()
    fake.statuses = [tiktok.Status("PUBLISH_COMPLETE", None, None)]
    _run(sf)
    assert _get(sf, post_id).state == "published"
    assert not any(c[0] == "init" for c in fake.calls)


def test_interrupted_send_without_publish_id_is_sent_again(sf, world, fake):
    post_id = _post(sf, world)
    with sf() as s:
        p = s.get(SocialPost, post_id)
        p.state, p.locked_until, p.attempts = "sending", NOW - timedelta(seconds=1), 1
        s.commit()
    _run(sf)
    p = _get(sf, post_id)
    assert p.state == "processing" and p.attempts == 2


def test_running_lease_is_not_taken(sf, world, fake):
    post_id = _post(sf, world)
    with sf() as s:
        p = s.get(SocialPost, post_id)
        p.state, p.locked_until = "sending", NOW + timedelta(minutes=5)
        s.commit()
    assert not _run(sf)


def test_processing_for_an_hour_fails(sf, world, fake):
    post_id = _post(sf, world)
    _run(sf)
    fake.statuses = [tiktok.Status("PROCESSING_UPLOAD", None, None)]
    _run(sf, NOW + timedelta(hours=1, minutes=1))
    assert _get(sf, post_id).state == "failed"


def test_disconnect_cancels_scheduled_posts_and_revokes(sf, world, fake):
    post_id = _post(sf, world, scheduled_at=NOW + timedelta(hours=3))
    with sf() as s:
        social.disconnect(s, s.get(SocialAccount, world["account"]))
        s.commit()
    assert ("revoke",) in fake.calls
    p = _get(sf, post_id)
    assert p.state == "cancelled" and p.account_id is None
