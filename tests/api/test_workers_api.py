"""API des workers GPU distants : jeton, réservation, bail, résultat idempotent, échec."""
import pytest
from fastapi.testclient import TestClient

from clipfactory.pipeline.steps import STEPS_VERSION
from clipfactory import gpu_state
from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.api.workers import get_sf
from clipfactory.db.models import GpuWorker, Task, TaskKind, TaskState, UsageCost
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from tests.gpu_fakes import install_fake_steps

LOCAL = "l" * 40
RUNPOD = "r" * 40
ROUTES = ("/workers/claim", "/workers/heartbeat", "/workers/complete", "/workers/fail")


@pytest.fixture
def tokens(monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", LOCAL)
    monkeypatch.setenv("CF_WORKER_TOKEN_RUNPOD", RUNPOD)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(sf, tokens):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    yield TestClient(app)
    app.dependency_overrides.clear()


def auth(token=LOCAL, name="pc-test"):
    return {"Authorization": f"Bearer {token}", "X-Worker-Name": name}


def add_task(sf, video, kind=TaskKind.TRANSCRIBE, payload=None):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id, payload=payload)
        s.commit()
        return t.id


def test_every_route_needs_a_worker_token(client):
    for path in ROUTES:
        for headers in ({}, {"Authorization": "Bearer faux"}, {"X-Admin-Token": "test-admin"}):
            r = client.post(path, json={}, headers=headers)
            assert r.status_code == 401 and r.json()["detail"] == "jeton de worker requis", (path, headers)


