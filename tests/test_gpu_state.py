from datetime import timedelta

from clipfactory import gpu_state
from clipfactory.db.models import AppSetting, GpuJob, GpuWorker, TaskKind, TaskState
from clipfactory.queue import MAX_ATTEMPTS, enqueue, utcnow
from clipfactory.settings import get_settings


def test_mode_defaults_to_the_environment_then_to_the_database(session, monkeypatch):
    monkeypatch.setenv("CF_GPU_MODE", "hybride")
    get_settings.cache_clear()
    assert gpu_state.get_mode(session) == "hybride"
    gpu_state.set_mode(session, "runpod")
    gpu_state.set_mode(session, "local")          # deuxième écriture : mise à jour, pas de doublon
    session.commit()
    assert gpu_state.get_mode(session) == "local" and session.query(AppSetting).count() == 1
    session.get(AppSetting, "gpu_mode").value = "nimporte"
    assert gpu_state.get_mode(session) == "hybride"   # valeur illisible : celle de l'environnement
    get_settings.cache_clear()


def test_presence_is_fresh_for_60_seconds(session):
    now = utcnow()
    assert gpu_state.local_alive(session, now) is False
    gpu_state.touch_worker(session, "pc-elies", "local", now - timedelta(seconds=59))
    gpu_state.touch_worker(session, "rp-1", "runpod", now)       # une machine RunPod ne compte pas comme le PC
    session.commit()
    assert gpu_state.local_alive(session, now) is True
    assert gpu_state.local_alive(session, now + timedelta(seconds=2)) is False
    gpu_state.touch_worker(session, "pc-elies", "local", now)
    session.commit()
    assert session.query(GpuWorker).count() == 2 and gpu_state.local_alive(session, now + timedelta(seconds=2))


def test_agent_pc_does_not_count_as_local(session):
    now = utcnow()
    gpu_state.touch_worker(session, "pc-elies", "agent", now)
    session.commit()
    assert gpu_state.agent_alive(session, now) and not gpu_state.local_alive(session, now)
    gpu_state.touch_worker(session, "pc-elies", "local", now, keep_agent=True)    # bail : reste `agent`
    session.commit()
    assert session.get(GpuWorker, "pc-elies").kind == "agent"
    assert gpu_state.agent_alive(session, now + timedelta(seconds=59))
    assert not gpu_state.agent_alive(session, now + timedelta(seconds=61))
    st = gpu_state.status(session, now)
    assert st["agent_alive"] is True and st["local_alive"] is False
    gpu_state.touch_worker(session, "pc-elies", "local", now)                     # réservation ordinaire
    session.commit()
    session.expire_all()
    assert session.get(GpuWorker, "pc-elies").kind == "local" and gpu_state.local_alive(session, now)


def test_ready_count_counts_ready_and_abandoned_gpu_tasks(session, video):
    now = utcnow()
    enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id)
    enqueue(session, TaskKind.RENDER, video_id=video.id, not_before=now + timedelta(minutes=5))   # pas encore
    enqueue(session, TaskKind.INGEST, video_id=video.id)                                        # worker io
    dead = enqueue(session, TaskKind.QA, video_id=video.id)
    dead.state, dead.attempts, dead.lease_until = TaskState.RUNNING, 1, now - timedelta(seconds=1)
    spent = enqueue(session, TaskKind.QA, video_id=video.id)
    spent.state, spent.attempts, spent.lease_until = TaskState.RUNNING, MAX_ATTEMPTS, now - timedelta(seconds=1)
    session.commit()
    assert gpu_state.ready_count(session, now) == 2


def test_ready_count_ignores_tasks_reserved_to_the_pc(session, video):
    enqueue(session, TaskKind.INGEST_REMOTE, video_id=video.id)                           # YouTube : le PC
    enqueue(session, TaskKind.PREANALYZE, video_id=video.id, payload={"pc_only": True})
    enqueue(session, TaskKind.PREANALYZE, video_id=video.id, payload={"pc_only": False})  # rediff Twitch
    session.commit()
    assert gpu_state.ready_count(session) == 1
    assert gpu_state.ready_pc_only_count(session) == 2
    assert gpu_state.status(session)["ready_pc_only"] == 2


def test_status_lists_workers_and_runpod_jobs(session, video):
    now = utcnow()
    t = enqueue(session, TaskKind.RENDER, video_id=video.id)
    t.state, t.attempts, t.lease_until = TaskState.RUNNING, 1, now + timedelta(minutes=5)
    pc = enqueue(session, TaskKind.QA, video_id=video.id)
    pc.state, pc.attempts, pc.lease_until = TaskState.RUNNING, 1, now + timedelta(minutes=5)
    session.add(GpuJob(task_id=t.id, attempts=1, kind="render", runpod_id="rp-abc"))
    gpu_state.touch_worker(session, "pc-elies", "local", now - timedelta(seconds=4))
    session.commit()
    st = gpu_state.status(session, now)
    assert st["mode"] == "local" and st["ready"] == 0 and st["running_local"] == 1 and st["local_alive"] is True
    assert st["workers"] == [{"name": "pc-elies", "kind": "local", "seen_s": 4}]
    assert [(j["task_id"], j["kind"], j["runpod_id"]) for j in st["inflight"]] == [(t.id, "render", "rp-abc")]
    assert st["runpod_configured"] is False and st["max_inflight"] == 3


def test_ready_count_ignores_immediate_refines(session, video):
    from clipfactory.db.models import Clip, Moment, Video

    def refine(passage, start, end, duration=600.0):
        v = Video(url="https://www.twitch.tv/videos/1", profile_id=video.profile_id, passage=passage, fps=30.0,
                  duration_s=duration)
        session.add(v)
        session.flush()
        m = Moment(video_id=v.id, start_s=start, end_s=end, score=8, hook="", reason="", title_idea="", flags=[],
                   selected=True, prompt_version="t")
        session.add(m)
        session.flush()
        c = Clip(video_id=v.id, moment_id=m.id, start_s=start, end_s=end)
        session.add(c)
        session.flush()
        enqueue(session, TaskKind.REFINE, video_id=v.id, clip_id=c.id)

    refine(True, 10, 40)                      # passage : résultat immédiat
    refine(False, 0, 30, duration=30.0)       # source courte gardée entière : immédiat
    refine(False, 100, 140)                   # moment d'une vidéo longue : ajustement sur le GPU
    session.commit()
    assert gpu_state.ready_count(session) == 1
