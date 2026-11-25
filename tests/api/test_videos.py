import httpx
import pytest
import yt_dlp
from fastapi.testclient import TestClient

from clipfactory import credits
from clipfactory.api import videos as videos_api
from clipfactory.api.app import app, get_session
from clipfactory.db.models import AppUser, CreditEntry, Task, Video
from clipfactory.storage import upload_key, upload_meta_key
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import make_disguised_video, make_test_video

YT = "https://www.youtube.com/watch?v=abc"
INFO = {"title": "Vegas", "channel": "Sara", "duration": 600.0, "thumbnail": "https://i.ytimg.com/x.jpg"}


@pytest.fixture
def client(sf, profile, store):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    videos_api._PROBES.clear()
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


@pytest.fixture
def links(monkeypatch):
    """Liens connus de yt-dlp simulé : url → infos (ou exception levée)."""
    known, calls = {}, []

    def probe_url(url):
        calls.append(url)
        value = known.get(url, yt_dlp.utils.DownloadError("ERROR: Video unavailable"))
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(videos_api, "probe_url", probe_url)
    return known, calls


def account(sf, client, email="moi@ex.fr", pack=0, minutes=0, unlimited=False):
    """Compte connecté, avec un pack de `pack` clips et `minutes` minutes d'analyse."""
    u = make_user(sf, email)
    with sf() as s:
        s.get(AppUser, u.id).unlimited = unlimited
        if pack or minutes:
            credits.grant_pack(s, u.id, credits.Quota(clips=pack, minutes=minutes), f"cs_{u.id}")
        s.commit()
    login(client, email)
    return u


def upload(client, path, name=None):
    data = path.read_bytes()
    r = client.post("/me/uploads", json={"filename": name or path.name, "size": len(data)})
    assert r.status_code == 201, r.text
    up = r.json()
    for n in range(1, up["parts"] + 1):
        chunk = data[(n - 1) * up["part_size"]:n * up["part_size"]]
        assert client.put(f"/me/uploads/{up['upload_id']}/parts/{n}", content=chunk).status_code == 204
    return up["upload_id"], client.post(f"/me/uploads/{up['upload_id']}/complete")


def test_probe_link(client, sf, links):
    known, _ = links
    known[YT] = INFO
    known["https://www.twitch.tv/videos/1"] = {**INFO, "uploader": "streamer", "channel": None}
    known["https://x.y/prive"] = yt_dlp.utils.DownloadError("ERROR: Private video. Sign in")
    known["https://www.twitch.tv/videos/2"] = yt_dlp.utils.DownloadError(
        "ERROR: [twitch:vod] v2: You must be logged into an account that has access to this subscriber-only content")
    known["https://x.y/liste"] = {"_type": "playlist", "entries": []}
    known["https://x.y/direct"] = {"title": "Live", "is_live": True, "duration": None}
    account(sf, client)
    r = client.post("/me/videos/probe", json={"url": "https://youtu.be/abc"})
    assert r.status_code == 200 and r.json() == {"url": YT, "title": "Vegas", "channel": "Sara", "duration_s": 600.0,
                                                 "thumbnail": INFO["thumbnail"], "profile": "default", "max_clip_s": 90,
                                                     "kind": "vlog", "game_category": None}
    r = client.post("/me/videos/probe", json={"url": "https://www.twitch.tv/videos/1"})
    assert r.json()["profile"] == "twitch" and r.json()["channel"] == "streamer"
    for url, code in [("pas un lien", "bad_url"), ("ftp://x.y/v", "bad_url"), ("https://x.y/prive", "private"),
                      ("https://www.twitch.tv/videos/2", "sub_only"),
                      ("https://x.y/absent", "unavailable"), ("https://x.y/liste", "playlist"),
                      ("https://x.y/direct", "no_duration")]:
        r = client.post("/me/videos/probe", json={"url": url})
        assert r.status_code == 422 and r.json()["detail"]["code"] == code, url


