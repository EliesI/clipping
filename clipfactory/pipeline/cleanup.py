"""Rétention : source, transcription et orateurs d'une vidéo supprimés après CF_SOURCE_RETENTION_DAYS ;
fichiers d'un clip après CF_CLIP_RETENTION_DAYS sans nouveau rendu (sauf les clips de démo de la page d'accueil). Les fiches (clips, textes, montages) restent."""
import json
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import blobstore
from clipfactory.db.models import OPEN_TASK_STATES, Clip, Render, Task, TaskKind, Video, VideoState
from clipfactory.landing import load_landing
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.storage import clip_prefix, source_key, speakers_key, transcript_key

log = logging.getLogger("clipfactory.cleanup")


def has_open_tasks(s: Session, video_id: int) -> bool:
    clip_ids = select(Clip.id).where(Clip.video_id == video_id)
    return bool(s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES), or_(Task.video_id == video_id, Task.clip_id.in_(clip_ids)))))


UPLOAD_TTL = timedelta(hours=24)


def cleanup_uploads(s: Session, now: datetime) -> int:
    """Envois du site non utilisés depuis 24 h : envoi en parties abandonné, fichier et fiche supprimés. Un envoi
    rattaché à une vidéo pas encore ingérée est gardé."""
    used = set(s.scalars(select(Video.source_path).where(
        Video.source_path.like("uploads/%"), Video.state.in_((VideoState.QUEUED, VideoState.PROCESSING)))))
    objects = dict(blobstore.list_objects("uploads/"))
    deleted = 0
    for key, info in objects.items():
        if info.last_modified >= now - UPLOAD_TTL:
            continue
        if key.endswith(".json"):
            data = key.removesuffix(".json")
            if data in used:
                continue
            try:
                meta = json.loads(blobstore.get_bytes(key))
            except (blobstore.StorageNotFound, ValueError):
                meta = {}
            if meta.get("multipart") and meta.get("duration_s") is None:
                blobstore.multipart_abort(data, meta["multipart"])
            blobstore.delete(data)
            blobstore.delete(key)
            deleted += 1
        elif f"{key}.json" not in objects and key not in used:
            blobstore.delete(key)
            deleted += 1
    return deleted


def cleanup(s: Session, task: Task) -> None:
    settings, now = get_settings(), utcnow()
    sources = 0
    old_videos = select(Video).where(Video.source_expired_at.is_(None),
                                     Video.created_at < now - timedelta(days=settings.source_retention_days))
    for video in s.scalars(old_videos):
        if has_open_tasks(s, video.id):
            continue
        for key in (source_key(video.id), transcript_key(video.id), speakers_key(video.id)):
            blobstore.delete(key)
        video.source_expired_at = now
        sources += 1
    last_render = (select(Render.clip_id, func.max(Render.created_at).label("at"))
                   .group_by(Render.clip_id).subquery())
    stale_clips = (select(Clip).join(Video, Clip.video_id == Video.id)
                   .outerjoin(last_render, last_render.c.clip_id == Clip.id)
                   .where(Clip.files_expired_at.is_(None),
                          Clip.id.not_in(load_landing(settings.config_dir).demo_clips),   # démos de la page d'accueil
                          func.coalesce(last_render.c.at, Video.created_at)
                          < now - timedelta(days=settings.clip_retention_days)))
    clips = 0
    for clip in s.scalars(stale_clips):
        if has_open_tasks(s, clip.video_id):
            continue
        blobstore.delete_prefix(clip_prefix(clip.video_id, clip.id))
        clip.files_expired_at = now
        clips += 1
    task.payload = {**task.payload, "sources_deleted": sources, "clips_expired": clips}
    task.payload = {**task.payload, "uploads_deleted": cleanup_uploads(s, now)}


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
