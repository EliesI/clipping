import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, Moment, Render, Template, Video
from clipfactory.settings import get_settings
from clipfactory.storage import asset_key, qa_key, render_key, source_key, thumb_key, transcript_key
from tests.api.conftest import ORIGIN, follow_signed, login, make_user
from tests.helpers import put_json, put_test_video

pytestmark = pytest.mark.video


@pytest.fixture
def client(sf, profile, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


@pytest.fixture
def owned(sf, profile, data_dir, tmp_path):
    """Un clip rendu appartenant à proprio@ex.fr ; autre@ex.fr existe aussi."""
    owner = make_user(sf, "proprio@ex.fr")
    make_user(sf, "autre@ex.fr")
    with sf() as s:
        v = Video(url="https://x.y/v", profile_id=profile.id, owner_id=owner.id)
        s.add(v)
        s.flush()
        # source et transcription : la route de l'éditeur et la source vidéo répondent alors 200 au propriétaire
        put_test_video(source_key(v.id), tmp_path, seconds=8, size="640x360")
        put_json(transcript_key(v.id), {"words": []})
        m = Moment(video_id=v.id, start_s=0, end_s=6, score=8, hook="h", reason="", title_idea="T", flags=[],
                   selected=True, prompt_version="v")
        c = Clip(video_id=v.id, moment=m, start_s=0, end_s=6, state="to_review")
        s.add(c)
        s.flush()
        key = render_key(v.id, c.id, "classic")
        local = put_test_video(key, tmp_path, seconds=2)
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=c.id, template_id=tpl.id, path=key, duration_s=2, size_bytes=local.stat().st_size))
        s.commit()
        return {"clip": c.id, "video": v.id}


OWNER_GETS = [("/clips/{clip}/render", 307), ("/clips/{clip}/editor", 200), ("/videos/{video}/source", 307),
              ("/clips/{clip}/montage/status?since=0", 200)]
ADMIN_ROUTES = [("get", "/videos"), ("get", "/videos/{video}"), ("get", "/clips"), ("get", "/clips/{clip}"),
                ("patch", "/clips/{clip}"), ("post", "/clips/{clip}/rerender"), ("post", "/clips/{clip}/regen-meta"),
                ("get", "/tasks"), ("post", "/tasks/1/retry"), ("post", "/videos"),
                ("put", "/admin/videos/{video}/cam")]


@pytest.mark.parametrize("path,code", OWNER_GETS)
def test_owner_routes(client, owned, path, code):
    url = path.format(**owned)
    assert client.get(url, follow_redirects=False).status_code == 401      # sans session
    login(client, "autre@ex.fr")
    assert client.get(url, follow_redirects=False).status_code == 404      # compte d'un autre : on ne révèle rien
    client.cookies.clear()
    login(client, "proprio@ex.fr")
    assert client.get(url, follow_redirects=False).status_code == code     # propriétaire


def test_owner_write_needs_origin(client, owned):
    login(client, "proprio@ex.fr")
    url = f"/clips/{owned['clip']}/montage"
    assert client.put(url, json={"version": 0, "montage": None}, headers={"Origin": "https://evil.example"}).status_code == 403


def _png() -> bytes:
    import cv2
    import numpy as np
    return cv2.imencode(".png", np.zeros((20, 20, 3), np.uint8))[1].tobytes()


MONTAGE = {"trim": {"start": 0.0, "end": 6.0}, "style": {"template": "classic"}}
# (méthode, chemin, arguments de la requête, code attendu pour le propriétaire)
OWNER_ROUTES = [
    ("put", "/clips/{clip}/montage", {"json": {"version": 0, "montage": MONTAGE}}, 200),
    ("put", "/clips/{clip}/assets/img.png", {"content": "png"}, 200),
    ("post", "/clips/{clip}/montage/render", {}, 202),               # aucun montage : rendu de la version originale
    ("post", "/clips/{clip}/montage/preview.ass", {"json": MONTAGE}, 409),  # clip non analysé : refus métier
    ("get", "/clips/{clip}/qa.png", {}, 307),
    ("get", "/clips/{clip}/thumb.jpg", {}, 307),
    ("get", "/clips/{clip}/assets/deja.png", {}, 307),
    ("get", "/me/clips/{clip}", {}, 200),
]


