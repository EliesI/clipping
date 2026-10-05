"""Enchaînement des étapes (spec §5) et état des vidéos."""
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from clipfactory import credits
from clipfactory.db.models import OPEN_TASK_STATES, Clip, ClipState, Task, TaskKind, Video, VideoState
from clipfactory.settings import get_settings
from clipfactory.queue import enqueue

_FINAL_VIDEO_STATES = (VideoState.NO_CLIPS, VideoState.FAILED, VideoState.DUPLICATE)
# panne définitive remboursée : jusqu'à la sélection des moments incluse (banc d'essai : passages non facturés)
REFUNDED_FAILURE_KINDS = (TaskKind.INGEST, TaskKind.INGEST_REMOTE, TaskKind.PREANALYZE, TaskKind.TRANSCRIBE,
                          TaskKind.SELECT)


def video_id_of(s: Session, task: Task) -> int | None:
    if task.video_id is not None:
        return task.video_id
    if task.clip_id is not None:
        return s.get(Clip, task.clip_id).video_id
    return None


def next_tasks(s: Session, task: Task) -> None:
    kind = TaskKind(task.kind)
    if kind in (TaskKind.INGEST, TaskKind.INGEST_REMOTE):
        if s.get(Video, task.video_id).state != VideoState.DUPLICATE:
            enqueue(s, TaskKind.TRANSCRIBE, video_id=task.video_id)
    elif kind is TaskKind.TRANSCRIBE:
        enqueue(s, TaskKind.SELECT, video_id=task.video_id)
    elif kind is TaskKind.SELECT:
        clips = s.scalars(select(Clip).where(Clip.video_id == task.video_id,
                                             Clip.state == ClipState.ANALYZING).order_by(Clip.id)).all()
        if clips and get_settings().metadata_enabled:   # titres, légendes et hashtags : coupés pour l'instant
            enqueue(s, TaskKind.METADATA, video_id=task.video_id)
        for clip in clips:
            enqueue(s, TaskKind.REFINE, clip_id=clip.id)
    elif kind is TaskKind.REFINE:
        enqueue(s, TaskKind.ANALYZE, clip_id=task.clip_id)
    elif kind is TaskKind.ANALYZE and task.payload.get("then_render", True):   # analyse seule : aperçu de l'éditeur
        enqueue(s, TaskKind.RENDER, clip_id=task.clip_id, payload=task.payload.get("render", {}))
    elif kind is TaskKind.RENDER and task.payload.get("chain", True):
        enqueue(s, TaskKind.QA, clip_id=task.clip_id)
    update_video_state(s, video_id_of(s, task))


def update_video_state(s: Session, video_id: int | None) -> None:
    if video_id is None:
        return
    # verrou sur la vidéo : deux transactions qui terminent les dernières tâches se sérialisent
    video = s.get(Video, video_id, with_for_update=True, populate_existing=True)
    if video.state in _FINAL_VIDEO_STATES:
        if video.notified_at is None:             # aucun clip, doublon : peut clore le lot de passages
            from clipfactory.notifications import video_finished
            video_finished(s, video)
        return
    if video.state in (VideoState.PREANALYZING, VideoState.CHOOSING):
        return                        # recherche des moments : la tâche fixe elle-même l'état (choix ou aucun moment)
    s.flush()
    clip_ids = select(Clip.id).where(Clip.video_id == video_id)
    n_open = s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES), or_(Task.video_id == video_id, Task.clip_id.in_(clip_ids))))
    previous = video.state
    video.state = VideoState.DONE if n_open == 0 else VideoState.PROCESSING
    if video.state == VideoState.DONE and previous != VideoState.DONE:
        from clipfactory.notifications import video_finished
        video_finished(s, video)


def on_final_failure(s: Session, task: Task) -> None:
    """Échec définitif de la chaîne initiale : le clip passe en auto_rejected, la vidéo échoue
    (et ses crédits sont rendus si l'échec survient au plus tard à la sélection des moments).

    Un rerender ou une régénération de métadonnées ratés ne touchent pas un clip ou une vidéo déjà finis."""
    if task.clip_id is not None:
        clip = s.get(Clip, task.clip_id)
        rerender = TaskKind(task.kind) is TaskKind.RENDER and not task.payload.get("chain", True)
        if not rerender and clip.state == ClipState.ANALYZING:
            clip.state = ClipState.AUTO_REJECTED
            clip.qa_report = {"error": task.error}
        update_video_state(s, clip.video_id)
    elif task.video_id is not None:
        video = s.get(Video, task.video_id)
        regen = TaskKind(task.kind) is TaskKind.METADATA and task.payload.get("clip_ids")
        if not regen and video.state not in (VideoState.DONE, *_FINAL_VIDEO_STATES):
            video.state = VideoState.FAILED
            video.error = task.error
            # panne jusqu'à la sélection des moments incluse : crédits rendus (une sélection réussie mais pauvre,
            # NO_CLIPS, ne l'est pas)
            if TaskKind(task.kind) in REFUNDED_FAILURE_KINDS:
                credits.refund(s, video, f"échec de l'étape {task.kind}")
            from clipfactory.notifications import video_finished
            video_finished(s, video)          # passage en échec : peut clore le lot
