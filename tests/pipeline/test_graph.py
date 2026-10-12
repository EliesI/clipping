import pytest

from clipfactory import credits
from clipfactory.db.models import AppUser, Clip, ClipState, Moment, Task, TaskKind, TaskState, Video, VideoState
from clipfactory.pipeline.graph import next_tasks, on_final_failure, update_video_state
from clipfactory.queue import complete, enqueue


def kinds(session):
    return sorted((t.kind, t.video_id, t.clip_id) for t in session.query(Task).filter(Task.state == "pending"))


def add_clip(session, video, state=ClipState.ANALYZING):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=30, state=state)
    session.add(c)
    session.flush()
    return c


def finish(session, kind, **ids):
    t = enqueue(session, kind, **ids)
    t.state = TaskState.RUNNING
    complete(session, t, 10)
    next_tasks(session, t)
    session.flush()
    return t


def test_ingest_then_transcribe(session, video):
    finish(session, TaskKind.INGEST, video_id=video.id)
    assert kinds(session) == [("transcribe", video.id, None)]


def test_duplicate_stops_the_chain(session, video):
    video.state = VideoState.DUPLICATE
    finish(session, TaskKind.INGEST, video_id=video.id)
    assert kinds(session) == []


def test_select_fans_out_to_clips_without_metadata_by_default(session, video):
    # titres, légendes et hashtags de l'IA coupés pour l'instant (CF_METADATA_ENABLED)
    c1, c2 = add_clip(session, video), add_clip(session, video)
    finish(session, TaskKind.SELECT, video_id=video.id)
    assert kinds(session) == sorted([("refine", None, c1.id), ("refine", None, c2.id)])


def test_select_fans_out_to_metadata_when_enabled(session, video, monkeypatch):
    from clipfactory.settings import get_settings
    monkeypatch.setenv("CF_METADATA_ENABLED", "1")
    get_settings.cache_clear()
    try:
        c1, c2 = add_clip(session, video), add_clip(session, video)
        finish(session, TaskKind.SELECT, video_id=video.id)
        assert kinds(session) == sorted([("metadata", video.id, None), ("refine", None, c1.id), ("refine", None, c2.id)])
    finally:
        monkeypatch.delenv("CF_METADATA_ENABLED")
        get_settings.cache_clear()


def test_clip_chain_and_rerender_without_qa(session, video):
    c = add_clip(session, video)
    for done, nxt in [(TaskKind.REFINE, "analyze"), (TaskKind.ANALYZE, "render"), (TaskKind.RENDER, "qa")]:
        finish(session, done, clip_id=c.id)
        assert kinds(session)[-1][0] == nxt
        session.query(Task).filter(Task.state == "pending").delete()
    t = enqueue(session, TaskKind.RENDER, clip_id=c.id, payload={"chain": False})
    complete(session, t, 1)
    next_tasks(session, t)
    assert kinds(session) == []


def test_video_done_when_no_open_task(session, video):
    c = add_clip(session, video)
    finish(session, TaskKind.QA, clip_id=c.id)
    assert video.state == VideoState.DONE
    enqueue(session, TaskKind.RENDER, clip_id=c.id)
    update_video_state(session, video.id)
    assert video.state == VideoState.PROCESSING


def test_final_failure_marks_video_or_clip(session, video):
    c = add_clip(session, video)
    t = enqueue(session, TaskKind.ANALYZE, clip_id=c.id)
    t.error = "boom"
    on_final_failure(session, t)
    assert c.state == ClipState.AUTO_REJECTED and c.qa_report == {"error": "boom"}
    t2 = enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id)
    t2.error = "illisible"
    on_final_failure(session, t2)
    assert video.state == VideoState.FAILED and video.error == "illisible"


def test_update_video_state_serializes_concurrent_finishers(sf, video):
    import threading

    with sf() as s:
        c = add_clip(s, video)
        t1 = enqueue(s, TaskKind.QA, clip_id=c.id)
        t2 = enqueue(s, TaskKind.METADATA, video_id=video.id)
        s.commit()
        id1, id2 = t1.id, t2.id
    a_locked, b_done = threading.Event(), threading.Event()

    def finish_b():
        with sf() as b:
            b.get(Task, id2).state = TaskState.DONE
            a_locked.wait(5)
            update_video_state(b, video.id)  # doit attendre le commit de A
            b.commit()
        b_done.set()

    th = threading.Thread(target=finish_b)
    th.start()
    with sf() as a:
        a.get(Task, id1).state = TaskState.DONE
        update_video_state(a, video.id)  # A voit t2 ouverte : PROCESSING, et tient le verrou
        a_locked.set()
        assert not b_done.wait(0.7)  # B est bloquée tant que A n'a pas validé
        a.commit()
    th.join(5)
    assert b_done.is_set()
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.DONE


