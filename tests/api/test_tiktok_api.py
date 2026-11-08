"""Routes TikTok (spec 2026-10-13) : fonction cachée aux comptes non autorisés, connexion du compte (state vérifié,
autorisations exigées, jetons chiffrés), écran de publication, création, annulation et reprogrammation."""
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from clipfactory import secretbox, social, tiktok
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, Clip, Moment, Render, SocialAccount, SocialPost, Template, Video
from clipfactory.settings import get_settings
from tests.api.conftest import ORIGIN, admin_token, login, make_user  # noqa: F401

CREATOR = tiktok.Creator(nickname="Sly", username="sly", avatar_url=None, privacy_options=["SELF_ONLY"],
                         comment_disabled=False, duet_disabled=False, stitch_disabled=False, max_duration_s=600)
TOKENS = tiktok.Tokens("acces-1", "renouv-1", "open-1", 86400, 31536000, "user.info.basic,video.upload,video.publish")


@pytest.fixture
def client(sf, profile, store, monkeypatch):
    monkeypatch.setenv("CF_TIKTOK_CLIENT_KEY", "cle")
    monkeypatch.setenv("CF_TIKTOK_CLIENT_SECRET", "secret")
    monkeypatch.setenv("CF_TOKEN_KEY", secretbox.new_key())
    monkeypatch.setenv("CF_TIKTOK_AUDITED", "true")
    get_settings.cache_clear()
    monkeypatch.setattr(tiktok, "exchange_code", lambda *a: TOKENS)
    monkeypatch.setattr(tiktok, "profile", lambda t: tiktok.Profile("open-1", "Sly", None))
    monkeypatch.setattr(tiktok, "creator_info", lambda t, **kw: CREATOR)
    monkeypatch.setattr(tiktok, "revoke", lambda *a: None)

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def user(sf, client):
    u = make_user(sf, "sly@ex.fr")
    login(client, "sly@ex.fr")
    return u


def _allow(sf, user_id):
    with sf() as s:
        social.set_access(s, str(user_id))
        s.commit()


def _clip(sf, profile, user_id, state="approved"):
    with sf() as s:
        v = Video(url="https://x.y/v", profile_id=profile.id, owner_id=user_id, state="done", title="Vidéo")
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=20, score=8, hook="", reason="", title_idea="Le moment", flags=[],
                   selected=True, prompt_version="select/v1")
        c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=20.0, state=state)
        s.add(c)
        s.flush()
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=c.id, template_id=tpl.id, path=f"clips/{c.id}/r.mp4", duration_s=20.0, size_bytes=10))
        s.commit()
        return c.id


def _start(client):
    """Départ vers TikTok ; le cookie de l'aller-retour est limité à /backend/tiktok (adresse vue par le navigateur) :
    remis sans chemin pour le client de test."""
    r = client.get("/tiktok/start", follow_redirects=False)
    assert r.status_code == 302
    client.cookies.set(tiktok.COOKIE, r.cookies.get(tiktok.COOKIE))
    return r, parse_qs(urlsplit(r.headers["location"]).query)


def _connect(client):
    _, q = _start(client)
    return client.get(f"/tiktok/callback?state={q['state'][0]}&code=abc", follow_redirects=False)


