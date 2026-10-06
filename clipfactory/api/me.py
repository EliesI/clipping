"""Données du backoffice (clips du compte connecté), miniatures et page d'accueil publique."""
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.api.admin import CamIn
from clipfactory.api.deps import SessionDep, current_user, owned_clip
from clipfactory.api.files import signed_redirect
from clipfactory.db.models import Clip, ClipEdit, OPEN_TASK_STATES, Render, Task, Template, Video
from clipfactory.landing import load_landing
from clipfactory.legal import load_legal
from clipfactory.montage.store import get_montage
from clipfactory.settings import get_settings
from clipfactory.storage import thumb_key

router = APIRouter()


def current_render(s: Session, clip: Clip) -> tuple[str, Render | None]:
    """Modèle du rendu affiché (celui du montage s'il existe, sinon celui du profil) et sa ligne, si ses fichiers n'ont pas expiré."""
    montage, _ = get_montage(s, clip.id)
    name = montage.style.template if montage else clip.video.profile.template.name
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == clip.id, Template.name == name))
    return name, row if row is not None and clip.files_expired_at is None else None


def clip_status(s: Session, clip: Clip) -> str:
    tasks = s.scalars(select(Task).where(Task.clip_id == clip.id).order_by(Task.id)).all()
    if any(t.kind in ("analyze", "render", "qa") and t.state in OPEN_TASK_STATES for t in tasks):
        return "rendering"
    last_render = next((t for t in reversed(tasks) if t.kind == "render"), None)
    if clip.state == "auto_rejected" or (last_render is not None and last_render.state == "failed"):
        return "failed"
    return "ready" if clip.state in ("approved", "published") else "to_review"


def _title(clip: Clip) -> str:
    tiktok = next((m for m in clip.metadata_rows if m.platform == "tiktok" and m.title), None)
    return tiktok.title if tiktok else clip.moment.title_idea


def _edited(s: Session, clip: Clip) -> bool:
    row = s.scalar(select(ClipEdit).where(ClipEdit.clip_id == clip.id))
    return row is not None and row.data is not None


def _card(s: Session, clip: Clip) -> dict:
    _, row = current_render(s, clip)
    return {"id": clip.id, "title": _title(clip), "duration": round(clip.end_s - clip.start_s, 2),
            "status": clip_status(s, clip), "edited": _edited(s, clip), "has_render": row is not None,
            "potential": round(clip.moment.score * 10)}


@router.get("/me/videos")
def my_videos(request: Request, s: SessionDep) -> list[dict]:
    user = current_user(request, s)
    videos = s.scalars(select(Video).where(Video.owner_id == user.id).order_by(Video.created_at.desc(), Video.id.desc()))
    return [{"id": v.id, "title": v.title, "channel": v.channel, "duration_s": v.duration_s, "state": v.state,
             "parent_id": v.parent_id, "created_at": v.created_at.isoformat(),
             "at_s": v.focus_start_s if v.passage else None,          # minutage du moment dans la vidéo d'origine
             "clips": [_card(s, c) for c in v.clips]} for v in videos]


@router.get("/me/activity")
def my_activity(request: Request, s: SessionDep) -> dict:
    """Indicateur léger pour rafraîchir « Mes clips » sans recalculer la page : tâches en cours (`busy`) et compteur
    qui bouge quand un clip finit ou qu'une recherche de moments aboutit (`ready`)."""
    user = current_user(request, s)
    mine = select(Video.id).where(Video.owner_id == user.id)
    busy = s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES),
        or_(Task.video_id.in_(mine), Task.clip_id.in_(select(Clip.id).where(Clip.video_id.in_(mine))))))
    clips = s.scalar(select(func.count()).select_from(Clip).where(Clip.video_id.in_(mine), Clip.state != "analyzing"))
    videos = s.scalar(select(func.count()).select_from(Video).where(
        Video.owner_id == user.id, Video.state.in_(("choosing", "no_clips", "failed"))))
    return {"busy": busy, "ready": clips + videos}


@router.get("/me/progress")
def my_progress(request: Request, s: SessionDep) -> dict:
    """Avancement des lots et des recherches de moments en cours (E3) : étapes et temps restant estimé."""
    from clipfactory.progress_view import user_progress
    return user_progress(s, current_user(request, s).id)


