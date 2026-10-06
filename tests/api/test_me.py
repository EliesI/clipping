import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, ClipMetadata, Moment, Render, Task, Template, Video
from clipfactory.storage import render_key, thumb_key
from tests.api.conftest import ORIGIN, follow_signed, login, make_user
from tests.helpers import make_test_video, put_test_video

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
            key = render_key(v.id, c.id, "classic")
            with tempfile.TemporaryDirectory() as d:
                local = put_test_video(key, Path(d), seconds=2)
                size = local.stat().st_size
            tpl = s.query(Template).filter_by(name="classic").one()
            s.add(Render(clip_id=c.id, template_id=tpl.id, path=key, duration_s=30,
                         size_bytes=size))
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
                    "edited": False, "has_render": True, "potential": 80}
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
    assert (d["potential"], d["kind"], d["badges"], d["qa_issues"]) == (80, None, [], [])
    with sf() as s:
        c = s.get(Clip, cid)
        c.qa_report = {"checks": {"cut_start": True, "cut_end": False, "loudness": False}}
        c.moment.criteria = {"kind": "podcast", "criteria": {}, "badges": ["value"]}
        c.video.kind = "podcast"
        s.commit()
    d = client.get(f"/me/clips/{cid}").json()
    assert (d["kind"], d["badges"], d["qa_issues"]) == ("podcast", ["value"], ["cut_end", "loudness"])


def test_expired_clip_has_no_render(client, sf, profile):
    from clipfactory.queue import utcnow
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    with sf() as s:
        s.get(Clip, cid).files_expired_at = utcnow()
        s.commit()
    login(client, "moi@ex.fr")
    d = client.get(f"/me/clips/{cid}").json()
    assert d["expired"] is True and d["has_render"] is False and d["render_url"] is None
    assert client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False).status_code == 404


def test_thumbnail_created_and_cached(client, sf, profile, store, tmp_path):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    login(client, "moi@ex.fr")
    r = client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False)
    assert follow_signed(r).headers["content-type"] == "image/jpeg"
    key = thumb_key(vid, cid)
    first = store.stat(key)
    assert follow_signed(client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False))
    assert store.stat(key).etag == first.etag and store.stat(key).last_modified == first.last_modified   # en cache
    time.sleep(1.1)                                              # horodatage du stockage à la seconde
    other = make_test_video(tmp_path / "autre.mp4", seconds=2, size="640x360")
    store.put_file(render_key(vid, cid, "classic"), other)       # rendu plus récent → miniature refaite
    client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False)
    assert store.stat(key).last_modified > first.last_modified


def test_landing_demos_are_public_storage_files(client, store):
    from clipfactory.settings import get_settings
    store.put_bytes("landing/demo-1.mp4", b"x")
    (get_settings().config_dir / "landing.yaml").write_text(
        "demos:\n  - {key: landing/demo-1.mp4, title: A, duration: 30}\n")
    data = client.get("/landing").json()
    assert "product_name" not in data and len(data["plans"]) == 3
    assert data["demo"] == [{"id": 1, "title": "A", "duration": 30.0}]
    assert client.get("/landing/demos/1/video", follow_redirects=False).status_code == 307
    assert client.get("/landing/demos/2/video", follow_redirects=False).status_code == 404


def test_thumbnail_of_corrupt_render_is_404(client, sf, profile, store):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    store.put_bytes(render_key(vid, cid, "classic"), b"pas une video")
    login(client, "moi@ex.fr")
    r = client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False)
    assert r.status_code == 404 and r.json()["detail"] == "miniature indisponible"
    assert not store.exists(thumb_key(vid, cid))                     # pas de miniature


def test_thumbnail_of_short_render_uses_first_frame(client, sf, profile, store, tmp_path):
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)
    put_test_video(render_key(vid, cid, "classic"), tmp_path, seconds=0.5)
    login(client, "moi@ex.fr")
    assert follow_signed(client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False)).content[:2] == b"\xff\xd8"
    assert store.exists(thumb_key(vid, cid))


def test_thumbnail_timeout_is_404(client, sf, profile, store, monkeypatch):
    import subprocess

    from clipfactory.api import me as me_mod
    me = make_user(sf, "moi@ex.fr")
    vid, cid = seed(sf, profile, me.id)

    def slow(*a, **kw):
        assert kw.get("timeout") == 60
        raise subprocess.TimeoutExpired("ffmpeg", 60)

    monkeypatch.setattr(me_mod.subprocess, "run", slow)
    login(client, "moi@ex.fr")
    r = client.get(f"/clips/{cid}/thumb.jpg", follow_redirects=False)
    assert r.status_code == 404 and r.json()["detail"] == "miniature indisponible"