def test_unsupported_site_message_is_422(client, sf, links):
    links[0]["https://x.y/site"] = yt_dlp.utils.DownloadError("ERROR: [generic] No suitable extractor for this URL")
    account(sf, client)
    r = client.post("/me/videos/probe", json={"url": "https://x.y/site"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "unavailable"


def test_generic_links_are_unsupported(client, sf):
    # vrai yt-dlp, sans réseau : l'extracteur générique est exclu, une adresse interne n'est jamais lue
    account(sf, client)
    for url in ("http://minio:9000/clipy-test/x.mp4", "http://api:8000/me", "http://169.254.169.254/latest/"):
        r = client.post("/me/videos/probe", json={"url": url})
        assert r.status_code == 422 and r.json()["detail"]["code"] == "unavailable", url


def test_add_video_by_link_reserves_and_queues(client, sf, links):
    known, calls = links
    known[YT] = INFO
    u = account(sf, client, pack=20)
    client.post("/me/videos/probe", json={"url": YT})
    r = client.post("/me/videos", json={"url": "https://youtu.be/abc", "start_s": 60, "end_s": 120.5})
    assert r.status_code == 201, r.text
    assert r.json()["credits_reserved"] == 1 and r.json()["existing"] is False and r.json()["mode"] == "direct"
    assert calls == [YT]                                   # l'ajout réutilise l'aperçu
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.owner_id, v.url, v.title, v.channel) == (u.id, YT, "Vegas", "Sara")
        assert (v.range_start_s, v.range_end_s, v.credits_reserved, v.minutes_reserved) == (60, 120.5, 1, 0)   # un clip
        assert [t.kind for t in s.query(Task).filter_by(video_id=v.id)] == ["ingest"]
        assert credits.balance(s, u.id) == (0, 19)
    again = client.post("/me/videos", json={"url": YT, "start_s": 60, "end_s": 120.5})
    assert again.status_code == 200 and again.json()["existing"] is True and again.json()["id"] == r.json()["id"]
    with sf() as s:
        assert credits.balance(s, u.id) == (0, 19)             # même lien, même plage : aucun débit


def test_same_link_other_range_is_a_new_video(client, sf, links):
    links[0][YT] = INFO
    u = account(sf, client, pack=30, minutes=30)
    first = client.post("/me/videos", json={"url": YT, "start_s": 0, "end_s": 60})
    other = client.post("/me/videos", json={"url": YT, "start_s": 300, "end_s": 360})   # autre passage de la rediff
    assert first.status_code == other.status_code == 201 and other.json()["id"] != first.json()["id"]
    whole = client.post("/me/videos", json={"url": YT})
    whole_again = client.post("/me/videos", json={"url": YT})                           # les deux sans plage
    assert whole.status_code == 201 and whole_again.status_code == 200
    assert whole_again.json()["id"] == whole.json()["id"] and whole_again.json()["existing"] is True
    with sf() as s:
        assert credits.balance(s, u.id) == (0, 30 - 2)                       # 2 clips
        assert credits.balance(s, u.id, credits.MINUTES) == (0, 30 - 10)     # recherche : 10 min analysées


def test_whole_video_has_no_range(client, sf, links):
    links[0][YT] = INFO
    account(sf, client, minutes=20)
    r = client.post("/me/videos", json={"url": YT, "profile": "default"})
    assert r.json()["credits_reserved"] == 0 and r.json()["mode"] == "choose"
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.range_start_s, v.range_end_s, v.credits_reserved, v.minutes_reserved) == (None, None, 0, 10)
        assert (v.preanalysis_s, v.preanalysis_credits) == (600, 0)      # recherche : minutes commencées de la plage
        assert (v.state, v.duration_s) == ("preanalyzing", 600)


def test_range_bounds(client, sf, links):
    known, _ = links
    account(sf, client, pack=100)
    for i in range(6):
        known[f"https://x.y/{i}"] = {**INFO, "duration": 600.0}
    cases = [({"start_s": 0, "end_s": 9.9}, 422), ({"start_s": 50, "end_s": 40}, 422), ({"end_s": 602}, 422),
             ({"start_s": 600, "end_s": 600.5}, 422), ({"start_s": -1}, 422)]
    for i, (rng, status) in enumerate(cases):
        r = client.post("/me/videos", json={"url": f"https://x.y/{i}", **rng})
        assert r.status_code == status, (rng, r.text)
    r = client.post("/me/videos", json={"url": "https://x.y/5", "start_s": 590, "end_s": 600.6})   # durée arrondie
    assert r.status_code == 201 and r.json()["credits_reserved"] == 1
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.range_start_s, v.range_end_s) == (590, 600.0)
    assert client.post("/me/videos", json={"url": YT, "profile": "inconnu"}).json()["detail"]["code"] == "bad_profile"


