from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, TaskState, Video, VideoState
from clipfactory.errors import LowDisk, PermanentError, QuotaExceeded
from clipfactory.queue import MAX_ATTEMPTS, enqueue, utcnow
from clipfactory.workers.run import process_one


def setup_task(sf, video, kind=TaskKind.INGEST):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id)
        s.commit()
        return t.id


def state(sf, task_id):
    with sf() as s:
        return s.get(Task, task_id)


def test_success_chains_next_task(sf, video):
    tid = setup_task(sf, video)
    assert process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: lambda s, t: None}, lease_s=60)
    assert state(sf, tid).state == TaskState.DONE
    with sf() as s:
        assert [t.kind for t in s.query(Task).filter(Task.state == "pending")] == ["transcribe"]


def test_nothing_to_do(sf, video):
    assert process_one(sf, {TaskKind.INGEST}, {}, lease_s=60) is False


def test_transient_error_is_retried(sf, video):
    tid = setup_task(sf, video)

    def boom(s, t):
        raise RuntimeError("réseau coupé")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: boom}, lease_s=60)
    t = state(sf, tid)
    assert t.state == TaskState.PENDING and "réseau coupé" in t.error and t.not_before > utcnow()


def test_changes_are_rolled_back_on_error(sf, video):
    setup_task(sf, video)

    def half(s, t):
        s.get(Video, t.video_id).title = "ne doit pas rester"
        raise RuntimeError("x")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: half}, lease_s=60)
    with sf() as s:
        assert s.get(Video, video.id).title is None


def test_permanent_error_fails_video(sf, video):
    tid = setup_task(sf, video)

    def private(s, t):
        raise PermanentError("vidéo privée")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: private}, lease_s=60)
    assert state(sf, tid).state == TaskState.FAILED
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED


def test_quota_puts_task_on_hold(sf, video):
    tid = setup_task(sf, video, TaskKind.SELECT)
    until = utcnow() + timedelta(hours=3)

    def quota(s, t):
        raise QuotaExceeded(until)

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: quota}, lease_s=60)
    t = state(sf, tid)
    assert t.state == TaskState.WAITING_QUOTA and abs((t.not_before - until).total_seconds()) < 1


def test_low_disk_postpones_without_attempt(sf, video):
    tid = setup_task(sf, video, TaskKind.SELECT)

    def low(s, t):
        raise LowDisk(utcnow() + timedelta(minutes=5), "espace disque insuffisant")

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: low}, lease_s=60)
    t = state(sf, tid)
    assert t.state == TaskState.WAITING_QUOTA and t.attempts == 0
    assert 240 < (t.not_before - utcnow()).total_seconds() < 301


def test_registry_covers_each_role():
    from clipfactory.db.models import GPU_KINDS, IO_KINDS
    from clipfactory.pipeline.registry import handlers_for

    assert set(handlers_for("gpu")) == GPU_KINDS
    assert set(handlers_for("io")) == IO_KINDS


def test_lost_lease_result_is_discarded(sf, video):
    tid = setup_task(sf, video)

    def lose_lease(s, t):
        with sf() as other:  # un autre worker a repris la tâche pendant l'exécution
            other.get(Task, t.id).attempts += 1
            other.commit()

    assert process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: lose_lease}, lease_s=60)
    assert state(sf, tid).state == TaskState.RUNNING
    with sf() as s:
        assert s.query(Task).filter(Task.id != tid).count() == 0


def test_abandoned_task_at_cap_fails_its_video(sf, video):
    tid = setup_task(sf, video)
    with sf() as s:
        t = s.get(Task, tid)
        t.state, t.attempts, t.lease_until = TaskState.RUNNING, MAX_ATTEMPTS, utcnow() - timedelta(seconds=5)
        s.commit()
    assert process_one(sf, {TaskKind.INGEST}, {}, lease_s=60) is False
    assert state(sf, tid).state == TaskState.FAILED
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED


def test_missing_object_is_permanent(sf, video):
    from clipfactory.blobstore import StorageNotFound
    tid = setup_task(sf, video)

    def gone(s, t):
        raise StorageNotFound("videos/1/source.mp4")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: gone}, lease_s=60)
    t = state(sf, tid)
    assert t.state == TaskState.FAILED and t.attempts == 1


