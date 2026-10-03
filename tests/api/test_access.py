import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, Moment, Render, Template, Video
from clipfactory.storage import clip_dir, video_dir
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import make_test_video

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
def owned(sf, profile, data_dir):
    """Un clip rendu appartenant à proprio@ex.fr ; autre@ex.fr existe aussi."""
    owner = make_user(sf, "proprio@ex.fr")
    make_user(sf, "autre@ex.fr")
    with sf() as s:
        v = Video(url="https://x.y/v", profile_id=profile.id, owner_id=owner.id)
        s.add(v)
        s.flush()
        # source et transcription : la route de l'éditeur et la source vidéo répondent alors 200 au propriétaire
        make_test_video(video_dir(v.id) / "source.mp4", seconds=8, size="640x360")
        (video_dir(v.id) / "transcript.json").write_text('{"words": []}')
        m = Moment(video_id=v.id, start_s=0, end_s=6, score=8, hook="h", reason="", title_idea="T", flags=[],
                   selected=True, prompt_version="v")
        c = Clip(video_id=v.id, moment=m, start_s=0, end_s=6, state="to_review")
        s.add(c)
        s.flush()
        path = clip_dir(v.id, c.id) / "renders" / "classic.mp4"
        make_test_video(path, seconds=2)
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=c.id, template_id=tpl.id, path=str(path), duration_s=2, size_bytes=path.stat().st_size))
        s.commit()
        return {"clip": c.id, "video": v.id}


OWNER_GETS = ["/clips/{clip}/render", "/clips/{clip}/editor", "/videos/{video}/source",
              "/clips/{clip}/montage/status?since=0"]
ADMIN_ROUTES = [("get", "/videos"), ("get", "/videos/{video}"), ("get", "/clips"), ("get", "/clips/{clip}"),
                ("patch", "/clips/{clip}"), ("post", "/clips/{clip}/rerender"), ("post", "/clips/{clip}/regen-meta"),
                ("get", "/tasks"), ("post", "/tasks/1/retry"), ("post", "/videos"),
                ("put", "/admin/videos/{video}/cam")]


@pytest.mark.parametrize("path", OWNER_GETS)
def test_owner_routes(client, owned, path):
    url = path.format(**owned)
    assert client.get(url).status_code == 401                       # sans session
    login(client, "autre@ex.fr")
    assert client.get(url).status_code == 404                       # compte d'un autre : on ne révèle rien
    client.cookies.clear()
    login(client, "proprio@ex.fr")
    assert client.get(url).status_code == 200                       # propriétaire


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
    ("post", "/clips/{clip}/montage/render", {}, 409),               # aucun montage enregistré : refus métier
    ("post", "/clips/{clip}/montage/preview.ass", {"json": MONTAGE}, 409),  # clip non analysé : refus métier
    ("get", "/clips/{clip}/qa.png", {}, 200),
    ("get", "/clips/{clip}/thumb.jpg", {}, 200),
    ("get", "/clips/{clip}/assets/deja.png", {}, 200),
    ("get", "/me/clips/{clip}", {}, 200),
]


@pytest.mark.parametrize("method,path,kwargs,owner_code", OWNER_ROUTES, ids=[f"{m} {p}" for m, p, _, _ in OWNER_ROUTES])
def test_owner_routes_write_and_files(client, owned, sf, method, path, kwargs, owner_code):
    from clipfactory.storage import assets_dir
    folder = clip_dir(owned["video"], owned["clip"])
    (folder / "qa.png").write_bytes(_png())
    assets_dir(owned["video"], owned["clip"]).mkdir(parents=True, exist_ok=True)
    (assets_dir(owned["video"], owned["clip"]) / "deja.png").write_bytes(_png())
    if kwargs.get("content") == "png":
        kwargs = {"content": _png()}
    url = path.format(**owned)
    call = getattr(client, method)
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
    assert client.get(f"/clips/{owned['clip']}/render", headers=h).status_code == 200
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
