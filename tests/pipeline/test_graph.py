from clipfactory.db.models import Clip, ClipState, Moment, Task, TaskKind, TaskState, VideoState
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


def test_select_fans_out_to_metadata_and_clips(session, video):
    c1, c2 = add_clip(session, video), add_clip(session, video)
    finish(session, TaskKind.SELECT, video_id=video.id)
    assert kinds(session) == sorted([("metadata", video.id, None), ("refine", None, c1.id), ("refine", None, c2.id)])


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
