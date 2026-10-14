"""Bouton « Générer la description » : clip du compte seulement, 30 par jour, échec de Claude rendu lisible."""
import pytest
from fastapi.testclient import TestClient

from clipfactory import caption
from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, Moment, Video
from clipfactory.storage import transcript_key
from tests.api.conftest import ORIGIN, login, make_user
from tests.helpers import FakeBrain, put_json

ANSWER = {"hook": "Il craque 😳", "hashtags": ["#anyme", "#fyp"], "warning": "Propos racistes dans l'audio."}


@pytest.fixture
def client(sf, profile, store, monkeypatch):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"Origin": ORIGIN})
    app.dependency_overrides.clear()


def _clip(sf, profile, owner_id):
    with sf() as s:
        v = Video(url="https://x.y/v", title="Rediff", channel="Anyme023", profile_id=profile.id, owner_id=owner_id)
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=5, score=8, hook="", reason="", title_idea="Idée", flags=[],
                   selected=True, prompt_version="v")
        c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=5.0, state="to_review")
        s.add(c)
        s.commit()
        put_json(transcript_key(v.id), {"words": [{"w": " salut", "s": 1.0, "e": 1.5, "p": 1}]})
        return c.id


def _brain(monkeypatch, *answers):
    brain = FakeBrain(answers)
    monkeypatch.setattr(caption, "get_brain", lambda *a: brain)
    return brain


def test_generate_description_for_own_clip(client, sf, profile, monkeypatch):
    u = make_user(sf, "a@ex.fr")
    login(client, "a@ex.fr")
    cid = _clip(sf, profile, u.id)
    _brain(monkeypatch, ANSWER)
    assert client.get(f"/me/clips/{cid}").json()["captions_left"] == 30
    r = client.post(f"/me/clips/{cid}/description", json={"clipy": False})
    assert r.status_code == 200
    assert r.json() == {"description": "Il craque 😳\n\n🎬 Stream de Anyme023\n\n#anyme #fyp", "hashtags": ["#anyme", "#fyp"],
                        "warning": "Propos racistes dans l'audio.", "captions_left": 29}
    assert client.get(f"/me/clips/{cid}").json()["metadata"]["tiktok"]["description"].startswith("Il craque")


def test_other_account_clip_refused(client, sf, profile, monkeypatch):
    owner = make_user(sf, "a@ex.fr")
    make_user(sf, "b@ex.fr")
    login(client, "b@ex.fr")
    cid = _clip(sf, profile, owner.id)
    _brain(monkeypatch)
    assert client.post(f"/me/clips/{cid}/description", json={}).status_code == 404


def test_daily_limit_and_brain_failure(client, sf, profile, monkeypatch):
    from clipfactory import ratelimit
    u = make_user(sf, "a@ex.fr")
    login(client, "a@ex.fr")
    cid = _clip(sf, profile, u.id)
    _brain(monkeypatch, RuntimeError("API en panne"))
    r = client.post(f"/me/clips/{cid}/description", json={})
    assert r.status_code == 502 and r.json()["detail"]["code"] == "caption_failed"
    with sf() as s:
        for _ in range(29):
            ratelimit.record(s, "caption_user", str(u.id))
        s.commit()
    r = client.post(f"/me/clips/{cid}/description", json={})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "caption_limit"
