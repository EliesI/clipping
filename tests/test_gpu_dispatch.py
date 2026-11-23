"""Répartiteur RunPod avec un faux RunPod (aucun réseau) : modes, plafond, reprises, bascule, pannes, redémarrage."""
from datetime import timedelta

import pytest

from clipfactory.pipeline.steps import STEPS_VERSION
from clipfactory import gpu_state
from clipfactory.db.models import Clip, EmailOutbox, GpuJob, Moment, Task, TaskKind, TaskState, UsageCost, Video
from clipfactory.gpu_dispatch import Dispatcher, should_send
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from tests.gpu_fakes import FakeRunPod, install_fake_steps


@pytest.fixture
def mode(sf):
    def set_(value):
        with sf() as s:
            gpu_state.set_mode(s, value)
            s.commit()
    return set_


def add_tasks(sf, video, n, kind=TaskKind.RENDER):
    with sf() as s:
        ids = [enqueue(s, kind, video_id=video.id).id for _ in range(n)]
        s.commit()
        return ids


def task(sf, tid):
    with sf() as s:
        return s.get(Task, tid)


def jobs(sf):
    with sf() as s:
        return {j.task_id: j.runpod_id for j in s.query(GpuJob)}


def pc_seen(sf, seconds_ago):
    with sf() as s:
        gpu_state.touch_worker(s, "pc-elies", "local", utcnow() - timedelta(seconds=seconds_ago))
        s.commit()


@pytest.mark.parametrize("mode_, alive, backlog, expected", [
    ("runpod", True, 0, True), ("local", False, 9, False), ("hybride", True, 3, False),
    ("hybride", True, 4, True), ("hybride", False, 1, True),
])
def test_should_send(mode_, alive, backlog, expected):
    assert should_send(mode_, alive, backlog) is expected


def test_runpod_mode_sends_up_to_the_cap(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    ids = add_tasks(sf, video, 4)
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 3                      # CF_RUNPOD_MAX_INFLIGHT = 3
    assert set(jobs(sf)) == set(ids[:3]) and task(sf, ids[3]).state == TaskState.PENDING
    payload = rp.jobs["rp-1"]["payload"]
    assert payload["task_id"] == ids[0] and payload["v"] == STEPS_VERSION and payload["inputs"]["task"] == ids[0]
    assert rp.jobs["rp-1"]["timeout_s"] == 1800 and payload["lease_s"] == get_settings().lease_seconds


def test_completed_job_is_applied_with_its_billed_time(sf, video, monkeypatch, mode):
    applied = install_fake_steps(monkeypatch)
    mode("runpod")
    ids = add_tasks(sf, video, 4)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    rp.finish("rp-1", {"ok": True, "result": {"seen": ids[0]}}, execution_ms=2000)
    assert d.tick() == 1                                       # la place libérée part aussitôt
    assert task(sf, ids[0]).state == TaskState.DONE and applied == [(ids[0], {"seen": ids[0]})]
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.worker, row.billed_ms) == ("runpod", 2000) and row.gpu_eur == pytest.approx(2 * 0.000165)
        (qa,) = [t.id for t in s.query(Task).filter(Task.kind == "qa")]                # rendu → contrôle qualité
    # ordre clip par clip (queue.STAGE_ORDER) : le contrôle qualité enchaîné part avant le 4e rendu
    assert ids[0] not in jobs(sf) and qa in jobs(sf) and ids[3] not in jobs(sf)