def test_routes_are_closed_when_no_token_is_configured(client, monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", "")
    monkeypatch.setenv("CF_WORKER_TOKEN_RUNPOD", "")
    get_settings.cache_clear()
    assert client.post("/workers/claim", json={}, headers={"Authorization": "Bearer "}).status_code == 401


def test_claim_heartbeat_complete_cycle(client, sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    r = client.post("/workers/claim", json={}, headers=auth())
    assert r.status_code == 200, r.text
    job = r.json()
    assert (job["task_id"], job["attempts"], job["kind"], job["lease_s"], job["v"]) == (tid, 1, "transcribe", 120, STEPS_VERSION)
    assert job["inputs"] == {"task": tid, "kind": "transcribe"}
    assert client.post("/workers/claim", json={}, headers=auth()).status_code == 204
    beat = client.post("/workers/heartbeat", json={"task_id": tid, "attempts": 1}, headers=auth())
    assert beat.status_code == 200 and beat.json() == {"lease_s": 120}
    body = {"task_id": tid, "attempts": 1, "result": {"seen": tid}}
    assert client.post("/workers/complete", json=body, headers=auth()).json() == {"status": "done"}
    again = client.post("/workers/complete", json=body, headers=auth())
    assert again.status_code == 200 and again.json() == {"status": "already"}
    assert applied == [(tid, {"seen": tid})]
    with sf() as s:
        assert s.get(Task, tid).state == TaskState.DONE
        assert s.query(UsageCost).one().worker == "local"
        w = s.get(GpuWorker, "pc-test")
        assert w.kind == "local" and w.last_seen_at is not None


def test_runpod_token_is_counted_as_runpod(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth(RUNPOD, "rp-pod"))
    client.post("/workers/complete", json={"task_id": tid, "attempts": 1, "result": {}}, headers=auth(RUNPOD))
    with sf() as s:
        assert s.query(UsageCost).one().worker == "runpod"
        assert s.get(GpuWorker, "rp-pod").kind == "runpod"


def test_runpod_token_never_gets_ingest_remote_nor_pc_only(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    add_task(sf, video, TaskKind.INGEST_REMOTE)
    add_task(sf, video, TaskKind.TRANSCRIBE, payload={"pc_only": True})
    assert client.post("/workers/claim", json={}, headers=auth(RUNPOD, "rp")).status_code == 204
    assert client.post("/workers/claim", json={"kinds": ["transcribe"]}, headers=auth(RUNPOD, "rp")).status_code == 204
    assert client.post("/workers/claim", json={}, headers=auth()).status_code == 200      # le PC fait tout


def test_pc_gets_only_youtube_in_runpod_mode(client, sf, video, monkeypatch):
    from clipfactory.gpu_state import set_mode
    install_fake_steps(monkeypatch)
    with sf() as s:
        set_mode(s, "runpod")
        s.commit()
    twitch = add_task(sf, video, TaskKind.TRANSCRIBE)
    assert client.post("/workers/claim", json={}, headers=auth()).status_code == 204    # Twitch : pour RunPod
    add_task(sf, video, TaskKind.INGEST_REMOTE)
    r = client.post("/workers/claim", json={}, headers=auth())
    assert r.status_code == 200 and r.json()["kind"] == "ingest_remote"
    with sf() as s:
        assert s.get(Task, twitch).state == TaskState.PENDING


def test_worker_name_is_cleaned(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    client.post("/workers/claim", json={}, headers=auth(name="pc <script>" + "x" * 60))
    with sf() as s:
        (w,) = s.query(GpuWorker).all()
        assert w.name == ("pcscript" + "x" * 60)[:40]
    client.post("/workers/claim", json={}, headers={"Authorization": f"Bearer {LOCAL}"})
    with sf() as s:
        assert s.get(GpuWorker, "local") is not None                 # sans nom : le type de machine


def test_lost_lease_gives_409(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth())
    with sf() as s:
        s.get(Task, tid).attempts += 1
        s.commit()
    ref = {"task_id": tid, "attempts": 1}
    r = client.post("/workers/heartbeat", json=ref, headers=auth())
    assert r.status_code == 409 and r.json()["detail"] == "bail perdu : tâche reprise ailleurs"
    r = client.post("/workers/complete", json={**ref, "result": {}}, headers=auth())
    assert r.status_code == 409 and r.json()["detail"] == "bail perdu : résultat ignoré"
    assert client.post("/workers/fail", json={**ref, "error": "x"}, headers=auth()).status_code == 409


def test_fail_route(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth())
    r = client.post("/workers/fail", json={"task_id": tid, "attempts": 1, "error": "illisible", "permanent": True},
                    headers=auth())
    assert r.json() == {"status": "failed"}
    with sf() as s:
        t = s.get(Task, tid)
        assert t.state == TaskState.FAILED and t.error == "illisible"


def test_only_gpu_kinds_can_be_claimed(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    add_task(sf, video, TaskKind.RENDER)
    assert client.post("/workers/claim", json={"kinds": ["ingest"]}, headers=auth()).status_code == 422
    assert client.post("/workers/claim", json={"kinds": []}, headers=auth()).status_code == 422
    assert client.post("/workers/claim", json={"kinds": ["qa"]}, headers=auth()).status_code == 204
    assert client.post("/workers/claim", json={"kinds": ["render"]}, headers=auth()).status_code == 200


def test_heartbeat_carries_progress(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth())
    ref = {"task_id": tid, "attempts": 1}
    assert client.post("/workers/heartbeat", json=ref, headers=auth()).status_code == 200
    with sf() as s:
        assert s.get(Task, tid).progress is None
    p = {"step": "transcribe", "pct": 30, "at": "2026-10-04T20:00:00+00:00"}
    assert client.post("/workers/heartbeat", json={**ref, "progress": p}, headers=auth()).status_code == 200
    with sf() as s:
        got = s.get(Task, tid).progress
        assert (got["step"], got["pct"]) == ("transcribe", 30) and got["at"] != p["at"]   # heure du serveur


def _agent_and_client_tasks(sf, profile, video):
    from datetime import timedelta

    from clipfactory.db.models import AgentRun, Video
    from clipfactory.queue import utcnow
    with sf() as s:
        run = AgentRun(deadline_at=utcnow() + timedelta(hours=1))
        s.add(run)
        s.flush()
        av = Video(url="https://www.youtube.com/watch?v=ag", profile_id=profile.id, agent_run_id=run.id)
        s.add(av)
        s.commit()
        agent_vid = av.id
    client_tid = add_task(sf, video, TaskKind.PREANALYZE)
    with sf() as s:
        t = enqueue(s, TaskKind.PREANALYZE, video_id=agent_vid)
        s.commit()
        return t.id, client_tid


def test_claim_agent_only_endpoint(client, sf, profile, video, monkeypatch):
    install_fake_steps(monkeypatch)
    agent_tid, _ = _agent_and_client_tasks(sf, profile, video)
    r = client.post("/workers/claim", json={"kinds": ["preanalyze"], "agent_only": True}, headers=auth())
    assert r.status_code == 200 and r.json()["task_id"] == agent_tid
    assert client.post("/workers/claim", json={"kinds": ["preanalyze"], "agent_only": True},
                       headers=auth()).status_code == 204


def test_runpod_cannot_claim_agent_tasks(client, sf, profile, video, monkeypatch):
    install_fake_steps(monkeypatch)
    _agent_and_client_tasks(sf, profile, video)
    r = client.post("/workers/claim", json={"kinds": ["preanalyze"], "agent_only": True}, headers=auth(RUNPOD))
    assert r.status_code == 204


def test_agent_only_pc_is_seen_as_agent(client, sf, video):
    tid = add_task(sf, video)
    assert client.post("/workers/claim", json={"agent_only": True}, headers=auth()).status_code == 204
    client.post("/workers/heartbeat", json={"task_id": tid, "attempts": 1}, headers=auth())   # 409, mais vu
    client.post("/workers/fail", json={"task_id": tid, "attempts": 1, "error": "x"}, headers=auth())
    with sf() as s:
        assert s.get(GpuWorker, "pc-test").kind == "agent"
        assert gpu_state.agent_alive(s) and not gpu_state.local_alive(s)
    client.post("/workers/claim", json={}, headers=auth())                  # de nouveau au service des clients
    with sf() as s:
        assert s.get(GpuWorker, "pc-test").kind == "local" and not gpu_state.agent_alive(s)