def test_insufficient_credits_is_402_without_video(client, sf, links):
    links[0][YT] = {**INFO, "duration": 1200.0}
    u = account(sf, client, pack=50, minutes=9)
    r = client.post("/me/videos", json={"url": YT, "start_s": 0, "end_s": 601})   # plus de 10 min : pas de montée directe
    assert r.status_code == 402
    assert r.json()["detail"] == {"code": "insufficient_credits", "needed": 11, "available": 9, "unit": "minutes"}
    with sf() as s:
        assert s.query(Video).count() == 0 and s.query(Task).count() == 0
        assert credits.balance(s, u.id, credits.MINUTES) == (0, 9) and credits.balance(s, u.id) == (0, 50)


def test_without_minutes_a_ten_minute_video_is_built_directly(client, sf, links):
    links[0][YT] = INFO
    u = account(sf, client, pack=10, minutes=0)                        # plus d'heures de rediff
    q = client.get("/me/preanalysis/quote", params={"seconds": 600}).json()
    assert (q["direct"], q["direct_clips"]) == (True, 4)
    r = client.post("/me/videos", json={"url": YT})                    # 10 min : montée directe, 4 clips réservés
    assert r.status_code == 201 and r.json()["mode"] == "direct"
    with sf() as s:
        v = s.get(Video, r.json()["id"])
        assert (v.state, v.credits_reserved, v.minutes_reserved) == ("queued", 4, 0)
        assert credits.balance(s, u.id) == (0, 6) and credits.balance(s, u.id, credits.MINUTES) == (0, 0)


def test_short_video_without_clips_is_402(client, sf, links):
    links[0][YT] = INFO
    account(sf, client, minutes=600)                                   # des minutes, aucun clip
    r = client.post("/me/videos", json={"url": YT, "start_s": 0, "end_s": 60})
    assert r.status_code == 402
    assert r.json()["detail"] == {"code": "insufficient_credits", "needed": 1, "available": 0, "unit": "clips"}
    with sf() as s:
        assert s.query(Video).count() == 0


def test_too_many_in_progress(client, sf, profile, links):
    known, _ = links
    known[YT] = INFO
    u = account(sf, client, pack=100)
    with sf() as s:
        s.add_all([Video(profile_id=profile.id, owner_id=u.id, state=st) for st in ("queued", "processing", "queued")])
        s.add(Video(profile_id=profile.id, owner_id=u.id, state="done"))
        s.commit()
    r = client.post("/me/videos", json={"url": YT})
    assert r.status_code == 429 and r.json()["detail"]["message"] == "Attends la fin d'un traitement"
    other = TestClient(app, headers={"Origin": ORIGIN})
    vip = account(sf, other, "vip@ex.fr", unlimited=True)
    with sf() as s:
        s.add_all([Video(profile_id=profile.id, owner_id=vip.id, state="queued") for _ in range(3)])
        s.commit()
    r = other.post("/me/videos", json={"url": YT})
    assert r.status_code == 201                              # compte sans limite : ni plafond ni débit
    with sf() as s:
        entries = s.query(CreditEntry).filter_by(user_id=vip.id).all()
        assert [(e.delta, e.unit, e.pool) for e in entries] == [(-10, "minutes", "none")]   # tracé seulement
        assert credits.balance(s, vip.id, credits.MINUTES) == (0, 0)
        assert s.get(Video, r.json()["id"]).preanalysis_s == 600          # recherche tracée en secondes


@pytest.mark.video          # envoi réel et ffprobe
def test_upload_flow_then_add(client, sf, tmp_path):
    u = account(sf, client, pack=10)
    upload_id, done = upload(client, make_test_video(tmp_path / "talk.mov", seconds=12))
    assert done.status_code == 200 and done.json()["filename"] == "talk.mov"
    assert abs(done.json()["duration_s"] - 12) < 0.2
    r = client.post("/me/videos", json={"upload_id": upload_id, "end_s": 11})
    assert r.status_code == 201 and r.json()["credits_reserved"] == 1 and r.json()["title"] == "talk"
    with sf() as s:
        assert s.get(Video, r.json()["id"]).source_path == upload_key(u.id, upload_id)


@pytest.mark.video          # envoi réel et ffprobe
def test_same_upload_twice_returns_existing_video(client, sf, tmp_path):
    u = account(sf, client, pack=10)
    upload_id, _ = upload(client, make_test_video(tmp_path / "talk.mp4", seconds=12))
    first = client.post("/me/videos", json={"upload_id": upload_id})
    again = client.post("/me/videos", json={"upload_id": upload_id})
    assert again.status_code == 200 and again.json() == {**first.json(), "existing": True}
    with sf() as s:
        assert credits.balance(s, u.id) == (0, 9)


