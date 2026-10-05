# tests/api/test_editor_api.py
import json

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, Moment, Task
from clipfactory.storage import plan_key, put_json, source_key, subs_key, transcript_key
from tests.api.conftest import follow_signed
from tests.helpers import make_test_video, put_json as put_json_obj, put_test_video
from tests.pipeline.render.test_render import plan_for

pytestmark = pytest.mark.video


@pytest.fixture
def client(sf, profile, data_dir, admin_token):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


@pytest.fixture
def clip_id(sf, profile, data_dir, tmp_path):
    from clipfactory.db.models import Video
    with sf() as s:
        v = Video(url="https://x.y/v", profile_id=profile.id, state="done", width=640, height=360, fps=25.0,
                  fps_str="25/1", duration_s=8.0, title="Vidéo")
        s.add(v)
        s.flush()
        put_test_video(source_key(v.id), tmp_path, seconds=8, size="640x360")
        words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 1.0, "e": 1.4, "p": 1}]
        put_json_obj(transcript_key(v.id), {"words": words})
        m = Moment(video_id=v.id, start_s=0, end_s=6, score=8, hook="", reason="", title_idea="Titre",
                   flags=[], selected=True, prompt_version="select/v1")
        c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=6.0, state="to_review")
        s.add(c)
        s.flush()
        c.plan_path = plan_key(v.id, c.id)
        put_json(c.plan_path, plan_for(150).model_dump_json())
        s.commit()
        return c.id


MONTAGE = {"trim": {"start": 0.0, "end": 6.0}, "style": {"template": "classic"}}


def test_editor_data(client, clip_id):
    d = client.get(f"/clips/{clip_id}/editor").json()
    assert d["clip"]["id"] == clip_id and d["version"] == 0 and d["montage"] is None
    assert d["source_available"] is True and d["word_offset"] == 0 and len(d["words"]) == 2
    assert d["fonts"] and all("scale" in f for f in d["fonts"]) and d["font_files"]


def test_save_conflict_and_validation(client, clip_id):
    r = client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE})
    assert r.status_code == 200 and r.json()["version"] == 1
    assert client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE}).status_code == 409
    bad = {**MONTAGE, "trim": {"start": 0.0, "end": 4.0}}   # 4 s : moins de 5 s, refus
    r = client.put(f"/clips/{clip_id}/montage", json={"version": 1, "montage": bad})
    assert r.status_code == 422 and "5 et 180" in json.dumps(r.json(), ensure_ascii=False)


def test_preview_ass_equals_render_ass(client, clip_id, sf, store):
    from clipfactory.db.models import TaskKind
    from clipfactory.pipeline.render.handler import render
    from clipfactory.queue import enqueue
    mt = {**MONTAGE, "bands": [{"text": "Bande", "start": 1.0, "end": 2.0, "y": 1500}]}
    preview = client.post(f"/clips/{clip_id}/montage/preview.ass", json=mt).text
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": mt})
    with sf() as s:
        clip = s.get(Clip, clip_id)
        render(s, enqueue(s, TaskKind.RENDER, clip_id=clip_id))
        written = store.get_bytes(subs_key(clip.video_id, clip_id, "classic")).decode("utf-8")
    assert preview == written


def test_preview_reports_title_band(client, clip_id, sf, store):
    r = client.post(f"/clips/{clip_id}/montage/preview.ass", json=MONTAGE)
    assert r.status_code == 200 and r.headers["X-Title-Band"] == "0"           # aucun visage connu : pas de bandeau
    with sf() as s:                                                            # visages tout en haut : sous le titre
        clip = s.get(Clip, clip_id)
        plan = plan_for(150)
        for sh in plan.shots:
            sh.tops = [[0.02] * (sh.b - sh.a)] * (2 if sh.sx else 1)
        put_json(clip.plan_path, plan.model_dump_json())
    r = client.post(f"/clips/{clip_id}/montage/preview.ass", json=MONTAGE)
    band = int(r.headers["X-Title-Band"])
    assert band > 0 and band % 2 == 0
    off = client.post(f"/clips/{clip_id}/montage/preview.ass", json={**MONTAGE, "title": {"enabled": False}})
    assert off.headers["X-Title-Band"] == "0"


def test_preview_json_gives_the_same_ass_and_the_phrases(client, clip_id):
    ass = client.post(f"/clips/{clip_id}/montage/preview.ass", json=MONTAGE).text
    r = client.post(f"/clips/{clip_id}/montage/preview", json=MONTAGE)
    body = r.json()
    assert r.status_code == 200 and body["ass"] == ass and body["band"] == 0
    words = [i for p in body["phrases"] for i in p["words"]]
    assert words and words == sorted(words) and all(p["start"] <= p["end"] for p in body["phrases"])
    hidden = {**MONTAGE, "words": {str(words[0]): {"hidden": True}}}
    after = client.post(f"/clips/{clip_id}/montage/preview", json=hidden).json()["phrases"]
    assert words[0] not in [i for p in after for i in p["words"]]


