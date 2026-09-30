import threading
from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, TaskState
from clipfactory.queue import MAX_ATTEMPTS, claim, complete, enqueue, fail, heartbeat, utcnow, wait_quota


def test_claim_marks_running_and_leases(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, lease_s=600)
    assert t.state == TaskState.RUNNING and t.attempts == 1
    assert t.lease_until > utcnow() + timedelta(seconds=590)
    assert claim(session, {TaskKind.INGEST}, lease_s=600) is None


def test_claim_respects_kinds(session, video):
    enqueue(session, TaskKind.RENDER, video_id=video.id)
    session.commit()
    assert claim(session, {TaskKind.INGEST, TaskKind.SELECT}, 600) is None
    assert claim(session, {TaskKind.RENDER}, 600) is not None


def test_claim_skips_future_not_before(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id, not_before=utcnow() + timedelta(minutes=5))
    session.commit()
    assert claim(session, {TaskKind.INGEST}, 600) is None
    assert claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(minutes=6)) is not None


def test_expired_lease_is_reclaimed(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    first = claim(session, {TaskKind.INGEST}, lease_s=1)
    again = claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(seconds=5))
    assert again.id == first.id and again.attempts == 2


def test_heartbeat_extends_lease(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, lease_s=1)
    heartbeat(session, t.id, lease_s=600)
    assert claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(seconds=5)) is None


def test_concurrent_claims_never_share_a_task(sf, video):
    with sf() as s:
        for _ in range(20):
            enqueue(s, TaskKind.INGEST, video_id=video.id)
        s.commit()
    got, lock = [], threading.Lock()

    def worker():
        with sf() as s:
            while (t := claim(s, {TaskKind.INGEST}, 600)) is not None:
                with lock:
                    got.append(t.id)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(got) == list(range(1, 21))


def test_fail_retries_with_backoff_then_fails(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    now = utcnow()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t = claim(session, {TaskKind.INGEST}, 600, now=now)
        final = fail(session, t, "réseau", permanent=False, now=now)
        session.commit()
        assert final == (attempt == MAX_ATTEMPTS)
        now = now + timedelta(hours=1)
    assert t.state == TaskState.FAILED and t.error == "réseau"


def test_first_retry_waits_one_minute(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    now = utcnow()
    t = claim(session, {TaskKind.INGEST}, 600, now=now)
    fail(session, t, "x", permanent=False, now=now)
    session.commit()
    assert t.state == TaskState.PENDING and t.not_before == now + timedelta(seconds=60)


def test_permanent_fail(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, 600)
    assert fail(session, t, "vidéo privée", permanent=True) is True
    session.commit()
    assert t.state == TaskState.FAILED


def test_wait_quota_does_not_count_as_attempt(session, video):
    enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.SELECT}, 600)
    until = utcnow() + timedelta(hours=2)
    wait_quota(session, t, until)
    session.commit()
    assert t.state == TaskState.WAITING_QUOTA and t.attempts == 0
    assert claim(session, {TaskKind.SELECT}, 600) is None
    assert claim(session, {TaskKind.SELECT}, 600, now=until + timedelta(seconds=1)).id == t.id


def test_complete(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, 600)
    complete(session, t, duration_ms=1234)
    session.commit()
    assert t.state == TaskState.DONE and t.duration_ms == 1234 and t.lease_until is None
    assert session.get(Task, t.id).finished_at is not None