def test_done_task_records_its_cost(sf, video, tmp_path, monkeypatch):
    from clipfactory import costs
    from clipfactory.db.models import BrainCall, UsageCost
    from clipfactory.settings import get_settings
    (tmp_path / "costs.yaml").write_text("usd_eur: 1\nbrain:\n  m: {input_usd_per_mtok: 1, output_usd_per_mtok: 2}\n")
    monkeypatch.setenv("CF_CONFIG_DIR", str(tmp_path))
    get_settings.cache_clear()
    costs.load_costs.cache_clear()
    tid = setup_task(sf, video, TaskKind.SELECT)

    def brain(s, t):
        s.add(BrainCall(task_id=t.id, stage="select", backend="fake", model="m", prompt_version="v", duration_ms=1,
                        input_tokens=1_000_000, output_tokens=1_000_000, ok=True))

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: brain}, lease_s=60)
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.kind, row.video_id) == (tid, "select", video.id)
        assert row.brain_eur == 3.0 and row.duration_ms >= 0


def test_failed_attempt_records_no_cost(sf, video):
    from clipfactory.db.models import UsageCost
    setup_task(sf, video)

    def boom(s, t):
        raise RuntimeError("x")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: boom}, lease_s=60)
    with sf() as s:
        assert s.query(UsageCost).count() == 0          # tentative réessayée : coût compté à la fin


def test_final_failure_records_cost(sf, video):
    from clipfactory.db.models import BrainCall, UsageCost
    tid = setup_task(sf, video, TaskKind.SELECT)

    def refused(s, t):
        call = BrainCall(task_id=t.id, stage="select", backend="fake", model="m", prompt_version="v",
                         duration_ms=1, input_tokens=10, output_tokens=10, ok=True)
        with sf() as log:                              # le journal du cerveau survit au rollback (comme _log)
            log.add(call)
            log.commit()
        raise PermanentError("réponse invalide deux fois")

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: refused}, lease_s=60)
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.kind, row.brain_input_tokens) == (tid, "select", 10)


def test_cost_error_never_fails_the_task(sf, video, monkeypatch):
    from clipfactory.db.models import UsageCost
    from clipfactory.workers import run as run_mod
    tid = setup_task(sf, video)

    def broken(s, task, duration_ms):
        raise RuntimeError("costs.yaml illisible")

    monkeypatch.setattr(run_mod, "record_usage", broken)
    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: lambda s, t: None}, lease_s=60)
    assert state(sf, tid).state == TaskState.DONE
    with sf() as s:
        assert s.query(UsageCost).count() == 0
        assert [t.kind for t in s.query(Task).filter(Task.state == "pending")] == ["transcribe"]


def test_stop_lets_the_running_task_finish_then_takes_no_new_one(monkeypatch):
    import threading

    from clipfactory.workers import run as worker
    calls = []

    def one(sf, kinds, handlers, lease_s):
        calls.append(1)
        worker.STOP.set()                  # SIGTERM pendant la tâche : elle finit, la boucle s'arrête ensuite
        return True

    monkeypatch.setattr(worker, "process_one", one)
    monkeypatch.setattr(worker, "STOP", threading.Event())
    worker._loop(None, set(), {}, 600, 0.01)
    assert calls == [1]


def test_io_worker_has_a_thread_for_every_endless_loop(monkeypatch):
    """Toutes les boucles du worker-io sont sans fin : il faut un thread par boucle soumise, sinon la dernière (la
    publication sur TikTok) attend un thread libre pour toujours."""
    import concurrent.futures
    from clipfactory.shutdown import STOP
    from clipfactory.workers import run

    submitted, sizes = [], []

    class Pool:
        def __init__(self, n):
            sizes.append(n)

        def submit(self, fn, *a):
            submitted.append(fn)
            f = concurrent.futures.Future()
            f.set_result(None)
            return f

        def shutdown(self, **kw):
            pass

    monkeypatch.setattr(run, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(run, "_stop_on_sigterm", lambda: None)
    monkeypatch.setattr(run.os, "_exit", lambda code: None)
    monkeypatch.setattr("clipfactory.db.session.session_factory", lambda: None)
    STOP.set()
    try:
        run.main("io")
    finally:
        STOP.clear()
    assert len(submitted) == sizes[0]