@pytest.mark.parametrize("method,path,kwargs,owner_code", OWNER_ROUTES, ids=[f"{m} {p}" for m, p, _, _ in OWNER_ROUTES])
def test_owner_routes_write_and_files(client, owned, sf, store, method, path, kwargs, owner_code):
    store.put_bytes(qa_key(owned["video"], owned["clip"]), _png())
    store.put_bytes(asset_key(owned["video"], owned["clip"], "deja.png"), _png())
    if kwargs.get("content") == "png":
        kwargs = {"content": _png()}
    url = path.format(**owned)
    call = getattr(client, method)
    if method == "get":
        kwargs = {**kwargs, "follow_redirects": False}
    assert call(url, **kwargs).status_code == 401                  # sans session (Origin permis présent)
    login(client, "autre@ex.fr")
    assert call(url, **kwargs).status_code == 404                  # compte d'un autre
    client.cookies.clear()
    login(client, "proprio@ex.fr")
    r = call(url, **kwargs)
    assert r.status_code == owner_code, r.text                     # propriétaire


@pytest.mark.parametrize("method,path", ADMIN_ROUTES)
def test_admin_routes_refuse_sessions(client, owned, method, path):
    login(client, "proprio@ex.fr")
    r = getattr(client, method)(path.format(**owned), **({"json": {}} if method in ("post", "patch", "put") else {}))
    assert r.status_code == 403


def test_admin_token_opens_admin_and_owner_routes(client, owned):
    h = {"X-Admin-Token": "test-admin"}
    assert client.get("/clips", headers=h).status_code == 200
    assert client.get(f"/clips/{owned['clip']}/render", headers=h, follow_redirects=False).status_code == 307
    assert client.get("/clips", headers={"X-Admin-Token": "mauvais"}).status_code == 403