def test_upload_rejects_bad_parts_and_other_accounts(client, sf, store):
    account(sf, client)
    assert client.post("/me/uploads", json={"filename": "virus.exe", "size": 10}).json()["detail"]["code"] == "bad_format"
    r = client.post("/me/uploads", json={"filename": "film.mkv", "size": 5 * 1024 ** 3})
    assert r.status_code == 413 and r.json()["detail"]["code"] == "too_big"
    up = client.post("/me/uploads", json={"filename": "court.webm", "size": 100}).json()
    assert up["parts"] == 1 and up["part_size"] == videos_api.PART_SIZE
    path = f"/me/uploads/{up['upload_id']}"
    assert client.post(f"{path}/complete").json()["detail"]["code"] == "missing_parts"
    assert client.put(f"{path}/parts/2", content=b"x" * 100).json()["detail"]["code"] == "bad_part"
    assert client.put(f"{path}/parts/1", content=b"x" * 99).json()["detail"]["code"] == "bad_part"
    assert client.put("/me/uploads/zzz.mp4/parts/1", content=b"x").json()["detail"]["code"] == "unknown_upload"
    other = TestClient(app, headers={"Origin": ORIGIN})
    account(sf, other, "autre@ex.fr")
    r = other.put(f"{path}/parts/1", content=b"x" * 100)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "unknown_upload"
    r = other.post("/me/videos", json={"upload_id": up["upload_id"]})
    assert r.status_code == 404


@pytest.mark.video          # envoi réel et ffprobe
def test_unreadable_upload_is_415_and_deleted(client, sf, store, tmp_path):
    u = account(sf, client)
    bad = tmp_path / "faux.mp4"
    bad.write_bytes(b"pas une video" * 10)
    upload_id, done = upload(client, bad)
    assert done.status_code == 415 and done.json()["detail"]["code"] == "unreadable"
    key = upload_key(u.id, upload_id)
    assert not store.exists(key) and not store.exists(upload_meta_key(key))


@pytest.mark.video
@pytest.mark.parametrize("kind", ["hls", "flv"])
def test_upload_outside_allowed_formats_is_415(client, sf, store, tmp_path, kind):
    # le format est détecté d'après le contenu : une liste HLS ferait lire ses segments (réseau interne)
    u = account(sf, client)
    upload_id, done = upload(client, make_disguised_video(tmp_path / "faux.mp4", kind))
    assert done.status_code == 415 and done.json()["detail"]["code"] == "unreadable"
    assert not store.exists(upload_key(u.id, upload_id))


def test_profiles_login_and_origin(client, sf):
    assert client.get("/me/profiles").status_code == 401
    assert client.post("/me/videos", json={"url": YT}).status_code == 401
    account(sf, client)
    assert client.get("/me/profiles").json() == ["default"]
    no_origin = TestClient(app)
    no_origin.cookies = client.cookies
    assert no_origin.post("/me/videos", json={"url": YT}).status_code == 403


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/watch?v=abc", "https://youtu.be/abc?t=3", "https://m.youtube.com/shorts/abc",
    "https://www.youtube.com/live/abc", "https://www.youtube.com/embed/abc"])
def test_youtube_id_all_forms(url):
    from clipfactory.urls import youtube_id
    assert youtube_id(url) == "abc"
    assert youtube_id("https://www.twitch.tv/videos/1") is None


@pytest.mark.parametrize("iso,seconds", [("PT1H2M3S", 3723), ("PT45S", 45), ("PT10M", 600), ("P1DT1H", 90000),
                                         ("P0D", 0), (None, 0), ("nope", 0)])
def test_iso_duration(iso, seconds):
    assert videos_api.iso_duration_s(iso) == seconds


def _settings(monkeypatch, **kw):
    from types import SimpleNamespace
    monkeypatch.setattr(videos_api, "get_settings",
                        lambda: SimpleNamespace(youtube_api_key=kw.get("key", ""),
                                                youtube_ingest_on_gpu=kw.get("gpu", False),
                                                youtube_public=kw.get("public", True)))


