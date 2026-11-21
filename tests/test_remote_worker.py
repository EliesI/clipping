"""Worker GPU distant : cycle complet contre l'API de test (en processus, stockage RustFS), sans accès à la base."""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.api.workers import get_sf
from clipfactory.blobstore import StorageNotFound
from clipfactory.db.models import Clip, GpuWorker, Moment, Task, TaskKind, TaskState, UsageCost
from clipfactory.errors import PermanentError
from clipfactory.pipeline import steps
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.workers import remote
from clipfactory.workers.remote import ApiClient, ApiUnavailable, execute, process_remote
from tests.gpu_fakes import install_fake_steps

TOKEN = "w" * 40


@pytest.fixture
def api(sf, monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", TOKEN)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    http = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}", "X-Worker-Name": "pc-test"})
    yield ApiClient(http)
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def no_db(monkeypatch):
    """Le worker distant n'a pas de base : toute ouverture de connexion par son code échoue."""
    from clipfactory.db import session as db_session

    def refuse():
        raise AssertionError("le worker distant a voulu ouvrir la base")

    monkeypatch.setattr(db_session, "get_engine", refuse)


def add_task(sf, video, kind=TaskKind.TRANSCRIBE, **kw):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id, **kw)
        s.commit()
        return t.id


def job(kind="render", **extra):
    return {"v": steps.STEPS_VERSION, "task_id": 5, "attempts": 1, "kind": kind, "inputs": {"x": 1},
            "lease_s": 120, **extra}


@pytest.mark.parametrize("raised, permanent, text", [
    (PermanentError("fichier illisible"), True, "fichier illisible"),
    (StorageNotFound("videos/1/source.mp4"), True, "objet introuvable dans le stockage : videos/1/source.mp4"),
    (RuntimeError("CUDA out of memory"), False, "CUDA out of memory"),
])
def test_execute_classifies_errors(store, monkeypatch, raised, permanent, text):
    def boom(inputs, ws):
        raise raised

    install_fake_steps(monkeypatch, compute=boom)
    out = execute(job())
    assert out["ok"] is False and out["permanent"] is permanent and text in out["message"]
    assert "error" not in out


def test_execute_success_and_version_check(store, monkeypatch):
    install_fake_steps(monkeypatch, compute=lambda inputs, ws: {"x2": inputs["x"] * 2, "t": (1, 2)})
    out = execute(job())
    assert out["ok"] is True and out["result"] == {"x2": 2, "t": [1, 2]} and out["compute_ms"] >= 0
    old = execute(job(v=0))
    assert old["ok"] is False and old["permanent"] is False and "mettre à jour l'image GPU" in old["message"]


def test_full_cycle_against_the_api_without_database(api, sf, video, monkeypatch, store, no_db):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    assert process_remote(api, beat_s=0.05) is True
    assert process_remote(api) is False                              # plus rien à faire
    assert applied == [(tid, {"seen": tid})]
    with sf() as s:
        assert s.get(Task, tid).state == TaskState.DONE
        assert s.query(UsageCost).one().worker == "local"
        assert s.get(GpuWorker, "pc-test").kind == "local"


def test_heartbeat_keeps_the_lease_and_the_presence_fresh(api, sf, video, monkeypatch, store):
    def slow(inputs, ws):
        time.sleep(0.4)
        return {}

    install_fake_steps(monkeypatch, compute=slow)
    tid = add_task(sf, video)
    beats, real = [], api.heartbeat
    monkeypatch.setattr(api, "heartbeat", lambda task_id, attempts: beats.append(task_id) or real(task_id, attempts))
    start = utcnow()
    process_remote(api, beat_s=0.1)
    assert len(beats) >= 2 and set(beats) == {tid}                      # signes de vie pendant le calcul
    with sf() as s:
        assert s.get(GpuWorker, "pc-test").last_seen_at > start
        assert s.get(Task, tid).state == TaskState.DONE


