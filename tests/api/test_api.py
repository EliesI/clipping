import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session, normalize_url
from clipfactory.db.models import Clip, ClipMetadata, Moment, Render, Task, TaskState, Template
from clipfactory.storage import qa_key, render_key, source_key
from tests.api.conftest import follow_signed
from tests.helpers import make_test_video, put_test_video

pytestmark = pytest.mark.video


@pytest.fixture
def client(sf, profile, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


@pytest.mark.parametrize("url", ["https://youtu.be/abc?t=5", "https://m.youtube.com/watch?v=abc&feature=share",
                                 "https://www.youtube.com/shorts/abc", "https://youtube.com/watch?v=abc"])
def test_normalize_youtube(url):
    assert normalize_url(url) == "https://www.youtube.com/watch?v=abc"


def test_normalize_other_strips_tracking():
    assert normalize_url("https://Example.com/v?id=1&utm_source=x#frag") == "https://example.com/v?id=1"


def test_submit_url_enqueues_ingest(client, sf):
    r = client.post("/videos", json={"url": "https://youtu.be/abc", "profile": "default"})
    assert r.status_code == 201 and r.json()["existing"] is False
    with sf() as s:
        assert [t.kind for t in s.query(Task)] == ["ingest"]


def test_submit_same_url_returns_existing(client):
    first = client.post("/videos", json={"url": "https://www.youtube.com/watch?v=abc&t=10", "profile": "default"})
    again = client.post("/videos", json={"url": "https://youtu.be/abc", "profile": "default"})
    assert again.status_code == 200 and again.json()["existing"] is True
    assert again.json()["id"] == first.json()["id"]


def test_submit_errors(client, data_dir):
    assert client.post("/videos", json={"url": "https://x.y/z", "profile": "nope"}).status_code == 404
    assert client.post("/videos", json={"path": "absent.mp4", "profile": "default"}).status_code == 400
    assert client.post("/videos", json={"profile": "default"}).status_code == 422
    make_test_video(data_dir / "inbox" / "ok.mp4")
    assert client.post("/videos", json={"path": "ok.mp4", "profile": "default"}).status_code == 201


def seed_clip(sf, data_dir):
    from clipfactory.db.models import Video

    with sf() as s:
        v = Video(url="https://www.youtube.com/watch?v=zz", profile_id=1)
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
                   selected=True, prompt_version="select/v1")
        clip = Clip(video_id=v.id, moment=m, start_s=0, end_s=30, state="to_review")
        s.add(clip)
        s.flush()
        s.add(ClipMetadata(clip_id=clip.id, platform="youtube", title="a", description="b", hashtags=["#x"]))
        s.commit()
        return v.id, clip.id


def test_clip_listing_detail_and_patch(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    assert [c["id"] for c in client.get("/clips", params={"state": "to_review"}).json()] == [cid]
    detail = client.get(f"/clips/{cid}").json()
    assert detail["metadata"]["youtube"]["title"] == "a"
    r = client.patch(f"/clips/{cid}", json={"state": "approved", "metadata": {"youtube": {"title": "nouveau"}}})
    assert r.status_code == 200
    with sf() as s:
        row = s.query(ClipMetadata).filter_by(clip_id=cid, platform="youtube").one()
        assert row.title == "nouveau" and row.edited and s.get(Clip, cid).state == "approved"
    assert client.get(f"/videos/{vid}").json()["clips"][0]["state"] == "approved"


def test_rerender_regen_and_retry(client, sf, data_dir, tmp_path):
    vid, cid = seed_clip(sf, data_dir)
    put_test_video(source_key(vid), tmp_path)
    assert client.post(f"/clips/{cid}/rerender", json={"template": "absent"}).status_code == 404
    assert client.post(f"/clips/{cid}/rerender", json={"template": "classic"}).status_code == 202
    assert client.post(f"/clips/{cid}/regen-meta").status_code == 202
    with sf() as s:
        tasks = {t.kind: t for t in s.query(Task)}
        assert tasks["render"].payload == {"template": "classic", "chain": False}
        assert tasks["metadata"].payload == {"clip_ids": [cid]}
        tasks["render"].state, tasks["render"].attempts, tasks["render"].error = TaskState.FAILED, 3, "x"
        s.commit()
        rid = tasks["render"].id
    assert client.post(f"/tasks/{rid}/retry").status_code == 200
    assert client.post(f"/tasks/{rid}/retry").status_code == 409  # déjà en attente
    assert [t["state"] for t in client.get("/tasks", params={"state": "pending"}).json()] == ["pending", "pending"]


def test_render_file(client, sf, data_dir, tmp_path):
    vid, cid = seed_clip(sf, data_dir)
    assert client.get(f"/clips/{cid}/render", follow_redirects=False).status_code == 404
    key = render_key(vid, cid, "classic")
    path = put_test_video(key, tmp_path)
    with sf() as s:
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=cid, template_id=tpl.id, path=key, duration_s=2, size_bytes=path.stat().st_size))
        s.commit()
    r = client.get(f"/clips/{cid}/render", follow_redirects=False)
    assert follow_signed(r).headers["content-type"] == "video/mp4"