def test_running_jobs_keep_their_lease(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    with sf() as s:
        s.get(Task, tid).lease_until = utcnow() + timedelta(seconds=5)
        s.commit()
    rp.jobs["rp-1"]["status"] = "IN_PROGRESS"
    d.tick()
    assert (task(sf, tid).lease_until - utcnow()).total_seconds() > 500


def test_local_mode_sends_nothing_but_finishes_jobs_in_flight(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    a, b = add_tasks(sf, video, 2)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    mode("local")
    rp.finish("rp-1", {"ok": True, "result": {}})
    add_tasks(sf, video, 1)
    assert d.tick() == 0
    assert task(sf, a).state == TaskState.DONE and len(rp.jobs) == 2


def test_hybrid_waits_for_a_present_pc(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("hybride")
    add_tasks(sf, video, 2)
    pc_seen(sf, 10)
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 0 and rp.jobs == {}


def test_hybrid_sends_reinforcement_beyond_three_ready_tasks(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("hybride")
    add_tasks(sf, video, 5)
    pc_seen(sf, 10)
    assert Dispatcher(sf, FakeRunPod()).tick() == 3


def test_hybrid_takes_over_when_the_pc_disappears(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("hybride")
    (tid,) = add_tasks(sf, video, 1)
    with sf() as s:                                          # tâche commencée par le PC, puis plus rien
        t = s.get(Task, tid)
        t.state, t.attempts, t.lease_until = TaskState.RUNNING, 1, utcnow() - timedelta(seconds=1)
        s.commit()
    pc_seen(sf, 180)
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 1
    assert task(sf, tid).attempts == 2 and jobs(sf) == {tid: "rp-1"}


def test_runpod_failure_is_retried_then_permanent_output_fails(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    a, b = add_tasks(sf, video, 2)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    rp.finish("rp-1", None, execution_ms=500, status="FAILED")
    rp.jobs["rp-1"]["error"] = "worker exited"
    rp.finish("rp-2", {"ok": False, "permanent": True, "message": "fichier illisible"})
    mode("local")                                            # pas de nouvel envoi pendant la vérification
    d.tick()
    ta, tb = task(sf, a), task(sf, b)
    assert ta.state == TaskState.PENDING and "RunPod FAILED : worker exited" in ta.error
    assert ta.not_before > utcnow() + timedelta(seconds=50)
    assert tb.state == TaskState.FAILED and tb.error == "fichier illisible" and jobs(sf) == {}


def test_unknown_job_is_retried(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    del rp.jobs["rp-1"]                                      # résultat expiré chez RunPod
    mode("local")
    d.tick()
    assert task(sf, tid).state == TaskState.PENDING and "introuvable" in task(sf, tid).error


def test_lost_lease_cancels_the_runpod_job(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    with sf() as s:                                          # tâche reprise par une autre machine
        s.get(Task, tid).attempts += 1
        s.commit()
    mode("local")
    d.tick()
    assert rp.cancelled == ["rp-1"] and jobs(sf) == {}


def test_runpod_down_releases_the_task_and_alerts_after_five_minutes(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    rp.down = True
    d = Dispatcher(sf, rp)
    t0 = utcnow()
    assert d.tick(t0) == 0
    t = task(sf, tid)
    assert (t.state, t.attempts) == (TaskState.PENDING, 0) and jobs(sf) == {}
    d.tick(t0 + timedelta(seconds=30))                       # moins de 60 s : pas de nouvel essai
    d.tick(t0 + timedelta(minutes=6))
    with sf() as s:
        alerts = s.query(EmailOutbox).filter(EmailOutbox.template == "admin_alert").all()
        assert [a.context["kind"] for a in alerts] == ["runpod_down"]
    rp.down = False
    assert d.tick(t0 + timedelta(minutes=8)) == 1 and d.down_since is None
    get_settings.cache_clear()


@pytest.mark.parametrize("raised", ["not_found", "not_json"])
def test_run_refused_releases_the_task_and_marks_runpod_down(sf, video, monkeypatch, mode, raised):
    """Identifiant d'endpoint faux (404 sur /run) ou réponse 200 non JSON : tâche rendue sans tentative comptée."""
    from clipfactory.runpod_api import RunPodNotFound
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()

    def broken(payload, timeout_s):
        if raised == "not_found":
            raise RunPodNotFound("/run")
        raise ValueError("Expecting value: line 1 column 1 (char 0)")

    rp.run = broken
    d = Dispatcher(sf, rp)
    t0 = utcnow()
    assert d.tick(t0) == 0
    t = task(sf, tid)
    assert (t.state, t.attempts) == (TaskState.PENDING, 0) and jobs(sf) == {}
    assert d.down_since == t0 and d.retry_at == t0 + timedelta(seconds=60)


def test_a_answering_status_does_not_hide_a_broken_run(sf, video, monkeypatch, mode):
    """/run en panne mais /status répond (tâches en vol) : l'attente de 60 s tient et l'alerte part après 5 min."""
    from clipfactory.runpod_api import RunPodUnavailable
    install_fake_steps(monkeypatch)
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    mode("runpod")
    add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    assert d.tick() == 1                                     # une tâche en vol, suivie par /status
    add_tasks(sf, video, 1)
    runs = []

    def broken(payload, timeout_s):
        runs.append(payload["task_id"])
        raise RunPodUnavailable("/run : 502")

    rp.run = broken
    t0 = utcnow()
    d.tick(t0)
    d.tick(t0 + timedelta(seconds=5))                        # /status répond : pas de nouvel essai avant 60 s
    assert len(runs) == 1 and d.retry_at == t0 + timedelta(seconds=60)
    d.tick(t0 + timedelta(minutes=6))
    with sf() as s:
        alerts = s.query(EmailOutbox).filter(EmailOutbox.template == "admin_alert").all()
        assert [a.context["kind"] for a in alerts] == ["runpod_down"]
    get_settings.cache_clear()


def test_hybrid_does_not_alert_when_runpod_is_down(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    mode("hybride")
    add_tasks(sf, video, 1)
    rp = FakeRunPod()
    rp.down = True
    d = Dispatcher(sf, rp)
    t0 = utcnow()
    d.tick(t0)
    d.tick(t0 + timedelta(minutes=10))
    with sf() as s:
        assert s.query(EmailOutbox).count() == 0              # en hybride, on attend le PC
    get_settings.cache_clear()


def test_a_restarted_dispatcher_picks_up_jobs_in_flight(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    Dispatcher(sf, rp).tick()
    rp.finish("rp-1", {"ok": True, "result": {}})
    Dispatcher(sf, rp).tick()                                 # worker-io redémarré
    assert task(sf, tid).state == TaskState.DONE


def test_end_to_end_with_the_real_handler(sf, video, monkeypatch, mode, store):
    applied = install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    d = Dispatcher(sf, FakeRunPod(execute=True))
    d.tick()
    d.tick()
    assert applied == [(tid, {"seen": tid})] and task(sf, tid).state == TaskState.DONE


def test_preanalyze_gets_a_longer_runpod_timeout(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    with sf() as s:                                          # rediff Twitch : RunPod peut la pré-analyser
        enqueue(s, TaskKind.PREANALYZE, video_id=video.id, payload={"pc_only": False})
        s.commit()
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 1
    assert rp.jobs["rp-1"]["timeout_s"] == 7200


def test_runpod_never_gets_the_tasks_reserved_to_the_pc(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    with sf() as s:
        enqueue(s, TaskKind.INGEST_REMOTE, video_id=video.id)                           # YouTube : le PC
        enqueue(s, TaskKind.PREANALYZE, video_id=video.id, payload={"pc_only": True})
        s.commit()
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 0 and rp.jobs == {}


def passage_refines(sf, n):
    """n REFINE de passages : résultat immédiat, aucun calcul GPU (refine.build_inputs)."""
    with sf() as s:
        profile_id = s.query(Video).first().profile_id
        ids = []
        for _ in range(n):
            v = Video(url="https://www.twitch.tv/videos/1", profile_id=profile_id, passage=True, fps=30.0,
                      duration_s=60.0)
            s.add(v)
            s.flush()
            m = Moment(video_id=v.id, start_s=10, end_s=40, score=8, hook="", reason="", title_idea="", flags=[],
                       selected=True, prompt_version="t")
            s.add(m)
            s.flush()
            c = Clip(video_id=v.id, moment_id=m.id, start_s=10, end_s=40)
            s.add(c)
            s.flush()
            ids.append(enqueue(s, TaskKind.REFINE, video_id=v.id, clip_id=c.id).id)
        s.commit()
        return ids


def test_hybrid_does_not_call_runpod_for_immediate_refines(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch, immediate={"refine"})
    mode("hybride")
    passage_refines(sf, 5)
    add_tasks(sf, video, 1)
    pc_seen(sf, 10)
    rp = FakeRunPod()
    with sf() as s:
        assert gpu_state.ready_count(s) == 1                 # les refine des passages ne comptent pas
    assert Dispatcher(sf, rp).tick() == 0 and rp.jobs == {}


def test_progress_read_from_runpod_is_copied_for_the_current_attempt_only(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    rp.jobs["rp-1"]["status"] = "IN_PROGRESS"
    rp.jobs["rp-1"]["output"] = {"step": "render", "pct": 45, "at": "2026-10-04T20:00:00+00:00"}
    d.tick()
    assert task(sf, tid).progress["pct"] == 45
    with sf() as s:                                  # tâche reprise ailleurs : autre tentative
        s.get(Task, tid).attempts += 1
        s.commit()
    rp.jobs["rp-1"]["output"] = {"step": "render", "pct": 90, "at": "2026-10-04T20:00:10+00:00"}
    d.tick()
    assert task(sf, tid).progress["pct"] == 45


def test_runpod_down_alert_says_agent_pc_cannot_help(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    mode("runpod")
    add_tasks(sf, video, 1)
    rp = FakeRunPod()
    rp.down = True
    d = Dispatcher(sf, rp)
    t0 = utcnow()
    d.tick(t0)
    with sf() as s:                                          # PC réservé à l'agent, vivant
        gpu_state.touch_worker(s, "pc-elies", "agent", t0 + timedelta(minutes=6))
        s.commit()
    d.tick(t0 + timedelta(minutes=6))
    with sf() as s:
        (alert,) = s.query(EmailOutbox).filter(EmailOutbox.template == "admin_alert").all()
        text = alert.context["text"]
        assert "ne sert que l'agent" in text and "clip gpu mode local" not in text
    get_settings.cache_clear()
