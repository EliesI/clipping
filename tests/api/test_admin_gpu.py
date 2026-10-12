"""Routes d'administration du calcul GPU : état, mode, facture RunPod."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.db.models import RunpodBillingDay
from clipfactory.settings import get_settings


@pytest.fixture
def client(sf, admin_token):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


def test_admin_token_required(sf, admin_token):
    plain = TestClient(app)
    assert plain.get("/admin/gpu").status_code == 403
    assert plain.put("/admin/gpu/mode", json={"mode": "local"}).status_code == 403


def test_status_and_mode(client, monkeypatch):
    assert client.get("/admin/gpu").json()["mode"] == "local"
    r = client.put("/admin/gpu/mode", json={"mode": "runpod"})
    assert r.status_code == 409 and r.json()["detail"] == "RunPod non configuré (CF_RUNPOD_API_KEY, " \
                                                          "CF_RUNPOD_ENDPOINT_ID)"
    assert client.put("/admin/gpu/mode", json={"mode": "turbo"}).status_code == 422
    monkeypatch.setenv("CF_RUNPOD_API_KEY", "rpa_x")
    monkeypatch.setenv("CF_RUNPOD_ENDPOINT_ID", "ep1")
    get_settings.cache_clear()
    r = client.put("/admin/gpu/mode", json={"mode": "hybride"})
    assert r.status_code == 200 and r.json()["mode"] == "hybride" and r.json()["runpod_configured"] is True
    assert client.get("/admin/gpu").json()["mode"] == "hybride"


def test_runpod_billing_route(client, sf):
    with sf() as s:
        s.add(RunpodBillingDay(day=date(2026, 10, 2), amount_usd=1.0, amount_eur=0.86, billed_ms=1000,
                               fetched_at=datetime(2026, 10, 3, tzinfo=timezone.utc)))
        s.commit()
    rep = client.get("/admin/runpod-billing", params={"since": "2026-10-01"}).json()
    assert rep["since"] == "2026-10-01" and rep["days"][0]["billed_eur"] == 0.86


def test_bench_prepare_start_choose_and_report(client, sf, profile, store):
    from clipfactory.db.models import CreditEntry, Moment, Task, Video, VideoState
    prep = client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "reference.mp4"}).json()
    assert prep["upload_key"].startswith(f"uploads/{prep['user_id']}/") and prep["upload_key"].endswith(".mp4")
    store.put_bytes(prep["upload_key"], b"video")
    body = {"email": "bench@clipy.fr", "upload_key": prep["upload_key"], "duration_s": 3600.5,
            "profile": "default", "title": "reference.mp4"}
    r = client.post("/admin/bench/start", json=body)
    assert r.status_code == 201 and r.json()["state"] == "preanalyzing"
    assert (r.json()["credits"], r.json()["minutes"]) == (0, 61)                 # 3600,5 s : 61 minutes commencées
    vid = r.json()["video_id"]
    with sf() as s:
        v = s.get(Video, vid)
        assert (v.source_path, v.owner_id, v.title) == (prep["upload_key"], prep["user_id"], "reference.mp4")
        assert [t.kind for t in s.query(Task)] == ["preanalyze"]
        s.add(Moment(video_id=vid, start_s=100, end_s=130, score=8, hook="", reason="", title_idea="T", flags=[],
                     selected=False, prompt_version="propose/v1", proposal=True, prechecked=True))
        v.state = VideoState.CHOOSING
        s.commit()
    assert client.get(f"/admin/bench/{vid}").json()["state"] == "choosing"
    assert client.post(f"/admin/bench/{vid}/choose").json() == {"created": 1}
    r = client.get(f"/admin/bench/{vid}").json()
    assert (r["mode"], r["passages"], r["credits"], r["minutes"], r["finished"]) == ("choose", 1, 1, 61, False)
    with sf() as s:                                                              # compte sans limite : tracé seulement
        assert sorted((e.kind, e.delta, e.unit) for e in s.query(CreditEntry)) == \
            [("usage_unlimited", -61, "minutes"), ("usage_unlimited", -1, "clips")]
    assert client.post(f"/admin/bench/{vid}/choose").status_code == 400
    assert client.get("/admin/bench/999999").status_code == 404


def test_bench_refusals(client, profile, store):
    prep = client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "ref.mp4"}).json()
    body = {"email": "bench@clipy.fr", "upload_key": prep["upload_key"], "duration_s": 60, "profile": "default"}
    r = client.post("/admin/bench/start", json=body)                           # fichier pas encore envoyé
    assert r.status_code == 400 and "absent du stockage" in r.json()["detail"]
    r = client.post("/admin/bench/start", json={**body, "upload_key": "uploads/999/" + "a" * 32 + ".mp4"})
    assert r.status_code == 400 and "clé d'envoi" in r.json()["detail"]
    assert client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "ref.gif"}).status_code == 415
    assert client.post("/admin/bench", json={"email": "moi@clipy.fr", "filename": "ref.mp4"}).status_code == 400
    assert client.post("/admin/bench/start", json={**body, "email": "moi@clipy.fr"}).status_code == 400