def test_failed_rerender_keeps_approved_clip(session, video):
    c = add_clip(session, video, state=ClipState.APPROVED)
    c.qa_report = {"score": 9}
    t = enqueue(session, TaskKind.RENDER, clip_id=c.id, payload={"template": "classic", "chain": False})
    t.error = "boom"
    on_final_failure(session, t)
    assert c.state == ClipState.APPROVED and c.qa_report == {"score": 9}


def test_failed_clip_task_outside_analyzing_keeps_clip(session, video):
    c = add_clip(session, video, state=ClipState.TO_REVIEW)
    c.qa_report = {"score": 7}
    t = enqueue(session, TaskKind.QA, clip_id=c.id)
    t.error = "boom"
    on_final_failure(session, t)
    assert c.state == ClipState.TO_REVIEW and c.qa_report == {"score": 7}


def test_failed_regen_meta_does_not_fail_video(session, video):
    c = add_clip(session, video, state=ClipState.TO_REVIEW)
    video.state = VideoState.PROCESSING
    t = enqueue(session, TaskKind.METADATA, video_id=video.id, payload={"clip_ids": [c.id]})
    t.error = "boom"
    on_final_failure(session, t)
    assert video.state == VideoState.PROCESSING and video.error is None


@pytest.mark.parametrize("state", [VideoState.DONE, VideoState.NO_CLIPS, VideoState.DUPLICATE, VideoState.FAILED])
def test_failed_video_task_keeps_final_video_state(session, video, state):
    video.state, video.error = state, None
    t = enqueue(session, TaskKind.CLEANUP, video_id=video.id)
    t.error = "boom"
    on_final_failure(session, t)
    assert video.state == state and video.error is None


def test_failed_rerender_of_analyzing_clip_keeps_clip(session, video):
    c = add_clip(session, video)
    t = enqueue(session, TaskKind.RENDER, clip_id=c.id, payload={"chain": False})
    t.error = "boom"
    on_final_failure(session, t)
    assert c.state == ClipState.ANALYZING and c.qa_report is None


def test_initial_render_failure_still_rejects_clip(session, video):
    c = add_clip(session, video)
    t = enqueue(session, TaskKind.RENDER, clip_id=c.id)
    t.error = "boom"
    on_final_failure(session, t)
    assert c.state == ClipState.AUTO_REJECTED and c.qa_report == {"error": "boom"}


def test_failed_regen_meta_keeps_done_video(session, video):
    c = add_clip(session, video, state=ClipState.TO_REVIEW)
    video.state = VideoState.DONE
    t = enqueue(session, TaskKind.METADATA, video_id=video.id, payload={"clip_ids": [c.id]})
    t.error = "boom"
    on_final_failure(session, t)
    assert video.state == VideoState.DONE and video.error is None


def test_analyze_then_render_keeps_render_payload(session, video):
    clip = add_clip(session, video)
    t = enqueue(session, TaskKind.ANALYZE, clip_id=clip.id, payload={"render": {"chain": True, "montage": True}})
    next_tasks(session, t)
    r = session.query(Task).filter_by(kind="render").one()
    assert r.payload == {"chain": True, "montage": True}


def test_analysis_only_does_not_render(session, video):
    clip = add_clip(session, video)
    next_tasks(session, enqueue(session, TaskKind.ANALYZE, clip_id=clip.id, payload={"then_render": False}))
    assert session.query(Task).filter_by(kind="render").count() == 0


def charge(session, video):
    """Vidéo courte d'un compte à 10 clips : 1 clip réservé."""
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    video.owner_id, video.credits_reserved = u.id, 1
    credits.grant_pack(session, u.id, credits.Quota(clips=10), "cs_1")
    credits.reserve(session, u, video, 1)
    session.flush()
    return u


@pytest.mark.parametrize("kind", [TaskKind.INGEST, TaskKind.TRANSCRIBE, TaskKind.SELECT])
def test_final_failure_up_to_selection_refunds(session, video, kind):
    u = charge(session, video)
    t = enqueue(session, kind, video_id=video.id)
    t.state, t.error = TaskState.FAILED, "boom"
    on_final_failure(session, t)
    assert video.state == VideoState.FAILED and credits.balance(session, u.id) == (0, 10)


def test_failed_metadata_after_selection_does_not_refund(session, video):
    u = charge(session, video)
    t = enqueue(session, TaskKind.METADATA, video_id=video.id)
    t.state, t.error = TaskState.FAILED, "boom"
    on_final_failure(session, t)
    assert video.state == VideoState.FAILED and credits.balance(session, u.id) == (0, 9)


def test_ingest_remote_chains_like_ingest(session, video):
    finish(session, TaskKind.INGEST_REMOTE, video_id=video.id)
    assert kinds(session) == [("transcribe", video.id, None)]


def test_ingest_remote_duplicate_stops_the_chain(session, video):
    video.state = VideoState.DUPLICATE
    finish(session, TaskKind.INGEST_REMOTE, video_id=video.id)
    assert kinds(session) == []
