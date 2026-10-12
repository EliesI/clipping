"""Limite des rendus de l'éditeur (spec 2026-10-12) : 10 nouveaux rendus au plus par clip, puis 409 `render_limit` ;
le rendu automatique initial ne compte pas, un compte sans limite n'est pas bridé. Sans ffmpeg : la source n'est
qu'une clé présente dans le stockage, aucun rendu n'est lancé (les tâches sont seulement mises en file)."""
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.api.editor import MAX_RENDERS
from clipfactory.db.models import AppUser, Clip, Moment, Task, Video
from clipfactory.storage import source_key, transcript_key
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import put_json as put_json_obj


@pytest.fixture
def client(sf, profile, store):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def owned_clip(sf, client, profile, store, unlimited=False):
    u = make_user(sf, "monteur@ex.fr")
    with sf() as s:
        s.get(AppUser, u.id).unlimited = unlimited
        v = Video(url="https://x.y/v", profile_id=profile.id, owner_id=u.id, state="done", width=640, height=360,
                  fps=25.0, fps_str="25/1", duration_s=8.0, title="Vidéo")
        s.add(v)
        s.flush()
        store.put_bytes(source_key(v.id), b"video")
        put_json_obj(transcript_key(v.id), {"words": [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}]})
        m = Moment(video_id=v.id, start_s=0, end_s=6, score=8, hook="", reason="", title_idea="Titre",
                   flags=[], selected=True, prompt_version="select/v1")
        c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=6.0, state="to_review")
        s.add(c)
        s.commit()
        clip_id = c.id
    login(client, "monteur@ex.fr")
    return clip_id


def render(client, sf, clip_id):
    """Demande un rendu puis le marque fini (un rendu en cours bloquerait le suivant)."""
    r = client.post(f"/clips/{clip_id}/montage/render")
    if r.status_code == 202:
        with sf() as s:
            s.get(Task, r.json()["id"]).state = "done"
            s.commit()
    return r


def renders_left(client, clip_id):
    return client.get(f"/clips/{clip_id}/editor").json()["clip"]["renders_left"]


def test_ten_renders_then_render_limit(sf, client, profile, store):
    clip_id = owned_clip(sf, client, profile, store)
    assert MAX_RENDERS == 10 and renders_left(client, clip_id) == 10     # rendu automatique initial non compté
    for n in range(1, 11):
        assert render(client, sf, clip_id).status_code == 202
        assert renders_left(client, clip_id) == 10 - n
    with sf() as s:
        assert s.get(Clip, clip_id).render_count == 10
    r = render(client, sf, clip_id)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "render_limit"
    with sf() as s:
        assert s.get(Clip, clip_id).render_count == 10                    # refus : compteur inchangé
        assert s.query(Task).filter_by(clip_id=clip_id).count() == 10     # aucune tâche de plus
    assert renders_left(client, clip_id) == 0


def test_refused_render_does_not_use_a_render(sf, client, profile, store):
    clip_id = owned_clip(sf, client, profile, store)
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 202
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 409   # rendu déjà en cours
    with sf() as s:
        assert s.get(Clip, clip_id).render_count == 1


def test_unlimited_account_is_not_capped(sf, client, profile, store):
    clip_id = owned_clip(sf, client, profile, store, unlimited=True)
    assert renders_left(client, clip_id) is None
    with sf() as s:
        s.get(Clip, clip_id).render_count = 25                            # bien au-delà de la limite
        s.commit()
    assert render(client, sf, clip_id).status_code == 202
    assert renders_left(client, clip_id) is None