def test_result_of_a_lost_lease_is_dropped(api, sf, video, monkeypatch, store):
    def reclaimed(inputs, ws):
        with sf() as s:                                            # une autre machine a repris la tâche
            s.get(Task, inputs["task"]).attempts += 1
            s.commit()
        return {"seen": inputs["task"]}

    applied = install_fake_steps(monkeypatch, compute=reclaimed)
    tid = add_task(sf, video)
    assert process_remote(api) is True
    assert applied == []
    with sf() as s:
        t = s.get(Task, tid)
        assert (t.state, t.attempts) == (TaskState.RUNNING, 2)


def test_failure_is_reported(api, sf, video, monkeypatch, store):
    def bad(inputs, ws):
        raise PermanentError("vidéo sans image")

    install_fake_steps(monkeypatch, compute=bad)
    tid = add_task(sf, video)
    process_remote(api)
    with sf() as s:
        t = s.get(Task, tid)
        assert t.state == TaskState.FAILED and t.error == "vidéo sans image"


def test_result_is_resent_when_the_api_blinks(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/workers/complete" and calls.count("/workers/complete") < 3:
            return httpx.Response(502, text="Bad Gateway")
        return httpx.Response(200, json={"status": "done"})

    monkeypatch.setattr(remote.time, "sleep", lambda s: None)
    client = ApiClient(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api"))
    assert remote._send(lambda: client.complete(5, 1, {})) == "done"
    assert calls.count("/workers/complete") == 3


def test_api_errors_are_typed():
    down = ApiClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)), base_url="http://a"))
    with pytest.raises(ApiUnavailable):
        down.claim(["render"])
    refused = ApiClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)),
                                     base_url="http://a"))
    with pytest.raises(remote.ApiRefused):
        refused.claim(["render"])


@pytest.mark.parametrize("code", [413, 422, 404])
def test_a_refused_result_fails_the_task_for_good(code):
    """Résultat refusé (corps trop gros, invalide, mauvaise adresse) : échec définitif, pas un recalcul à fin de bail."""
    import json
    sent = []

    def handler(request):
        sent.append((request.url.path, json.loads(request.content)))
        if request.url.path == "/workers/complete":
            return httpx.Response(code)
        return httpx.Response(200, json={"status": "failed"})

    client = ApiClient(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api"))
    assert client.complete(5, 1, {"big": "x"}) == "failed"
    path, body = sent[-1]
    assert path == "/workers/fail" and body["permanent"] is True and (body["task_id"], body["attempts"]) == (5, 1)
    assert body["error"] == f"résultat refusé par l'API : {code}"


def test_a_refused_claim_names_the_api_url():
    """404 au claim (CF_API_URL sans /backend) : erreur explicite, pas une exception HTTP brute."""
    lost = ApiClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)),
                                  base_url="https://www.clipy.fr"))
    with pytest.raises(remote.ApiRefused, match="CF_API_URL"):
        lost.claim(["render"])


def test_runpod_handler_ping_and_job(store, monkeypatch):
    from clipfactory.workers.runpod_handler import handler
    pong = handler({"input": {"kind": "ping"}})
    assert pong["ok"] is True
    info = pong["result"]
    assert info["storage"] is True and info["steps_version"] == steps.STEPS_VERSION and "cuda" in info
    install_fake_steps(monkeypatch)
    assert handler({"input": job(inputs={"task": 3, "kind": "render"})}) == \
        {"ok": True, "result": {"seen": 3}, "compute_ms": pytest.approx(0, abs=5000)}


