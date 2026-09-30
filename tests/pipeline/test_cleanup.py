from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, Video
from clipfactory.pipeline.cleanup import cleanup, ensure_daily_cleanup
from clipfactory.queue import enqueue, utcnow
from clipfactory.storage import video_dir


def make(session, profile, age_days):
    v = Video(profile_id=profile.id, created_at=utcnow() - timedelta(days=age_days))
    session.add(v)
    session.flush()
    d = video_dir(v.id)
    (d / "renders").mkdir(parents=True)
    (d / "source.mp4").write_bytes(b"x")
    (d / "renders" / "keep.mp4").write_bytes(b"y")
    return v


def test_cleanup_deletes_only_old_idle_sources(session, profile, data_dir):
    old, recent, busy = make(session, profile, 40), make(session, profile, 2), make(session, profile, 40)
    enqueue(session, TaskKind.RENDER, video_id=busy.id)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert not (video_dir(old.id) / "source.mp4").exists()
    assert (video_dir(old.id) / "renders" / "keep.mp4").exists()
    assert (video_dir(recent.id) / "source.mp4").exists() and (video_dir(busy.id) / "source.mp4").exists()
    assert task.payload["deleted"] == 1


def test_daily_cleanup_is_scheduled_once_per_day(session):
    now = utcnow()
    assert ensure_daily_cleanup(session, now) is True
    assert ensure_daily_cleanup(session, now + timedelta(hours=5)) is False
    assert session.query(Task).filter_by(kind="cleanup").count() == 1