def _fake_api(monkeypatch, payload):
    seen = {}

    def get(url, **kw):
        seen.update(url=url, **kw)
        return httpx.Response(200, json=payload, request=httpx.Request("GET", url))
    monkeypatch.setattr(videos_api.httpx, "get", get)
    return seen


def test_probe_via_youtube_api(client, sf, links, monkeypatch):
    _settings(monkeypatch, key="K")
    seen = _fake_api(monkeypatch, {"items": [{
        "snippet": {"title": "Vegas", "channelTitle": "Sara", "liveBroadcastContent": "none",
                    "thumbnails": {"medium": {"url": "m.jpg"}, "high": {"url": "h.jpg"}}},
        "contentDetails": {"duration": "PT1H2M3S"}}]})
    account(sf, client)
    r = client.post("/me/videos/probe", json={"url": "https://youtu.be/abc"})
    assert r.status_code == 200, r.text
    assert r.json() == {"url": YT, "title": "Vegas", "channel": "Sara", "duration_s": 3723.0,
                        "thumbnail": "h.jpg", "profile": "default", "max_clip_s": 90, "kind": "podcast"}
    assert seen["params"]["id"] == "abc" and seen["timeout"] == 10
    assert links[1] == []                                  # yt-dlp non sollicité


def test_probe_youtube_api_rejections(client, sf, links, monkeypatch):
    _settings(monkeypatch, key="K")
    account(sf, client)
    _fake_api(monkeypatch, {"items": []})
    r = client.post("/me/videos/probe", json={"url": YT})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "unavailable")
    _fake_api(monkeypatch, {"items": [{"snippet": {"liveBroadcastContent": "live"},
                                       "contentDetails": {"duration": "PT0S"}}]})
    r = client.post("/me/videos/probe", json={"url": YT})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "no_duration")


def test_youtube_routes_to_ingest_remote_when_enabled(client, sf, links, monkeypatch):
    known, _ = links
    known[YT] = INFO
    known["https://www.twitch.tv/videos/1"] = INFO
    account(sf, client, pack=20)
    _settings(monkeypatch, gpu=True)
    a = client.post("/me/videos", json={"url": YT, "end_s": 60}).json()["id"]
    b = client.post("/me/videos", json={"url": "https://www.twitch.tv/videos/1", "end_s": 60}).json()["id"]
    with sf() as s:
        assert [t.kind for t in s.query(Task).filter_by(video_id=a)] == ["ingest_remote"]
        assert [t.kind for t in s.query(Task).filter_by(video_id=b)] == ["ingest"]


def test_customer_youtube_link_refused_and_owner_notified(client, sf, links, monkeypatch):
    """Sans proxy, rien ne télécharge YouTube pour un client : lien refusé (aperçu et ajout), propriétaire prévenu."""
    from clipfactory import pilotage
    sent = []
    monkeypatch.setattr(pilotage, "_start", sent.extend)
    known, calls = links
    known[YT] = INFO
    known["https://www.twitch.tv/videos/1"] = INFO
    _settings(monkeypatch, key="K", public=False)
    u = account(sf, client, pack=20)
    r = client.post("/me/videos/probe", json={"url": "https://youtu.be/abc"})
    assert r.status_code == 422
    assert r.json()["detail"] == {"code": "youtube_unavailable",
                                  "message": "YouTube est indisponible pour le moment : envoie le fichier de la vidéo."}
    r = client.post("/me/videos", json={"url": YT, "end_s": 60})
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "youtube_unavailable")
    assert len(sent) == 2 and all("moi@ex.fr" in m and YT in m for m in sent)
    assert calls == []                                             # ni yt-dlp ni API YouTube
    with sf() as s:
        assert s.query(Video).filter_by(owner_id=u.id).count() == 0
        assert sum(credits.balance(s, u.id)) == 20                 # rien de réservé
    assert client.post("/me/videos", json={"url": "https://www.twitch.tv/videos/1", "end_s": 60}).status_code == 201


def test_youtube_public_keeps_youtube_links(client, sf, links, monkeypatch):
    from clipfactory import pilotage
    sent = []
    monkeypatch.setattr(pilotage, "_start", sent.extend)
    known, _ = links
    known[YT] = INFO
    _settings(monkeypatch, public=True)
    account(sf, client, pack=20)
    assert client.post("/me/videos/probe", json={"url": YT}).status_code == 200
    assert client.post("/me/videos", json={"url": YT, "end_s": 60}).status_code == 201
    assert sent == []
