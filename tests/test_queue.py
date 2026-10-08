import threading
from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, TaskState
from clipfactory.queue import (MAX_ATTEMPTS, RETRY_DELAYS_S, claim, complete, enqueue, fail, heartbeat, lock_if_owned,
                               reap_abandoned, release, utcnow, wait_quota)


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
    assert heartbeat(session, t.id, lease_s=600, attempts=t.attempts) is True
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


def test_retry_delays_are_1_5_25_minutes_then_failed_on_4th(session, video):
    assert MAX_ATTEMPTS == 4 and RETRY_DELAYS_S == (60, 300, 1500)
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    now = utcnow()
    for attempt, delay in enumerate(RETRY_DELAYS_S, start=1):
        t = claim(session, {TaskKind.INGEST}, 600, now=now)
        assert t.attempts == attempt
        assert fail(session, t, "x", permanent=False, now=now) is False
        session.commit()
        assert t.state == TaskState.PENDING and t.not_before == now + timedelta(seconds=delay)
        now = t.not_before
    t = claim(session, {TaskKind.INGEST}, 600, now=now)
    assert t.attempts == 4
    assert fail(session, t, "x", permanent=False, now=now) is True
    session.commit()
    assert t.state == TaskState.FAILED


def _abandon_at(session, attempts):
    t = claim(session, {TaskKind.INGEST}, lease_s=1)
    t.attempts = attempts
    session.commit()
    return t


def test_abandoned_task_at_max_attempts_is_reaped_not_claimed(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = _abandon_at(session, MAX_ATTEMPTS)
    later = utcnow() + timedelta(seconds=5)
    assert claim(session, {TaskKind.INGEST}, 600, now=later) is None
    reaped = reap_abandoned(session, now=later)
    session.commit()
    assert [r.id for r in reaped] == [t.id]
    assert t.state == TaskState.FAILED and t.lease_until is None and t.finished_at == later
    assert t.error == f"abandonnée après {MAX_ATTEMPTS} tentatives : worker arrêté pendant la tâche"
    assert reap_abandoned(session, now=later) == []


def test_abandoned_task_below_cap_is_reclaimed_and_not_reaped(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = _abandon_at(session, MAX_ATTEMPTS - 1)
    later = utcnow() + timedelta(seconds=5)
    assert reap_abandoned(session, now=later) == []
    assert claim(session, {TaskKind.INGEST}, 600, now=later).id == t.id


def test_heartbeat_refused_after_lease_was_reclaimed(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, lease_s=1)
    old_attempts = t.attempts
    again = claim(session, {TaskKind.INGEST}, 1, now=utcnow() + timedelta(seconds=5))
    assert again.attempts == old_attempts + 1
    session.refresh(again)
    lease = again.lease_until
    assert heartbeat(session, t.id, 600, attempts=old_attempts) is False
    session.refresh(again)
    assert again.lease_until == lease


def test_lock_if_owned(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, lease_s=1)
    old_attempts = t.attempts
    claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(seconds=5))
    assert lock_if_owned(session, t.id, old_attempts) is None
    session.rollback()
    owned = lock_if_owned(session, t.id, old_attempts + 1)
    assert owned is not None and owned.id == t.id


def test_lock_if_owned_reloads_row_from_database(sf, video):
    with sf() as a, sf() as b:
        enqueue(a, TaskKind.INGEST, video_id=video.id)
        a.commit()
        t = claim(a, {TaskKind.INGEST}, 600)
        attempts = t.attempts
        b.get(Task, t.id).attempts = attempts + 1  # reprise par un autre worker
        b.commit()
        assert lock_if_owned(a, t.id, attempts) is None


def test_gpu_finishes_a_clip_before_starting_the_next(session, video):
    kinds = {TaskKind.REFINE, TaskKind.ANALYZE, TaskKind.RENDER, TaskKind.QA}
    enqueue(session, TaskKind.REFINE, video_id=video.id)           # clip suivant, arrivé avant
    enqueue(session, TaskKind.ANALYZE, video_id=video.id)
    enqueue(session, TaskKind.RENDER, video_id=video.id)            # clip le plus avancé
    session.commit()
    assert [claim(session, kinds, 600).kind for _ in range(3)] == ["render", "analyze", "refine"]


def test_release_puts_back_without_counting_an_attempt(session, video):
    enqueue(session, TaskKind.RENDER, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.RENDER}, 600)
    release(session, t)
    session.commit()
    assert (t.state, t.attempts, t.lease_until) == (TaskState.PENDING, 0, None)
    assert claim(session, {TaskKind.RENDER}, 600).attempts == 1


def test_users_share_the_workers_fairly(session, profile):
    from clipfactory.db.models import AppUser, Video
    big, small = AppUser(email="gros@x.fr", username="gros"), AppUser(email="petit@x.fr", username="petit")
    session.add_all([big, small])
    session.flush()
    lot = Video(url="https://www.twitch.tv/videos/1", profile_id=profile.id, owner_id=big.id)
    one = Video(url="https://www.twitch.tv/videos/2", profile_id=profile.id, owner_id=small.id)
    session.add_all([lot, one])
    session.flush()
    for _ in range(5):                                       # gros lot arrivé en premier
        enqueue(session, TaskKind.RENDER, video_id=lot.id)
    enqueue(session, TaskKind.RENDER, video_id=one.id)
    enqueue(session, TaskKind.RENDER, video_id=one.id)
    session.commit()
    owners = [session.get(Video, claim(session, {TaskKind.RENDER}, 600).video_id).owner_id for _ in range(5)]
    assert owners == [big.id, small.id, big.id, small.id, big.id]   # chacun son tour, pas 5 du gros d'abord


def test_fair_share_with_clip_tasks_running(session, profile):
    from clipfactory.db.models import AppUser, Clip, Moment, Video
    a, b = AppUser(email="a@x.fr", username="aaa"), AppUser(email="b@x.fr", username="bbb")
    session.add_all([a, b])
    session.flush()
    va = Video(url="https://www.twitch.tv/videos/1", profile_id=profile.id, owner_id=a.id)
    vb = Video(url="https://www.twitch.tv/videos/2", profile_id=profile.id, owner_id=b.id)
    session.add_all([va, vb])
    session.flush()
    clips = [Clip(video_id=va.id, moment=Moment(video_id=va.id, start_s=10.0 * i, end_s=10.0 * i + 5, score=7,
                                                 hook="", reason="", title_idea="", flags=[], selected=True,
                                                 prompt_version="v"),
                  start_s=10.0 * i, end_s=10.0 * i + 5) for i in range(3)]
    session.add_all(clips)
    session.flush()
    for c in clips:                                          # plusieurs tâches de clip : la sous-requête doit rester liée
        enqueue(session, TaskKind.RENDER, clip_id=c.id)
    enqueue(session, TaskKind.RENDER, video_id=vb.id)
    session.commit()
    first = claim(session, {TaskKind.RENDER}, 600)           # un clip de a part : a a une tâche en cours
    second = claim(session, {TaskKind.RENDER}, 600)
    assert first.clip_id is not None and second.video_id == vb.id