def test_cut_passage_removes_its_words_and_is_validated(client, clip_id):
    first = client.post(f"/clips/{clip_id}/montage/preview", json=MONTAGE).json()["phrases"][0]
    cut = {**MONTAGE, "cuts": [{"start": first["start"], "end": first["end"]}]}
    after = client.post(f"/clips/{clip_id}/montage/preview", json=cut).json()
    assert not set(first["words"]) & {i for p in after["phrases"] for i in p["words"]}
    bad = {**MONTAGE, "cuts": [{"start": MONTAGE["trim"]["start"] - 1, "end": MONTAGE["trim"]["start"] + 1}]}
    r = client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": bad})
    assert r.status_code == 422 and "hors des bornes" in json.dumps(r.json(), ensure_ascii=False)


def test_follow_needs_an_analysis_only_task(client, clip_id, sf):
    from clipfactory.db.models import Task
    seg = {"start": 0.0, "end": 3.0, "follow": [1.0, 0.5, 0.4]}
    mt = {**MONTAGE, "framing": [seg]}
    assert client.post(f"/clips/{clip_id}/montage/preview", json=mt).status_code == 409   # pas encore analysé
    r = client.post(f"/clips/{clip_id}/montage/analyze")
    assert r.status_code == 202 and r.json()["kind"] == "analyze"
    with sf() as s:
        assert s.get(Task, r.json()["id"]).payload == {"then_render": False}
    assert client.post(f"/clips/{clip_id}/montage/analyze").status_code == 409             # déjà en cours


def test_timeline_strip_and_waveform(client, clip_id):
    r = client.get(f"/clips/{clip_id}/editor/strip.jpg", params={"start": 0.4, "end": 2.6})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.headers["x-frames"] == "3"
    assert r.content[:2] == b"\xff\xd8"
    w = client.get(f"/clips/{clip_id}/editor/waveform", params={"start": 0, "end": 2}).json()
    assert w["start"] == 0 and w["rate"] == 20 and 30 <= len(w["peaks"]) <= 40 and max(w["peaks"]) <= 100
    assert client.get(f"/clips/{clip_id}/editor/waveform", params={"start": 5, "end": 2}).status_code == 422


def test_editor_data_gives_dated_beats_only(client, clip_id, sf):
    with sf() as s:
        clip = s.get(Clip, clip_id)
        clip.moment.sources = [{"detail": "chat ×5"}, {"t": 1.5, "kind": "chat", "strength": 0.8, "detail": "chat ×5"}]
        s.commit()
    assert client.get(f"/clips/{clip_id}/editor").json()["beats"] == [
        {"t": 1.5, "kind": "chat", "strength": 0.8, "detail": "chat ×5"}]


def test_asset_upload_checks_type_and_size(client, clip_id, tmp_path):
    img = np.zeros((40, 40, 3), np.uint8)
    ok, png = cv2.imencode(".png", img)
    r = client.put(f"/clips/{clip_id}/assets/mon image.png", content=png.tobytes())
    assert r.status_code == 200 and r.json() == {"name": "mon_image.png", "kind": "image", "duration": None}
    assert client.put(f"/clips/{clip_id}/assets/faux.mp3", content=b"pas du son").status_code == 415
    follow_signed(client.get(f"/clips/{clip_id}/assets/mon_image.png", follow_redirects=False), content=png.tobytes())


def test_render_requires_source_and_montage(client, clip_id, sf, store):
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE})
    r = client.post(f"/clips/{clip_id}/montage/render")
    assert r.status_code == 202
    with sf() as s:
        assert [t.kind for t in s.query(Task).order_by(Task.id)] == ["render"]
        clip = s.get(Clip, clip_id)
        store.delete(source_key(clip.video_id))
    assert client.get(f"/clips/{clip_id}/editor").json()["source_available"] is False
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 409


def test_render_with_wider_trim_chains_analysis(client, clip_id, sf):
    with sf() as s:
        v = s.get(Clip, clip_id).video
        v.duration_s = 60.0
        s.commit()
    wide = {**MONTAGE, "trim": {"start": 0.0, "end": 12.0}}
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": wide})
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 202
    with sf() as s:
        t = s.query(Task).one()
        assert t.kind == "analyze" and t.payload == {"render": {"chain": True}}
    assert client.post(f"/clips/{clip_id}/montage/preview.ass", json=wide).status_code == 409


def test_asset_upload_real_audio_and_video(client, clip_id, tmp_path):
    clip = make_test_video(tmp_path / "b.mp4", seconds=2, size="320x240")
    r = client.put(f"/clips/{clip_id}/assets/b.mp4", content=clip.read_bytes())
    assert r.status_code == 200 and r.json()["kind"] == "video" and r.json()["duration"] == pytest.approx(2, abs=0.2)
    wav = tmp_path / "m.wav"
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(wav)], check=True)
    r = client.put(f"/clips/{clip_id}/assets/m.wav", content=wav.read_bytes())
    assert r.status_code == 200 and r.json()["kind"] == "audio" and r.json()["duration"] == pytest.approx(1, abs=0.2)
    assert client.put(f"/clips/{clip_id}/assets/x.mp4", content=b"rien").status_code == 415