def test_empty_admin_token_closes_admin_routes(client, monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_ADMIN_TOKEN", "")
    get_settings.cache_clear()
    assert client.get("/clips", headers={"X-Admin-Token": ""}).status_code == 403


def test_fonts_stay_public(client):
    assert client.get("/fonts?name=DejaVu Sans").status_code == 200


def test_assign_owner(client, sf, profile):
    h = {"X-Admin-Token": "test-admin"}
    make_user(sf, "moi@ex.fr")
    with sf() as s:
        free = [Video(url=f"https://x.y/{i}", profile_id=profile.id) for i in range(2)]
        s.add_all(free)
        s.commit()
        ids = [v.id for v in free]
    r = client.post("/admin/assign-owner", json={"email": "Moi@ex.fr"}, headers=h)
    assert r.status_code == 200 and sorted(r.json()["video_ids"]) == ids
    assert client.get(f"/videos/{ids[0]}", headers=h).json()["owner_email"] == "moi@ex.fr"
    # détacher une vidéo précise, puis la rattacher de nouveau
    assert client.post("/admin/assign-owner", json={"email": None, "video_ids": [ids[0]]}, headers=h).status_code == 200
    assert client.get(f"/videos/{ids[0]}", headers=h).json()["owner_email"] is None
    assert client.post("/admin/assign-owner", json={"email": None}, headers=h).status_code == 422
    assert client.post("/admin/assign-owner", json={"email": "inconnu@ex.fr"}, headers=h).status_code == 404


def test_delete_user(client, sf):
    h = {"X-Admin-Token": "test-admin"}
    make_user(sf, "jetable@ex.fr")
    assert client.delete("/admin/users/jetable@ex.fr", headers=h).status_code == 204
    assert client.delete("/admin/users/jetable@ex.fr", headers=h).status_code == 404


def test_set_and_clear_webcam_box(client, sf, profile):
    h = {"X-Admin-Token": "test-admin"}
    with sf() as s:
        v = Video(url="https://x.y/cam", profile_id=profile.id, width=1920, height=1080)
        s.add(v)
        s.commit()
        vid = v.id
    r = client.put(f"/admin/videos/{vid}/cam", json={"box": [16, 266, 304, 168]}, headers=h)
    assert r.status_code == 200 and r.json() == {"video_id": vid, "cam_box": [16, 266, 304, 168]}
    with sf() as s:
        assert s.get(Video, vid).cam_box == [16, 266, 304, 168]
    assert client.put(f"/admin/videos/{vid}/cam", json={"box": None}, headers=h).json()["cam_box"] is None
    with sf() as s:
        assert s.get(Video, vid).cam_box is None
    r = client.put(f"/admin/videos/{vid}/cam", json={"box": []}, headers=h)     # « pas de webcam » forcé
    assert r.status_code == 200 and r.json()["cam_box"] == []
    with sf() as s:
        assert s.get(Video, vid).cam_box == []
    for bad in ([16, 266, 304], [16, 266, 0, 168], [-1, 266, 304, 168], [1800, 266, 304, 168]):
        assert client.put(f"/admin/videos/{vid}/cam", json={"box": bad}, headers=h).status_code == 422, bad
    assert client.put("/admin/videos/999/cam", json={"box": None}, headers=h).status_code == 404


def test_file_routes_redirect_to_working_signed_links(client, owned, store):
    login(client, "proprio@ex.fr")
    clip, video = owned["clip"], owned["video"]
    r = client.get(f"/clips/{clip}/render?template=classic", follow_redirects=False)
    assert follow_signed(r).headers["content-type"] == "video/mp4"
    r = client.get(f"/clips/{clip}/render?template=classic&download=1", follow_redirects=False)
    follow_signed(r, attachment=f"clipy-clip-{clip}.mp4")
    follow_signed(client.get(f"/videos/{video}/source", follow_redirects=False))
    thumb = follow_signed(client.get(f"/clips/{clip}/thumb.jpg", follow_redirects=False))
    assert thumb.headers["content-type"] == "image/jpeg" and thumb.content[:2] == b"\xff\xd8"


def test_missing_file_is_404(client, owned, store):
    login(client, "proprio@ex.fr")
    store.delete(render_key(owned["video"], owned["clip"], "classic"))
    assert client.get(f"/clips/{owned['clip']}/render", follow_redirects=False).status_code == 404
    assert client.get(f"/clips/{owned['clip']}/qa.png", follow_redirects=False).status_code == 404


def test_expired_clip_and_source(client, owned, sf):
    from clipfactory.queue import utcnow
    login(client, "proprio@ex.fr")
    with sf() as s:
        s.get(Video, owned["video"]).source_expired_at = utcnow()
        s.commit()
    r = client.get(f"/videos/{owned['video']}/source", follow_redirects=False)
    assert r.status_code == 404 and r.json()["detail"] == "Source expirée : retouche impossible"
    assert client.get(f"/clips/{owned['clip']}/editor").json()["source_available"] is False
    with sf() as s:
        s.get(Clip, owned["clip"]).files_expired_at = utcnow()
        s.commit()
    r = client.get(f"/clips/{owned['clip']}/render", follow_redirects=False)
    assert r.status_code == 404 and r.json()["detail"] == "Clip expiré"
    assert client.get(f"/clips/{owned['clip']}/editor").status_code == 410
    me = client.get(f"/me/clips/{owned['clip']}").json()
    assert me["expired"] is True and me["render_url"] is None and me["has_render"] is False


def test_storage_down_is_503(client, owned, monkeypatch):
    login(client, "proprio@ex.fr")
    monkeypatch.setenv("CF_S3_ENDPOINT", "http://127.0.0.1:1")
    get_settings.cache_clear()
    r = client.get(f"/clips/{owned['clip']}/render", follow_redirects=False)
    assert r.status_code == 503 and r.json()["detail"] == "Stockage indisponible, réessaie dans un instant"


def test_upload_goes_to_storage(client, owned, store):
    login(client, "proprio@ex.fr")
    assert client.put(f"/clips/{owned['clip']}/assets/mon image.png", content=_png()).status_code == 200
    assert store.exists(asset_key(owned["video"], owned["clip"], "mon_image.png"))
    assert "mon_image.png" in client.get(f"/clips/{owned['clip']}/editor").json()["assets"]


@pytest.mark.parametrize("name", ["--format=/usr/share/fonts/../../../etc/passwd", "-f", "../../etc/passwd",
                                  "/etc/passwd", "a" * 101, "DejaVu\nSans"])
def test_fonts_refuse_options_and_paths(client, name):
    # un nom lu comme une option de fc-match ou un chemin hors des polices ne sert jamais de fichier
    r = client.get("/fonts", params={"name": name})
    assert r.status_code == 404 and b"root:" not in r.content
