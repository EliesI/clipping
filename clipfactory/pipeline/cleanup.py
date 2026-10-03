"""Rétention : les vidéos sources (lourdes) sont supprimées après `source_retention_days` ; plans et rendus sont gardés."""
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.db.models import OPEN_TASK_STATES, Clip, Task, TaskKind, Video
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir

log = logging.getLogger("clipfactory.cleanup")


def has_open_tasks(s: Session, video_id: int) -> bool:
    clip_ids = select(Clip.id).where(Clip.video_id == video_id)
    return bool(s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES), or_(Task.video_id == video_id, Task.clip_id.in_(clip_ids)))))


def cleanup(s: Session, task: Task) -> None:
    cutoff = utcnow() - timedelta(days=get_settings().source_retention_days)
    deleted = 0
    for video in s.scalars(select(Video).where(Video.created_at < cutoff)):
        source = video_dir(video.id) / "source.mp4"
        if source.exists() and not has_open_tasks(s, video.id):
            source.unlink()
            deleted += 1
    task.payload = {**task.payload, "deleted": deleted}


def ensure_daily_cleanup(s: Session, now: datetime | None = None) -> bool:
    now = now or utcnow()
    last = s.scalar(select(func.max(Task.created_at)).where(Task.kind == TaskKind.CLEANUP))
    if last is not None and now - last < timedelta(hours=24):
        return False
    task = enqueue(s, TaskKind.CLEANUP)
    task.created_at = now
    return True


def periodic(sf: sessionmaker[Session], interval_s: float = 3600) -> None:
    while True:
        try:
            with sf() as s:
                if ensure_daily_cleanup(s):
                    s.commit()
        except Exception:
            log.exception("planification du nettoyage")
        time.sleep(interval_s)