def test_qa_sheet_file(client, sf, data_dir, store):
    vid, cid = seed_clip(sf, data_dir)
    assert client.get(f"/clips/{cid}/qa.png", follow_redirects=False).status_code == 404
    store.put_bytes(qa_key(vid, cid), b"\x89PNG")
    r = client.get(f"/clips/{cid}/qa.png", follow_redirects=False)
    assert follow_signed(r, content=b"\x89PNG").headers["content-type"] == "image/png"


def test_retry_resets_attempts_and_error(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    client.post(f"/clips/{cid}/regen-meta")
    with sf() as s:
        t = s.query(Task).one()
        t.state, t.attempts, t.error = TaskState.FAILED, 4, "boom"
        s.commit()
        tid = t.id
    body = client.post(f"/tasks/{tid}/retry").json()
    assert (body["state"], body["attempts"], body["error"]) == ("pending", 0, None)
    assert client.post("/tasks/9999/retry").status_code == 404


@pytest.mark.parametrize("name", ["..", ".", "sub/x.mp4", "sub", "link.mp4"])
def test_submit_path_rejects_non_files(client, data_dir, tmp_path_factory, name):
    inbox = data_dir / "inbox"
    (inbox / "sub").mkdir(parents=True, exist_ok=True)
    outside = make_test_video(tmp_path_factory.mktemp("out") / "o.mp4")
    (inbox / "link.mp4").symlink_to(outside)
    assert client.post("/videos", json={"path": name, "profile": "default"}).status_code == 400


def test_submit_blank_url(client, data_dir):
    assert client.post("/videos", json={"url": "", "profile": "default"}).status_code == 422
    make_test_video(data_dir / "inbox" / "x.mp4")
    assert client.post("/videos", json={"url": "  ", "path": "x.mp4", "profile": "default"}).status_code == 201


def test_normalize_lookalike_host_not_youtube():
    assert normalize_url("https://evilyoutube.com/watch?v=abc") == "https://evilyoutube.com/watch?v=abc"


def test_limit_clamped(client):
    assert client.get("/videos", params={"limit": 0}).status_code == 422
    assert client.get("/tasks", params={"limit": 501}).status_code == 422


def test_submit_blank_path_is_absent_source(client):
    assert client.post("/videos", json={"path": "", "profile": "default"}).status_code == 422


def test_rerender_without_source_is_conflict(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    r = client.post(f"/clips/{cid}/rerender", json={"template": "classic"})
    assert r.status_code == 409
    with sf() as s:
        assert s.query(Task).count() == 0


def test_retry_video_task_revives_failed_video(client, sf, data_dir):
    from clipfactory.db.models import Video

    with sf() as s:
        v = Video(url="https://www.youtube.com/watch?v=ko", profile_id=1, state="failed", error="boom")
        s.add(v)
        s.flush()
        t = Task(kind="transcribe", video_id=v.id, state=TaskState.FAILED, attempts=3, error="boom")
        s.add(t)
        s.commit()
        vid, tid = v.id, t.id
    assert client.post(f"/tasks/{tid}/retry").status_code == 200
    with sf() as s:
        v = s.get(Video, vid)
        assert (v.state, v.error) == ("processing", None)


def test_retry_clip_task_revives_clip_rejected_by_error(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    with sf() as s:
        c = s.get(Clip, cid)
        c.state, c.qa_report = "auto_rejected", {"error": "boom"}
        t = Task(kind="analyze", clip_id=cid, state=TaskState.FAILED, attempts=3, error="boom")
        s.add(t)
        s.commit()
        tid = t.id
    assert client.post(f"/tasks/{tid}/retry").status_code == 200
    with sf() as s:
        c = s.get(Clip, cid)
        assert (c.state, c.qa_report) == ("analyzing", None)


def test_retry_clip_task_keeps_clip_rejected_by_qa(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    with sf() as s:
        c = s.get(Clip, cid)
        c.state, c.qa_report = "auto_rejected", {"score": 2, "reasons": ["flou"]}
        t = Task(kind="render", clip_id=cid, payload={"chain": False}, state=TaskState.FAILED, attempts=3)
        s.add(t)
        s.commit()
        tid = t.id
    assert client.post(f"/tasks/{tid}/retry").status_code == 200
    with sf() as s:
        assert s.get(Clip, cid).state == "auto_rejected"


def test_rerender_other_template_of_a_edited_clip_is_conflict(client, sf, data_dir, tmp_path):
    from clipfactory.db.models import ClipEdit, Template

    vid, cid = seed_clip(sf, data_dir)
    put_test_video(source_key(vid), tmp_path)
    with sf() as s:
        s.add(Template(name="minimal", config={}))
        s.add(ClipEdit(clip_id=cid, version=1, data={"trim": {"start": 0, "end": 10}, "style": {"template": "classic"}}))
        s.commit()
    r = client.post(f"/clips/{cid}/rerender", json={"template": "minimal"})
    assert r.status_code == 409 and r.json()["detail"] == "ce clip a un montage : change le modèle dans l'éditeur"
    with sf() as s:
        assert s.query(Task).count() == 0
    assert client.post(f"/clips/{cid}/rerender", json={"template": "classic"}).status_code == 202