@router.get("/me/clips/{clip_id}")
def my_clip(clip_id: int, request: Request, s: SessionDep) -> dict:
    current_user(request, s)            # le jeton admin ne sert pas ici : page du compte connecté
    clip = owned_clip(request, s, clip_id)
    name, row = current_render(s, clip)
    return {**_card(s, clip), "expired": clip.files_expired_at is not None, "video": {"id": clip.video.id, "title": clip.video.title},
            "render_url": f"/clips/{clip.id}/render?template={name}" if row else None,
            "qa_score": clip.qa_score, "hook": clip.moment.hook,
            # potentiel (0–100), type de vidéo et badges ; contrôles qualité ratés (voyants « à revoir »)
            "potential": round(clip.moment.score * 10), "kind": clip.video.kind,
            "badges": (clip.moment.criteria or {}).get("badges", []),
            "qa_issues": [k for k, ok in ((clip.qa_report or {}).get("checks") or {}).items() if not ok],
            "metadata": {m.platform: {"title": m.title, "description": m.description, "hashtags": m.hashtags}
                         for m in clip.metadata_rows}}


@router.get("/clips/{clip_id}/thumb.jpg")
def thumbnail(clip_id: int, request: Request, s: SessionDep) -> RedirectResponse:
    clip = owned_clip(request, s, clip_id)
    _, row = current_render(s, clip)
    rendered = blobstore.stat(row.path) if row is not None else None
    if rendered is None:
        raise HTTPException(404, "pas encore de rendu")
    key = thumb_key(clip.video_id, clip.id)
    thumb = blobstore.stat(key)
    if thumb is None or thumb.last_modified < rendered.last_modified:
        _make_thumb(row.path, key)
    return signed_redirect(key, "miniature indisponible", content_type="image/jpeg")


def _make_thumb(render_key: str, key: str) -> None:
    """Image à 1 s du rendu (rendu plus court : première image) ; ffmpeg lit seulement le début du fichier par un
    lien signé interne, sans le télécharger en entier."""
    src = blobstore.signed_url(render_key, internal=True)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "thumb.jpg"
        for seek in (["-ss", "1"], []):
            try:
                done = subprocess.run(["ffmpeg", "-v", "error", "-y", *seek, "-i", src, "-frames:v", "1",
                                       "-vf", "scale=480:-2", str(tmp)], capture_output=True, timeout=60)
            except subprocess.TimeoutExpired:   # stockage bloqué : ne pas garder le fil de l'API
                break
            if done.returncode == 0 and tmp.exists() and tmp.stat().st_size:
                blobstore.put_file(key, tmp, "image/jpeg")
                return
    raise HTTPException(404, "miniature indisponible")


@router.get("/landing")
def landing() -> dict:
    cfg = load_landing(get_settings().config_dir)
    return {"plans": [p.model_dump() for p in cfg.plans],
            "demo": [{"id": n, "title": d.title, "duration": d.duration} for n, d in enumerate(cfg.demos, 1)]}


@router.get("/legal")
def legal() -> dict:
    """Identité de l'éditeur et prestataires, lus par les pages légales du site."""
    return load_legal(get_settings().config_dir).model_dump()


@router.get("/landing/demos/{n}/video")
def landing_video(n: int) -> RedirectResponse:
    demos = load_landing(get_settings().config_dir).demos
    if not 1 <= n <= len(demos):
        raise HTTPException(404, "démo introuvable")
    return signed_redirect(demos[n - 1].key, "démo introuvable", content_type="video/mp4")


@router.put("/me/videos/{video_id}/cam")
def my_video_cam(video_id: int, body: CamIn, request: Request, s: SessionDep) -> dict:
    """Zone de webcam choisie dans l'éditeur, appliquée à toute la vidéo (prochains rendus de ses clips) :
    rectangle, [] (pas de webcam) ou null (nouvelle détection). Mêmes règles que la route d'administration."""
    from clipfactory.api.deps import owned_video
    video = owned_video(request, s, video_id)
    if body.box and video.width and video.height:
        x, y, w, h = body.box
        if x + w > video.width or y + h > video.height:
            raise HTTPException(422, f"rectangle hors de l'image ({video.width}×{video.height})")
    video.cam_box = body.box
    s.commit()
    return {"video_id": video.id, "cam_box": video.cam_box}