@pytest.mark.video
def test_remote_refine_matches_local_refine(api, sf, video, data_dir, tmp_path, no_db):
    """Même entrée, même résultat : l'ajustement calculé par le worker distant = celui du worker local."""
    from clipfactory.pipeline.refine import refine
    from clipfactory.storage import source_key, transcript_key
    from tests.helpers import put_json, put_test_video
    from tests.pipeline.test_refine import words

    put_test_video(source_key(video.id), tmp_path, seconds=4,
                   audio_filter="volume=enable='between(t,1.0,1.12)':volume=0")
    put_json(transcript_key(video.id), {"words": words()})
    with sf() as s:
        v = s.get(type(video), video.id)
        v.fps, v.duration_s = 25.0, 4.0
        m = Moment(video_id=video.id, start_s=1.14, end_s=2.6, score=8, hook="", reason="", title_idea="",
                   flags=[], selected=True, prompt_version="select/v1")
        clip = Clip(video_id=video.id, moment=m, start_s=1.14, end_s=2.6)
        s.add(clip)
        s.flush()
        refine(s, enqueue(s, TaskKind.REFINE, clip_id=clip.id))           # worker local (trois temps)
        local = (clip.start_s, clip.end_s)
        clip.start_s, clip.end_s = 1.14, 2.6
        s.query(Task).delete()
        enqueue(s, TaskKind.REFINE, clip_id=clip.id)
        s.commit()
        clip_id = clip.id
    assert process_remote(api) is True                                    # worker distant, sans base
    with sf() as s:
        c = s.get(Clip, clip_id)
        assert (c.start_s, c.end_s) == local and local != (1.14, 2.6)


def test_a_redirect_is_not_followed_silently():
    """Domaine nu (308 vers www.) : erreur explicite qui nomme CF_API_URL, pas de boucle muette."""
    moved = ApiClient(httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(308, headers={"location": "https://www.clipy.fr/backend/workers/claim"})),
        base_url="https://clipy.fr/backend"))
    with pytest.raises(remote.ApiRefused, match="CF_API_URL"):
        moved.claim(["render"])


def test_quota_exceeded_is_an_ordinary_retried_error(store, monkeypatch):
    from datetime import timedelta

    from clipfactory.errors import QuotaExceeded

    def quota(inputs, ws):
        raise QuotaExceeded(utcnow() + timedelta(minutes=5), "429 Anthropic")

    install_fake_steps(monkeypatch, compute=quota)
    out = execute(job())
    assert out["ok"] is False and out["permanent"] is False and "429 Anthropic" in out["message"]


def test_ping_tells_which_secrets_are_present_never_their_values(store, monkeypatch):
    from clipfactory.workers.runpod_handler import ping
    monkeypatch.setenv("CF_ELEVENLABS_KEY", "sk-eleven-secret")
    monkeypatch.setenv("CF_TWITCH_CLIENT_ID", "id-twitch")
    monkeypatch.setenv("CF_TWITCH_CLIENT_SECRET", "")
    monkeypatch.setenv("CF_BRAIN_BACKEND", "anthropic_api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    get_settings.cache_clear()
    try:
        info = ping()["result"]
    finally:
        get_settings.cache_clear()
    assert (info["elevenlabs"], info["twitch"], info["anthropic"]) == (True, False, True)
    assert isinstance(info["deno"], bool)
    assert "secret" not in repr(info)


def test_gpu_role_in_remote_mode_never_opens_the_database(monkeypatch, no_db):
    from clipfactory.workers import run
    started = []
    monkeypatch.setenv("CF_WORKER_REMOTE", "1")
    get_settings.cache_clear()
    monkeypatch.setattr(remote, "main", lambda: started.append(True))
    try:
        run.main("gpu")
    finally:
        get_settings.cache_clear()
    assert started == [True]


def test_remote_claim_sends_agent_only(monkeypatch):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(204)

    client = ApiClient(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api"))
    monkeypatch.setenv("CF_WORKER_AGENT_ONLY", "1")
    get_settings.cache_clear()
    try:
        client.claim(["render"])
        monkeypatch.delenv("CF_WORKER_AGENT_ONLY")
        get_settings.cache_clear()
        client.claim(["render"])
    finally:
        get_settings.cache_clear()
    assert bodies[0] == {"kinds": ["render"], "agent_only": True}
    assert "agent_only" not in bodies[1]
