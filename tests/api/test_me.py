import os

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, ClipMetadata, Moment, Render, Task, Template, Video
from clipfactory.storage import clip_dir
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import make_test_video

pytestmark = pytest.mark.video


@pytest.fixture
def client(sf, profile, data_dir, monkeypatch, tmp_path):
    from clipfactory.settings import get_settings
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("CF_CONFIG_DIR", str(cfg))
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def seed(sf, profile, owner_id, *, rendered=True, title="Vidéo A"):
    with sf() as s:
        v = Video(url=f"https://x.y/{title}", title=title, channel="Chaîne", duration_s=600,
                  profile_id=profile.id, owner_id=owner_id)
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=10, end_s=40, score=8, hook="L'accroche", reason="", title_idea="Idée",
                   flags=[], selected=True, prompt_version="v")
        c = Clip(video_id=v.id, moment=m, start_s=10, end_s=40, state="to_review", qa_score=8.5)
        s.add(c)
        s.flush()
        s.add(ClipMetadata(clip_id=c.id, platform="tiktok", title="Titre TikTok", description="desc",
                           hashtags=["#a"]))
        if rendered:
            path = clip_dir(v.id, c.id) / "renders" / "classic.mp4"
            make_test_video(path, seconds=2)
            tpl = s.query(Template).filter_by(name="classic").one()
            s.add(Render(clip_id=c.id, template_id=tpl.id, path=str(path), duration_s=30,
                         size_bytes=path.stat().st_size))
        s.commit()
        return v.id, c.id


def test_me_videos_lists_only_own(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    other = make_user(sf, "autre@ex.fr")
    seed(sf, profile, me.id, title="A")
    seed(sf, profile, other.id, title="B")
    second = seed(sf, profile, me.id, title="C", rendered=False)
    assert client.get("/me/videos").status_code == 401
    login(client, "moi@ex.fr")
    data = client.get("/me/videos").json()
    assert [v["title"] for v in data] == ["C", "A"]            # plus récente d'abord
    card = data[1]["clips"][0]
    assert card == {"id": card["id"], "title": "Titre TikTok", "duration": 30.0, "status": "to_review",
                    "edited": False, "has_render": True}
    assert data[0]["clips"][0]["has_render"] is False and data[0]["clips"][0]["id"] == second[1]


def test_clip_status_values(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    _, cid = seed(sf, profile, me.id)
    login(client, "moi@ex.fr")
    status = lambda: client.get(f"/me/clips/{cid}").json()["status"]
    with sf() as s:
        s.add(Task(kind="render", state="running", clip_id=cid, payload={}))
        s.commit()
    assert status() == "rendering"
    with sf() as s:
        s.query(Task).one().state = "failed"
        s.commit()
    assert status() == "failed"
    with sf() as s:
        s.query(Task).delete()
        s.get(Clip, cid).state = "approved"
        s.commit()
    assert status() == "ready"


def test_me_clip_detail(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    make_user(sf, "autre@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    login(client, "autre@ex.fr")
    assert client.get(f"/me/clips/{cid}").status_code == 404
    client.cookies.clear()
    login(client, "moi@ex.fr")
    d = client.get(f"/me/clips/{cid}").json()
    assert d["render_url"] == f"/clips/{cid}/render?template=classic" and d["hook"] == "L'accroche"
    assert d["metadata"]["tiktok"] == {"title": "Titre TikTok", "description": "desc", "hashtags": ["#a"]}
    assert d["video"] == {"id": vid, "title": "Vidéo A"} and d["qa_score"] == 8.5


def test_render_file_missing_on_disk(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    os.remove(clip_dir(vid, cid) / "renders" / "classic.mp4")
    login(client, "moi@ex.fr")
    d = client.get(f"/me/clips/{cid}").json()
    assert d["has_render"] is False and d["render_url"] is None
    assert client.get(f"/clips/{cid}/thumb.jpg").status_code == 404


def test_thumbnail_created_and_cached(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    login(client, "moi@ex.fr")
    r = client.get(f"/clips/{cid}/thumb.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    thumb = clip_dir(vid, cid) / "thumb.jpg"
    mtime = thumb.stat().st_mtime_ns
    assert client.get(f"/clips/{cid}/thumb.jpg").status_code == 200
    assert thumb.stat().st_mtime_ns == mtime                    # en cache
    render = clip_dir(vid, cid) / "renders" / "classic.mp4"
    os.utime(render, ns=(mtime + 10**9, mtime + 10**9))          # rendu plus récent → miniature refaite
    client.get(f"/clips/{cid}/thumb.jpg")
    assert thumb.stat().st_mtime_ns > mtime


def test_landing_public_and_restricted(client, sf, profile, tmp_path):
    from clipfactory.settings import get_settings
    me = make_user(sf, "moi@ex.fr")
    _, shown = seed(sf, profile, me.id, title="A")
    _, hidden = seed(sf, profile, me.id, title="B")
    (get_settings().config_dir / "landing.yaml").write_text(f"demo_clips: [{shown}, 9999]\n")
    data = client.get("/landing").json()
    assert "product_name" not in data and len(data["plans"]) == 3
    assert data["demo"] == [{"id": shown, "title": "Titre TikTok", "duration": 30.0}]   # 9999 absent : ignoré
    assert client.get(f"/landing/clips/{shown}/video").status_code == 200
    assert client.get(f"/landing/clips/{hidden}/video").status_code == 404


def test_thumbnail_of_corrupt_render_is_404(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    (clip_dir(vid, cid) / "renders" / "classic.mp4").write_bytes(b"pas une video")
    login(client, "moi@ex.fr")
    r = client.get(f"/clips/{cid}/thumb.jpg")
    assert r.status_code == 404 and r.json()["detail"] == "miniature indisponible"
    folder = clip_dir(vid, cid)
    assert sorted(p.name for p in folder.iterdir()) == ["renders"]   # ni miniature ni fichier temporaire


def test_thumbnail_of_short_render_uses_first_frame(client, sf, profile):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    make_test_video(clip_dir(vid, cid) / "renders" / "classic.mp4", seconds=0.5)
    login(client, "moi@ex.fr")
    assert client.get(f"/clips/{cid}/thumb.jpg").status_code == 200
    assert sorted(p.name for p in clip_dir(vid, cid).iterdir()) == ["renders", "thumb.jpg"]
