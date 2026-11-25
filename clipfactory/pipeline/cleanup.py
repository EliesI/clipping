"""Rétention : source, transcription et orateurs d'une vidéo supprimés après CF_SOURCE_RETENTION_DAYS ;
fichiers d'un clip après CF_CLIP_RETENTION_DAYS sans nouveau rendu (sauf les clips de démo de la page d'accueil). Les fiches (clips, textes, montages) restent.

Vidéos de l'agent (agent_run_id) en plus : source supprimée dès que tous les clips sont rendus (paroles gardées pour
les descriptions TikTok), fichiers des clips jamais publiés après CF_UNPUBLISHED_CLIP_RETENTION_DAYS. Alerte à
l'administrateur quand le stockage dépasse CF_STORAGE_ALERT_GB."""
import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import blobstore
from clipfactory.db.models import (OPEN_TASK_STATES, Clip, ClipState, EmailOutbox, Render, SocialPost, Task, TaskKind,
                                   Video, VideoState)
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.shutdown import STOP
from clipfactory.storage import clip_prefix, source_key, speakers_key, transcript_key, video_prefix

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


# états d'une vidéo dont tous les clips sont rendus (FAILED exclu : une tâche relancée referait la source)
AGENT_FINISHED = (VideoState.DONE, VideoState.NO_CLIPS, VideoState.DUPLICATE)
# publication faite ou à venir : le clip n'est jamais supprimé
KEEP_POST_STATES = ("scheduled", "sending", "processing", "published", "inbox")


def cleanup_agent_sources(s: Session, now: datetime) -> int:
    """Vidéos de l'agent finies, sans tâche ouverte (ni sur leurs passages) : source et fichiers de l'éditeur
    supprimés, `source_expired_at` posé (l'éditeur et le rendu disent « source supprimée »)."""
    finished = select(Video).where(Video.agent_run_id.is_not(None), Video.source_expired_at.is_(None),
                                   Video.state.in_(AGENT_FINISHED)).order_by(Video.id)
    deleted = 0
    for video in s.scalars(finished):
        kids = s.scalars(select(Video.id).where(Video.parent_id == video.id)).all()
        if any(has_open_tasks(s, vid) for vid in (video.id, *kids)):
            continue
        blobstore.delete(source_key(video.id))
        editor = blobstore.delete_prefix(f"{video_prefix(video.id)}editor/")
        video.source_expired_at = now
        deleted += 1
        log.info("nettoyage : source de la vidéo de l'agent %s supprimée (%d fichier(s) de l'éditeur)", video.id, editor)
    return deleted


def cleanup_unpublished_agent_clips(s: Session, now: datetime, days: int) -> int:
    """Clips de l'agent jamais publiés (ni publication faite ou à venir, ni état « publié ») dont le dernier rendu a
    plus de `days` jours : fichiers supprimés, `files_expired_at` posé, la fiche reste."""
    last_render = (select(Render.clip_id, func.max(Render.created_at).label("at"))
                   .group_by(Render.clip_id).subquery())
    posted = exists().where(SocialPost.clip_id == Clip.id, SocialPost.state.in_(KEEP_POST_STATES))
    stale = (select(Clip).join(Video, Clip.video_id == Video.id)
             .outerjoin(last_render, last_render.c.clip_id == Clip.id)
             .where(Video.agent_run_id.is_not(None), Clip.files_expired_at.is_(None),
                    Clip.state != ClipState.PUBLISHED, ~posted,
                    func.coalesce(last_render.c.at, Video.created_at) < now - timedelta(days=days))
             .order_by(Clip.id))
    deleted = 0
    for clip in s.scalars(stale):
        if has_open_tasks(s, clip.video_id):
            continue
        n = blobstore.delete_prefix(clip_prefix(clip.video_id, clip.id))
        clip.files_expired_at = now
        deleted += 1
        log.info("nettoyage : clip %s de l'agent jamais publié, %d fichier(s) supprimé(s)", clip.id, n)
    return deleted


STORAGE_ALERT_EVERY = timedelta(hours=23)


def check_storage_size(s: Session) -> int:
    """Taille totale du stockage (liste paginée des objets) ; alerte à l'administrateur au-delà de
    CF_STORAGE_ALERT_GB, au plus une par jour. Renvoie la taille en octets."""
    from clipfactory.alerts import admin_alert
    size = sum(info.size for _, info in blobstore.list_objects(""))
    limit_gb = get_settings().storage_alert_gb
    if size > limit_gb * 1e9:
        recent = s.scalar(select(EmailOutbox.id).where(
            EmailOutbox.template == "admin_alert", EmailOutbox.context["kind"].astext == "storage_size",
            EmailOutbox.created_at > utcnow() - STORAGE_ALERT_EVERY).limit(1))
        if recent is None:
            admin_alert(s, "storage_size", f"Stockage à {size / 1e9:.1f} Go (seuil {limit_gb:g} Go, "
                                           f"CF_STORAGE_ALERT_GB). Détail par préfixe dans le tableau de bord R2.")
    return size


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
    agent_sources = cleanup_agent_sources(s, now)
    agent_clips = cleanup_unpublished_agent_clips(s, now, settings.unpublished_clip_retention_days)
    task.payload = {**task.payload, "agent_sources_deleted": agent_sources, "agent_clips_deleted": agent_clips,
                    "storage_bytes": check_storage_size(s)}
    log.info("nettoyage : %d source(s), %d clip(s) expiré(s) ; agent : %d source(s), %d clip(s) jamais publié(s)",
             sources, clips, agent_sources, agent_clips)


def ensure_daily_cleanup(s: Session, now: datetime | None = None) -> bool:
    now = now or utcnow()
    last = s.scalar(select(func.max(Task.created_at)).where(Task.kind == TaskKind.CLEANUP))
    if last is not None and now - last < timedelta(hours=24):
        return False
    task = enqueue(s, TaskKind.CLEANUP)
    task.created_at = now
    return True


def periodic(sf: sessionmaker[Session], interval_s: float = 3600) -> None:
    while not STOP.is_set():
        try:
            with sf() as s:
                if ensure_daily_cleanup(s):
                    s.commit()
        except Exception:
            log.exception("planification du nettoyage")
        STOP.wait(interval_s)
