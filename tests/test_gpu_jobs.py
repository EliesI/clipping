from datetime import timedelta

import pytest

from clipfactory import gpu_jobs
from clipfactory.db.models import GPU_KINDS, Task, TaskKind, TaskState, UsageCost, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline.steps import RUNPOD_KINDS, STEPS_VERSION
from clipfactory.queue import enqueue, utcnow
from tests.gpu_fakes import install_fake_steps


def add_task(sf, video, kind=TaskKind.TRANSCRIBE, payload=None):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id, payload=payload)
        s.commit()
        return t.id


def get(sf, tid):
    with sf() as s:
        return s.get(Task, tid)


def pending_kinds(sf):
    with sf() as s:
        return [t.kind for t in s.query(Task).filter(Task.state == TaskState.PENDING).order_by(Task.id)]


def test_claim_job_gives_inputs_and_a_lease(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    assert (job.task_id, job.attempts, job.kind, job.lease_s, job.v) == (tid, 1, "transcribe", 120, STEPS_VERSION)
    assert job.inputs == {"task": tid, "kind": "transcribe"}
    t = get(sf, tid)
    assert t.state == TaskState.RUNNING and 100 < (t.lease_until - utcnow()).total_seconds() <= 120
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None


def test_io_tasks_are_never_handed_to_gpu_workers(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    add_task(sf, video, TaskKind.INGEST)
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None


def test_runpod_never_gets_the_tasks_reserved_to_the_pc(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    youtube = add_task(sf, video, TaskKind.INGEST_REMOTE)
    pc_only = add_task(sf, video, TaskKind.PREANALYZE, payload={"pc_only": True})
    twitch = add_task(sf, video, TaskKind.PREANALYZE)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod", runpod=True)   # même avec tous les types
    assert job.task_id == twitch
    assert gpu_jobs.claim_job(sf, RUNPOD_KINDS, 120, worker="runpod", runpod=True) is None
    assert {gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local").task_id for _ in range(2)} == {youtube, pc_only}


def test_immediate_result_is_applied_on_the_server_and_claim_moves_on(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch, immediate={"refine"})
    refine = add_task(sf, video, TaskKind.REFINE)
    add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod", runpod=True)
    assert job.kind == "analyze"                    # enchaînée par l'ajustement, prise avant (clip par clip)
    assert applied == [(refine, {"now": refine})] and get(sf, refine).state == TaskState.DONE
    assert pending_kinds(sf) == ["transcribe"]
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.worker, row.duration_ms) == (refine, "local", 0)


def test_rejected_immediate_result_fails_the_attempt(sf, video, monkeypatch):
    install_fake_steps(monkeypatch, immediate={"refine"}, apply_error=RuntimeError("passage introuvable"))
    tid = add_task(sf, video, TaskKind.REFINE)
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None
    t = get(sf, tid)
    assert t.state == TaskState.PENDING and "résultat refusé" in t.error and t.attempts == 1


def test_impossible_inputs_fail_the_task_and_claim_moves_on(sf, video, monkeypatch):
    install_fake_steps(monkeypatch, inputs_error=PermanentError("vidéo source supprimée"))
    tid = add_task(sf, video)
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None
    t = get(sf, tid)
    assert t.state == TaskState.FAILED and "vidéo source supprimée" in t.error
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED


def test_complete_applies_chains_and_records_the_real_cost(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="runpod", billed_ms=4000) == "done"
    assert applied == [(tid, {"seen": tid})]
    assert get(sf, tid).state == TaskState.DONE and pending_kinds(sf) == ["select"]
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.worker, row.billed_ms) == (tid, "runpod", 4000)
        assert row.gpu_eur == pytest.approx(4 * 0.000165) and row.duration_ms >= 0


def test_complete_twice_is_idempotent(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="local") == "done"
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="local") == "already"
    assert len(applied) == 1 and pending_kinds(sf) == ["select"]
    with sf() as s:
        assert s.query(UsageCost).count() == 1


def test_stale_attempt_is_lost_everywhere(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    with sf() as s:                                  # bail expiré puis tâche reprise par une autre machine
        s.get(Task, tid).attempts += 1
        s.commit()
    assert gpu_jobs.heartbeat_job(sf, tid, job.attempts, 120) is False
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="local") == "lost"
    assert gpu_jobs.fail_job(sf, tid, job.attempts, "boum", False, worker="local") == "lost"
    assert gpu_jobs.release_job(sf, tid, job.attempts) is False
    assert applied == [] and get(sf, tid).state == TaskState.RUNNING


def test_heartbeat_extends_the_lease(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 10, worker="local")
    assert gpu_jobs.heartbeat_job(sf, tid, job.attempts, 120) is True
    assert (get(sf, tid).lease_until - utcnow()).total_seconds() > 100


def test_rejected_result_fails_the_attempt(sf, video, monkeypatch):
    install_fake_steps(monkeypatch, apply_error=RuntimeError("résultat incomplet"))
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {}, worker="local") == "rejected"
    t = get(sf, tid)
    assert t.state == TaskState.PENDING and "résultat refusé" in t.error and t.not_before > utcnow()
    assert pending_kinds(sf) == ["transcribe"]                      # rien d'enchaîné


def test_fail_retries_then_fails_for_good_with_its_cost(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.fail_job(sf, tid, job.attempts, "CUDA out of memory", False, worker="runpod",
                             billed_ms=3000) == "retry"
    t = get(sf, tid)
    assert t.state == TaskState.PENDING and t.not_before > utcnow() + timedelta(seconds=50)
    with sf() as s:
        s.get(Task, tid).not_before = None
        s.commit()
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.fail_job(sf, tid, job.attempts, "fichier illisible", True, worker="runpod",
                             billed_ms=2000) == "failed"
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED
        row = s.query(UsageCost).one()                              # seule la tentative finale est comptée
        assert (row.worker, row.billed_ms) == ("runpod", 2000)


def test_release_does_not_count_an_attempt(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.release_job(sf, tid, job.attempts) is True
    t = get(sf, tid)
    assert (t.state, t.attempts, t.lease_until) == (TaskState.PENDING, 0, None)