def test_source_ranges(client, clip_id, sf, store):
    with sf() as s:
        vid = s.get(Clip, clip_id).video_id
    import httpx
    r = client.get(f"/videos/{vid}/source", follow_redirects=False)
    assert r.status_code == 307
    got = httpx.get(r.headers["location"], headers={"Range": "bytes=0-99"})
    assert got.status_code == 206 and len(got.content) == 100


def test_status_gives_the_render_once_rendered_even_if_qa_fails(client, clip_id, sf):
    from clipfactory.db.models import Render, Template
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE})
    with sf() as s:
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=clip_id, template_id=tpl.id, path="/tmp/x.mp4", duration_s=6.0, size_bytes=1))
        r = Task(kind="render", clip_id=clip_id, state="done", payload={"chain": True})
        q = Task(kind="qa", clip_id=clip_id, state="running", payload={})
        s.add_all([r, q])
        s.commit()
        since, qid = r.id, q.id
    st = client.get(f"/clips/{clip_id}/montage/status", params={"since": since}).json()
    assert st["render_url"] == f"/clips/{clip_id}/render?template=classic" and st["warnings"] == []
    with sf() as s:
        q = s.get(Task, qid)
        q.state, q.error = "failed", "planche illisible"
        s.commit()
    st = client.get(f"/clips/{clip_id}/montage/status", params={"since": since}).json()
    assert st["render_url"] == f"/clips/{clip_id}/render?template=classic"
    assert st["warnings"] == ["contrôle qualité impossible : planche illisible"]


def test_expired_clip_is_gone_for_every_write(client, clip_id, sf):
    from clipfactory.queue import utcnow
    with sf() as s:
        s.get(Clip, clip_id).files_expired_at = utcnow()
        s.commit()
    for r in (client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE}),
              client.post(f"/clips/{clip_id}/montage/preview.ass", json=MONTAGE),
              client.put(f"/clips/{clip_id}/assets/a.png", content=b"x"),
              client.post(f"/clips/{clip_id}/montage/render")):
        assert r.status_code == 410 and r.json()["detail"] == "Clip expiré"


def test_owner_sets_the_video_webcam_and_editor_shows_it(sf, profile, data_dir, store):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app, get_session
    from clipfactory.db.models import Video
    from tests.api.conftest import ORIGIN, login, make_user

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        c = TestClient(app, headers={"Origin": ORIGIN})
        owner = make_user(sf, "cam@ex.fr")
        make_user(sf, "autre-cam@ex.fr")
        with sf() as s:
            v = Video(url="https://x.y/cam", profile_id=profile.id, owner_id=owner.id, width=1920, height=1080)
            s.add(v)
            s.commit()
            vid = v.id
        login(c, "cam@ex.fr")
        assert c.put(f"/me/videos/{vid}/cam", json={"box": [16, 266, 304, 168]}).status_code == 200
        assert c.put(f"/me/videos/{vid}/cam", json={"box": [1800, 266, 304, 168]}).status_code == 422
        with sf() as s:
            assert s.get(Video, vid).cam_box == [16, 266, 304, 168]
        c.cookies.clear()
        login(c, "autre-cam@ex.fr")
        assert c.put(f"/me/videos/{vid}/cam", json={"box": []}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_editor_data_exposes_the_webcam(client, clip_id, sf):
    with sf() as s:
        s.get(Clip, clip_id).video.cam_box = [16, 266, 304, 168]
        s.commit()
    assert client.get(f"/clips/{clip_id}/editor").json()["video"]["cam_box"] == [16, 266, 304, 168]


def test_render_without_montage_renders_the_original(client, clip_id, sf, store):
    """Retour à la version originale : sans montage, le rendu relance la chaîne automatique (plus de 409)."""
    assert client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE}).status_code == 200
    assert client.put(f"/clips/{clip_id}/montage", json={"version": 1, "montage": None}).status_code == 200
    r = client.post(f"/clips/{clip_id}/montage/render")
    assert r.status_code == 202 and r.json()["kind"] in ("render", "analyze")


def test_editor_only_offers_templates_still_in_the_config(client, clip_id, sf):
    from clipfactory.db.models import Template
    with sf() as s:
        s.add(Template(name="AncienModele", config={}))
        s.commit()
    assert "AncienModele" not in client.get(f"/clips/{clip_id}/editor").json()["templates"]


def test_render_refused_while_one_is_running(client, clip_id, sf, store):
    """Pas deux rendus du même clip en même temps (ex. version originale pendant le rendu d'un montage)."""
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE})
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 202
    r = client.post(f"/clips/{clip_id}/montage/render")
    assert r.status_code == 409 and "en cours" in r.json()["detail"]