def test_before_audit_drafts_only_with_caption_link(sf, client, user, profile, monkeypatch):
    monkeypatch.setenv("CF_TIKTOK_AUDITED", "false")
    get_settings.cache_clear()
    _allow(sf, user.id)
    clip_id = _clip(sf, profile, user.id)
    _connect(client)
    assert client.get("/tiktok/account").json()["direct"] is False
    r = client.post(f"/clips/{clip_id}/tiktok", json={"mode": "direct", "caption": "x", "privacy": "SELF_ONLY"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "direct_unavailable"
    post = client.post(f"/clips/{clip_id}/tiktok", json={"mode": "draft", "caption": "Il craque 😳 #fyp"}).json()
    token = post["caption_token"]
    client.cookies.clear()                                                  # page publique, sans connexion
    assert client.get(f"/tiktok/caption/{token}").json() == {"caption": "Il craque 😳 #fyp"}
    assert client.get(f"/tiktok/caption/{post['id']}-faux").status_code == 404
    with sf() as s:
        s.get(SocialPost, post["id"]).created_at = datetime.now(timezone.utc) - timedelta(days=15)
        s.commit()
    assert client.get(f"/tiktok/caption/{token}").status_code == 404     # lien expiré


def test_hidden_from_accounts_not_allowed(client, user):
    assert client.get("/tiktok/account").json() == {"enabled": False, "account": None}
    assert client.get("/tiktok/start", follow_redirects=False).status_code == 404
    assert client.post("/clips/1/tiktok", json={"mode": "draft"}).status_code == 404


def test_connect_flow_stores_encrypted_tokens(sf, client, user):
    _allow(sf, user.id)
    r, q = _start(client)
    assert r.headers["location"].startswith(tiktok.AUTH_URL) and q["client_key"] == ["cle"]
    assert q["scope"] == ["user.info.basic,video.upload,video.publish"]
    assert q["redirect_uri"] == ["http://localhost:3010/backend/tiktok/callback"]
    r = client.get(f"/tiktok/callback?state={q['state'][0]}&code=abc", follow_redirects=False)
    assert r.headers["location"].endswith("/fr/app/settings?onglet=accounts&tiktok=ok")
    with sf() as s:
        acc = s.query(SocialAccount).one()
        assert acc.external_id == "open-1" and "acces-1" not in acc.access_token
        assert secretbox.open_(acc.access_token) == "acces-1"
    assert client.get("/tiktok/account").json()["account"]["display_name"] == "Sly"


def test_callback_with_wrong_state_or_missing_scopes(sf, client, user, monkeypatch):
    _allow(sf, user.id)
    _start(client)
    r = client.get("/tiktok/callback?state=autre&code=abc", follow_redirects=False)
    assert r.headers["location"].endswith("tiktok=erreur")
    monkeypatch.setattr(tiktok, "exchange_code",
                        lambda *a: tiktok.Tokens("a", "r", "o", 1, 1, "user.info.basic"))
    assert _connect(client).headers["location"].endswith("tiktok=autorisations")
    r = client.get("/tiktok/callback?error=access_denied", follow_redirects=False)
    assert r.headers["location"].endswith("tiktok=annule")
    with sf() as s:
        assert s.query(SocialAccount).count() == 0


def test_publish_now_then_list_and_refuse_duplicate(sf, client, user, profile):
    _allow(sf, user.id)
    clip_id = _clip(sf, profile, user.id)
    assert client.post(f"/clips/{clip_id}/tiktok", json={"mode": "draft"}).json()["detail"]["code"] == "no_account"
    _connect(client)
    creator = client.get("/tiktok/creator").json()
    assert creator["privacy_options"] == ["SELF_ONLY"] and creator["display_name"] == "Sly"
    r = client.post(f"/clips/{clip_id}/tiktok", json={"mode": "direct", "caption": "Le moment", "privacy": "SELF_ONLY"})
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "scheduled" and r.json()["scheduled"] is False
    r = client.post(f"/clips/{clip_id}/tiktok", json={"mode": "draft"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "already"
    posts = client.get(f"/clips/{clip_id}/tiktok").json()["posts"]
    assert [p["mode"] for p in posts] == ["direct"]


def test_publish_rules_reported(sf, client, user, profile):
    _allow(sf, user.id)
    clip_id = _clip(sf, profile, user.id)
    _connect(client)
    r = client.post(f"/clips/{clip_id}/tiktok", json={"mode": "direct", "caption": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "privacy"
    not_ready = _clip(sf, profile, user.id, state="auto_rejected")
    r = client.post(f"/clips/{not_ready}/tiktok", json={"mode": "draft"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_ready"


def test_schedule_cancel_and_reschedule(sf, client, user, profile):
    _allow(sf, user.id)
    clip_id = _clip(sf, profile, user.id)
    _connect(client)
    at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    post = client.post(f"/clips/{clip_id}/tiktok", json={"mode": "draft", "scheduled_at": at}).json()
    assert post["scheduled"] is True
    later = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    r = client.patch(f"/tiktok/posts/{post['id']}", json={"scheduled_at": later})
    assert r.status_code == 200 and r.json()["scheduled_at"][:16] == later[:16]
    r = client.post(f"/tiktok/posts/{post['id']}/cancel")
    assert r.json()["state"] == "cancelled"
    assert client.post(f"/tiktok/posts/{post['id']}/cancel").status_code == 422


def test_other_users_post_and_clip_are_hidden(sf, client, user, profile):
    _allow(sf, user.id)
    other = make_user(sf, "autre@ex.fr")
    clip_id = _clip(sf, profile, other.id)
    _connect(client)
    assert client.post(f"/clips/{clip_id}/tiktok", json={"mode": "draft"}).status_code == 404
    with sf() as s:
        p = SocialPost(user_id=other.id, clip_id=clip_id, mode="draft", scheduled_at=datetime.now(timezone.utc),
                       state="scheduled")
        s.add(p)
        s.commit()
        pid = p.id
    assert client.post(f"/tiktok/posts/{pid}/cancel").status_code == 404


def test_disconnect(sf, client, user):
    _allow(sf, user.id)
    _connect(client)
    assert client.delete("/tiktok/account").json() == {"ok": True}
    assert client.get("/tiktok/account").json() == {"enabled": True, "direct": True, "account": None}
    with sf() as s:
        assert s.query(SocialAccount).count() == 0 and s.get(AppUser, user.id) is not None


def test_admin_sets_access(sf, client, user, admin_token):
    h = {"x-admin-token": admin_token}
    assert client.put("/admin/tiktok/access", json={"value": str(user.id)}, headers=h).json() == {"value": str(user.id)}
    assert client.get("/tiktok/account").json()["enabled"] is True
    assert client.put("/admin/tiktok/access", json={"value": "x"}, headers=h).status_code == 422
    assert client.put("/admin/tiktok/access", json={"value": "all"}).status_code == 403
